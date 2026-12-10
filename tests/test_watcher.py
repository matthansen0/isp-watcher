import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import dns.message
import dns.rrset
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from watcher.app import create_app
from watcher.models import Target
from watcher.probes import probe_once, run_check
from watcher.reports import diagnosis, summarize
from watcher.scheduler import Scheduler
from watcher.storage import Store


@pytest.fixture
def store(tmp_path):
    db = Store(str(tmp_path / "watcher.sqlite3"))
    yield db
    db.close()


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(str(tmp_path / "watcher.sqlite3"), monitor=False)) as client:
        yield client


def target(**kwargs):
    return Target.model_validate({"name": "Gateway", "kind": "icmp", "address": "127.0.0.1", **kwargs})


def result(success=True, latency=10):
    return {
        "success": success, "latency_ms": latency if success else None,
        "loss_percent": 0 if success else 100, "duration_ms": 10,
        "error": None if success else "Timeout", "attempts": [],
    }


def sample(timestamp, success=True, interval=10, latency=10):
    return {"timestamp": timestamp, "success": success, "interval_seconds": interval,
            "latency_ms": latency if success else None, "loss_percent": 0 if success else 100}


@pytest.mark.parametrize("changes", [
    {"address": "-c 500 example.com"}, {"interval_seconds": 0}, {"attempts": 9},
    {"timeout_seconds": float("nan")}, {"kind": "tcp"},
    {"kind": "http", "address": "file:///etc/passwd"},
    {"kind": "http", "address": "https://user:pass@example.com"},
    {"kind": "http", "address": "https://example.com:99999"},
    {"kind": "dns", "address": "resolver.example"},
    {"kind": "dns", "address": "1.1.1.1", "dns_name": "bad/name"},
])
def test_invalid_target_configuration(changes):
    with pytest.raises(ValidationError):
        target(**changes)


def test_target_lifecycle_persistence_and_protocol_identity(client):
    config = target().model_dump()
    created = client.post("/api/targets", json=config)
    assert created.status_code == 201
    target_id = created.json()["id"]
    updated = {**config, "name": "Renamed", "interval_seconds": 20, "enabled": False}
    assert client.put(f"/api/targets/{target_id}", json=updated).status_code == 200
    assert client.get("/api/targets").json()[0]["name"] == "Renamed"
    assert client.put(f"/api/targets/{target_id}", json={**updated, "address": "1.1.1.1"}).status_code == 409
    assert client.get(f"/api/targets/{target_id}/results").json() == []
    assert client.delete(f"/api/targets/{target_id}").status_code == 204
    assert client.get(f"/api/targets/{target_id}/results").status_code == 404
    assert client.put("/api/targets/999", json=config).status_code == 404


