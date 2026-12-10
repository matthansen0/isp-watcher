import csv
import io
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from watcher.models import Target
from watcher.reports import build_report, diagnosis
from watcher.scheduler import Scheduler
from watcher.storage import Store

STATIC = Path(__file__).parent / "static"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retention_days: int = Field(ge=1, le=365)


def create_app(db_path: str | None = None, monitor: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        store = Store(db_path or os.environ.get("ISP_WATCHER_DB", "data/watcher.sqlite3"))
        app.state.store = store
        scheduler = Scheduler(store)
        app.state.scheduler = scheduler
        if monitor:
            scheduler.start()
        try:
            yield
        finally:
            if monitor:
                scheduler.stop()
            store.close()

    app = FastAPI(title="ISP Watcher", lifespan=lifespan)

    @app.middleware("http")
    async def protect_browser_writes(request: Request, call_next):
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            # JSON-only mutations block cross-site HTML forms. Origin checking also
            # protects installations reached through a reverse proxy.
            from urllib.parse import urlsplit

            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Cross-origin changes are not allowed"}, status_code=403)
            if request.method != "DELETE" and request.headers.get("content-type", "").split(";")[0] != "application/json":
                return JSONResponse({"detail": "Use application/json"}, status_code=415)
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Cross-site changes are not allowed"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
        )
        return response

    @app.get("/api/health")
    def health(request: Request):
        scheduler = request.app.state.scheduler
        healthy = not monitor or (
            scheduler.thread.is_alive()
            and scheduler.error is None
            and time.time() - scheduler.heartbeat < 30
        )
        return JSONResponse(
            {"status": "ok" if healthy else "error", "scheduler_error": scheduler.error,
             "active_checks": scheduler.inflight},
            status_code=200 if healthy else 503,
        )

    @app.get("/api/targets")
    def targets(request: Request):
        return request.app.state.store.targets()

    @app.post("/api/targets", status_code=201)
    def add_target(target: Target, request: Request):
        store = request.app.state.store
        try:
            target_id = store.save_target(target)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"id": target_id}

    @app.put("/api/targets/{target_id}")
    def update_target(target_id: int, target: Target, request: Request):
        try:
            found = request.app.state.store.save_target(target, target_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if found is None:
            raise HTTPException(404, "Target not found")
        return {"id": found}

    @app.delete("/api/targets/{target_id}", status_code=204)
    def delete_target(target_id: int, request: Request):
        if not request.app.state.store.delete_target(target_id):
            raise HTTPException(404, "Target not found")
        return Response(status_code=204)

    @app.get("/api/settings")
    def settings(request: Request):
        return {"retention_days": request.app.state.store.retention()}

    @app.put("/api/settings")
    def update_settings(settings: Settings, request: Request):
        request.app.state.store.set_retention(settings.retention_days)
        return settings

    def selection(store, target_ids):
        all_targets = store.targets()
        if target_ids is None:
            return all_targets
        try:
            ids = {int(value) for value in target_ids.split(",")}
        except ValueError as exc:
            raise HTTPException(422, "target_ids must be comma-separated integers") from exc
        if not ids.issubset({target["id"] for target in all_targets}):
            raise HTTPException(404, "Unknown target in selection")
        return [target for target in all_targets if target["id"] in ids]

    def report_for(request, start, end, target_ids, points):
        now = time.time()
        end = end if end is not None else now
        start = start if start is not None else end - 86400
        if not 0 <= start < end <= now + 5 or end - start > 366 * 86400:
            raise HTTPException(422, "Use a past date range greater than zero and at most 366 days")
        store = request.app.state.store
        return build_report(store, selection(store, target_ids), start, end, points)

    @app.get("/api/report")
    def report(
        request: Request, start: float | None = None, end: float | None = None,
        target_ids: str | None = Query(default=None, max_length=500),
        points: int = Query(default=300, ge=10, le=1000),
    ):
        return report_for(request, start, end, target_ids, points)

    @app.get("/api/report.csv")
    def export(
        request: Request, start: float | None = None, end: float | None = None,
        target_ids: str | None = Query(default=None, max_length=500),
        points: int = Query(default=300, ge=10, le=1000),
    ):
        report = report_for(request, start, end, target_ids, points)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["target", "kind", "timestamp_utc", "success_percent", "latency_ms", "loss_percent", "samples"])
        from datetime import UTC, datetime

        for item in report["targets"]:
            name = item["target"]["name"]
            if name.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
                name = "'" + name
            for point in item["series"]:
                writer.writerow([
                    name, item["target"]["kind"],
                    datetime.fromtimestamp(point["timestamp"], UTC).isoformat(),
                    point["success_percent"], point["latency_ms"], point["loss_percent"], point["samples"],
                ])
        return Response(output.getvalue(), media_type="text/csv", headers={
            "Content-Disposition": 'attachment; filename="isp-watcher-report.csv"'
        })

    @app.get("/api/targets/{target_id}/results")
    def results(target_id: int, request: Request, limit: int = Query(default=20, ge=1, le=200)):
        store = request.app.state.store
        if not any(target["id"] == target_id for target in store.targets()):
            raise HTTPException(404, "Target not found")
        return store.recent(target_id, limit)

    @app.get("/api/status")
    def status(request: Request):
        store = request.app.state.store
        targets = store.targets()
        latest = {}
        for target in targets:
            rows = store.recent(target["id"], 1)
            if rows:
                latest[target["id"]] = rows[0]
        now = time.time()
        return {"now": now, "latest": latest, "diagnosis": diagnosis(targets, latest, now)}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()
