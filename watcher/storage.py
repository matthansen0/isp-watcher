import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from watcher.models import Target


class Store:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.transaction() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    config TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS results (
                    id INTEGER PRIMARY KEY,
                    target_id INTEGER NOT NULL REFERENCES targets(id) ON DELETE CASCADE,
                    timestamp REAL NOT NULL,
                    success INTEGER NOT NULL,
                    latency_ms REAL,
                    loss_percent REAL NOT NULL,
                    duration_ms REAL NOT NULL,
                    error TEXT,
                    attempts TEXT NOT NULL,
                    interval_seconds INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS results_target_time
                    ON results(target_id, timestamp);
                CREATE INDEX IF NOT EXISTS results_time ON results(timestamp);
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                INSERT OR IGNORE INTO settings VALUES ('retention_days', '30');
            """)

    @contextmanager
    def transaction(self):
        with self.lock:
            with self.db:
                yield self.db

    def close(self):
        with self.lock:
            self.db.close()

    def targets(self) -> list[dict]:
        with self.transaction() as db:
            return [
                {"id": row["id"], "revision": row["revision"], **json.loads(row["config"])}
                for row in db.execute("SELECT * FROM targets ORDER BY id")
            ]

    def save_target(self, target: Target, target_id: int | None = None) -> int | None:
        with self.transaction() as db:
            if target_id is None:
                if db.execute("SELECT COUNT(*) FROM targets").fetchone()[0] >= 100:
                    raise ValueError("At most 100 targets are supported")
                return db.execute(
                    "INSERT INTO targets(config) VALUES (?)", (target.model_dump_json(),)
                ).lastrowid
            found = db.execute(
                "SELECT config FROM targets WHERE id=?", (target_id,)
            ).fetchone()
            if found is None:
                return None
            previous = json.loads(found["config"])
            # Preserve the meaning of historical data; changed probes get a new target.
            identity = ("kind", "address", "port", "dns_name", "dns_type", "expected_status", "scope")
            if any(previous[key] != getattr(target, key) for key in identity):
                raise ValueError("Probe identity cannot change. Create a new target to preserve history.")
            db.execute(
                "UPDATE targets SET config=?, revision=revision+1 WHERE id=?",
                (target.model_dump_json(), target_id),
            )
            return target_id

    def delete_target(self, target_id: int) -> bool:
        with self.transaction() as db:
            return db.execute("DELETE FROM targets WHERE id=?", (target_id,)).rowcount > 0

    def add_result(self, target: dict, result: dict, timestamp: float | None = None):
        with self.transaction() as db:
            current = db.execute(
                "SELECT revision FROM targets WHERE id=?", (target["id"],)
            ).fetchone()
            if current is None or current["revision"] != target["revision"]:
                return  # An in-flight check was disabled, edited, or deleted.
            db.execute(
                """INSERT INTO results(
                    target_id,timestamp,success,latency_ms,loss_percent,duration_ms,
                    error,attempts,interval_seconds
                ) VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    target["id"], timestamp if timestamp is not None else time.time(),
                    int(result["success"]), result["latency_ms"], result["loss_percent"],
                    result["duration_ms"], result["error"], json.dumps(result["attempts"]),
                    target["interval_seconds"],
                ),
            )

    def recent(self, target_id: int, limit: int = 20) -> list[dict]:
        with self.transaction() as db:
            rows = db.execute(
                "SELECT * FROM results WHERE target_id=? ORDER BY timestamp DESC, id DESC LIMIT ?",
                (target_id, limit),
            ).fetchall()
            return [
                {**dict(row), "success": bool(row["success"]), "attempts": json.loads(row["attempts"])}
                for row in rows
            ]

    def retention(self) -> int:
        with self.transaction() as db:
            return int(db.execute(
                "SELECT value FROM settings WHERE key='retention_days'"
            ).fetchone()[0])

    def set_retention(self, days: int):
        with self.transaction() as db:
            db.execute("UPDATE settings SET value=? WHERE key='retention_days'", (str(days),))

    def prune(self):
        cutoff = time.time() - self.retention() * 86400
        with self.transaction() as db:
            db.execute("DELETE FROM results WHERE timestamp < ?", (cutoff,))
        # A checkpoint cannot run inside the write transaction.
        with self.lock:
            self.db.execute("PRAGMA wal_checkpoint(PASSIVE)")

    def report_rows(self, target_id: int, start: float, end: float):
        # A separate WAL reader streams history without holding the writer lock.
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN")
            previous = db.execute(
                """SELECT * FROM results WHERE target_id=? AND timestamp < ?
                   ORDER BY timestamp DESC, id DESC LIMIT 1""", (target_id, start)
            ).fetchone()
            if previous:
                yield dict(previous)
            cursor = db.execute(
                """SELECT timestamp,success,latency_ms,loss_percent,interval_seconds
                   FROM results WHERE target_id=? AND timestamp>=? AND timestamp<=?
                   ORDER BY timestamp,id""", (target_id, start, end)
            )
            for row in cursor:
                yield dict(row)
        finally:
            db.close()