def test_cross_origin_mutations_are_rejected(client):
    assert client.post("/api/targets", json=target().model_dump(),
                       headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert client.post("/api/targets", content="{}", headers={"Content-Type": "text/plain"}).status_code == 415
    assert client.delete("/api/targets/1", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/targets", json=target().model_dump(),
                       headers={"Origin": "http://testserver"}).status_code == 201


def test_retention_and_history_survive_reopen(tmp_path):
    path = str(tmp_path / "persistent.sqlite3")
    store = Store(path)
    store.save_target(target())
    saved = store.targets()[0]
    store.add_result(saved, result(), time.time() - 3 * 86400)
    store.add_result(saved, result(False))
    store.set_retention(1)
    store.prune()
    store.close()
    reopened = Store(path)
    assert reopened.retention() == 1
    assert len(reopened.recent(saved["id"])) == 1
    assert reopened.recent(saved["id"])[0]["success"] is False
    reopened.close()


def test_inflight_results_ignored_after_edit_and_delete(store):
    store.save_target(target())
    saved = store.targets()[0]
    store.save_target(target(enabled=False), saved["id"])
    store.add_result(saved, result())
    assert store.recent(saved["id"]) == []
    store.delete_target(saved["id"])
    new_id = store.save_target(target(name="Replacement"))
    assert new_id != saved["id"]
    store.add_result(saved, result())
    assert store.recent(new_id) == []
    store.add_result(saved, result())
    assert store.recent(saved["id"]) == []


def test_report_time_weighted_outages_and_unknown_gaps():
    rows = [sample(0), sample(10, False), sample(20, False), sample(70, False), sample(80)]
    summary = summarize(iter(rows), 0, 100, 10)
    assert summary["downtime_seconds"] == 40
    assert summary["unknown_seconds"] == 30
    assert summary["coverage_percent"] == 70
    assert summary["uptime_percent"] == pytest.approx(100 * 30 / 70, abs=0.001)
    assert summary["incident_count"] == 2
    assert summary["average_downtime_seconds"] == 20
    assert summary["longest_downtime_seconds"] == 30


def test_report_clips_boundary_and_counts_no_samples_as_unknown():
    summary = summarize([sample(0, False), sample(15)], 5, 25, 10)
    assert summary["downtime_seconds"] == 10
    assert summary["uptime_percent"] == 50
    assert summary["incidents"] == [{"start": 5, "end": 15, "duration_seconds": 10}]
    assert summary["samples"] == 1
    empty = summarize([], 0, 100)
    assert empty["uptime_percent"] is None
    assert empty["coverage_percent"] == 0
    assert empty["unknown_seconds"] == 100


def test_report_buckets_p95_and_jitter_do_not_bridge_unknown_gaps():
    summary = summarize([
        sample(0, latency=5), sample(10, latency=15), sample(100, latency=100),
        sample(110, False), sample(120, latency=25),
    ], 0, 140, 10)
    assert summary["jitter_ms"] == 10
    assert summary["p95_latency_ms"] == 100
    assert summary["average_latency_ms"] == 36.25
    assert summary["average_loss_percent"] == 20
    assert sum(point["samples"] for point in summary["series"]) == 5


def test_large_incident_list_is_bounded_but_statistics_include_every_incident():
    rows = (sample(index * 10, success=index % 2 == 1) for index in range(600))
    summary = summarize(rows, 0, 6000)
    assert summary["incident_count"] == 300
    assert len(summary["incidents"]) == 200
    assert summary["incidents_omitted"] == 100
    assert summary["average_downtime_seconds"] == 10
    assert summary["downtime_seconds"] == 3000


def test_report_api_filters_and_csv(client):
    ids = [client.post("/api/targets", json=target(name=name).model_dump()).json()["id"]
           for name in ["=Spreadsheet()", "Second"]]
    store = client.app.state.store
    now = time.time()
    for saved in store.targets():
        store.add_result(saved, result(), now - 10)
    params = {"start": now - 100, "end": now, "target_ids": str(ids[0]), "points": 10}
    report = client.get("/api/report", params=params)
    assert report.status_code == 200
    assert len(report.json()["targets"]) == 1
    csv = client.get("/api/report.csv", params=params)
    assert csv.status_code == 200
    assert "'=Spreadsheet()" in csv.text
    assert "Second" not in csv.text
    assert client.get("/api/report", params={"target_ids": "bad"}).status_code == 422
    assert client.get("/api/report", params={"target_ids": "999"}).status_code == 404
    assert client.get("/api/report", params={"start": now, "end": now - 1}).status_code == 422
    assert client.get("/api/report", params={"start": "NaN"}).status_code == 422


def test_retention_settings_validation(client):
    assert client.put("/api/settings", json={"retention_days": 0}).status_code == 422
    assert client.put("/api/settings", json={"retention_days": 7}).status_code == 200
    assert client.get("/api/settings").json() == {"retention_days": 7}


def test_diagnosis_requires_fresh_independent_target_baseline():
    targets = [
        {"id": 1, "scope": "local", "enabled": True, "interval_seconds": 10},
        {"id": 2, "scope": "internet", "enabled": True, "interval_seconds": 10},
        {"id": 3, "scope": "internet", "enabled": True, "interval_seconds": 10},
    ]
    latest = {index: {"timestamp": 95, "success": index == 1} for index in (1, 2, 3)}
    assert diagnosis(targets, latest, 100)["code"] == "upstream"
    latest[1]["success"] = False
    assert diagnosis(targets, latest, 100)["code"] == "local"
    assert diagnosis(targets, latest, 200)["code"] == "insufficient"
    for item in latest.values():
        item["success"] = True
    assert diagnosis(targets, latest, 100)["code"] == "healthy"
    targets[0]["enabled"] = False
    assert diagnosis(targets, latest, 100)["code"] == "insufficient"


def test_all_attempts_are_recorded_and_partial_failure_is_visible():
    attempts = [
        {"success": False, "latency_ms": None, "duration_ms": 10, "error": "timeout", "details": {}},
        {"success": True, "latency_ms": 20, "duration_ms": 20, "error": None, "details": {}},
        {"success": True, "latency_ms": 40, "duration_ms": 40, "error": None, "details": {}},
    ]
    with patch("watcher.probes.probe_once", side_effect=attempts):
        checked = run_check(target(attempts=3))
    assert checked["success"] is True
    assert checked["loss_percent"] == 33.33
    assert checked["latency_ms"] == 30
    assert len(checked["attempts"]) == 3


def test_ping_unreachable_and_missing_executable_are_failures():
    with patch("watcher.probes.subprocess.run", return_value=subprocess.CompletedProcess(
        [], 0, "Reply from 192.168.1.1: Destination host unreachable.", ""
    )):
        assert probe_once(target())["success"] is False
    with patch("watcher.probes.subprocess.run", side_effect=FileNotFoundError("ping not found")):
        checked = probe_once(target())
        assert checked["success"] is False
        assert "ping not found" in checked["error"]
    with patch("watcher.probes.subprocess.run", return_value=subprocess.CompletedProcess(
        [], 0, "64 bytes: icmp_seq=1 ttl=64 time=12.4 ms", ""
    )):
        assert probe_once(target())["latency_ms"] == 12.4


@pytest.fixture
def http_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(204 if self.path == "/ok" else 503)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    thread.join()
    server.server_close()


def test_real_http_and_tcp_probes(http_server):
    checked = probe_once(target(kind="http", address=f"http://127.0.0.1:{http_server}/ok", expected_status=204))
    assert checked["success"] is True
    assert checked["details"]["status_code"] == 204
    assert checked["latency_ms"] > 0
    failed = probe_once(target(kind="http", address=f"http://127.0.0.1:{http_server}/fail"))
    assert failed["success"] is False
    assert "503" in failed["error"]
    assert probe_once(target(kind="tcp", port=http_server))["success"] is True


def test_real_dns_probe():
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    server.settimeout(3)

    def respond():
        data, address = server.recvfrom(4096)
        query = dns.message.from_wire(data)
        response = dns.message.make_response(query)
        response.answer.append(dns.rrset.from_text("example.com.", 60, "IN", "A", "192.0.2.1"))
        server.sendto(response.to_wire(), address)

    thread = threading.Thread(target=respond)
    thread.start()
    try:
        checked = probe_once(target(kind="dns", port=server.getsockname()[1]))
        assert checked["success"] is True
        assert checked["details"] == {"answers": ["192.0.2.1"], "ttl": 60}
    finally:
        thread.join()
        server.close()


def test_scheduler_runs_enabled_checks_only_and_reports_failures(store):
    store.save_target(target())
    store.save_target(target(name="Disabled", enabled=False))
    scheduler = Scheduler(store)
    with patch("watcher.scheduler.run_check", return_value=result()):
        scheduler.start()
        try:
            deadline = time.monotonic() + 3
            while not store.recent(1) and time.monotonic() < deadline:
                time.sleep(0.01)
            assert len(store.recent(1)) == 1
            assert store.recent(2) == []
        finally:
            scheduler.stop()
    assert scheduler.error is None


def test_scheduler_failure_is_not_silently_healthy(store):
    scheduler = Scheduler(store)
    with patch.object(store, "targets", side_effect=RuntimeError("database failed")):
        scheduler.start()
        scheduler.thread.join(timeout=3)
    assert scheduler.error == "database failed"
    assert scheduler.thread.is_alive() is False


def test_scheduler_never_overlaps_a_target_and_reacts_to_edits(store):
    store.save_target(target(interval_seconds=86400))
    scheduler = Scheduler(store)
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def check(config):
        calls.append(config)
        entered.set()
        assert release.wait(3)
        return result()

    with patch("watcher.scheduler.run_check", side_effect=check):
        scheduler.start()
        try:
            assert entered.wait(3)
            store.save_target(target(interval_seconds=5), 1)
            time.sleep(0.35)
            assert len(calls) == 1
            release.set()
            deadline = time.monotonic() + 3
            while len(calls) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert len(calls) == 2
            assert calls[1].interval_seconds == 5
        finally:
            release.set()
            scheduler.stop()


def test_web_shell_has_bundled_assets_and_no_auth(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "/static/app.js" in response.text
    assert client.get("/static/app.js").status_code == 200
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert client.get("/api/health").json()["status"] == "ok"
