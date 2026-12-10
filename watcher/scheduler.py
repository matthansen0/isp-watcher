import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from watcher.models import Target
from watcher.probes import run_check
from watcher.storage import Store

log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, store: Store, workers: int = 8):
        self.store = store
        self.workers = workers
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name="scheduler", daemon=True)
        self.error = None
        self.heartbeat = 0.0
        self.inflight = 0

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join()

    def check(self, target: dict):
        config = {key: value for key, value in target.items() if key not in ("id", "revision")}
        self.store.add_result(target, run_check(Target.model_validate(config)))

    def run(self):
        try:
            self.loop()
        except Exception as exc:
            # A failed scheduler must be visible to health checks and the dashboard.
            self.error = str(exc)
            log.exception("Monitoring scheduler stopped unexpectedly")

    def loop(self):
        due = {}
        pending = {}
        next_prune = 0
        with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="probe") as pool:
            while not self.stop_event.is_set():
                now = time.monotonic()
                self.heartbeat = time.time()
                targets = self.store.targets()
                valid_ids = {target["id"] for target in targets}
                due = {key: value for key, value in due.items() if key in valid_ids}
                for target_id, (future, checked_target) in list(pending.items()):
                    if future.done():
                        future.result()
                        due[target_id] = (
                            now + checked_target["interval_seconds"], checked_target["revision"]
                        )
                        del pending[target_id]
                for target in targets:
                    target_id = target["id"]
                    if len(pending) >= self.workers:
                        break
                    deadline, revision = due.get(target_id, (0, target["revision"]))
                    ready = revision != target["revision"] or deadline <= now
                    if target["enabled"] and target_id not in pending and ready:
                        pending[target_id] = (pool.submit(self.check, target), target)
                self.inflight = len(pending)
                if now >= next_prune:
                    self.store.prune()
                    next_prune = now + 3600
                self.stop_event.wait(0.25)
