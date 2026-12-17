"""Background jobs (library scans, batch lyrics) with progress the UI can poll."""

from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

_ids = itertools.count(1)


@dataclass
class Job:
    kind: str  # "scan" | "batch"
    id: int = field(default_factory=lambda: next(_ids))
    state: str = "queued"  # queued | running | done | cancelled | failed
    total: int = 0
    done: int = 0
    ok: int = 0
    failed: int = 0
    skipped: int = 0
    current: str | None = None
    error: str | None = None
    created: float = field(default_factory=time.time)
    finished: float | None = None
    log: deque = field(default_factory=lambda: deque(maxlen=200))
    cancel: threading.Event = field(default_factory=threading.Event)

    def note(self, message: str) -> None:
        self.log.append({"at": time.time(), "message": message})

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "state": self.state,
            "total": self.total, "done": self.done, "ok": self.ok,
            "failed": self.failed, "skipped": self.skipped,
            "current": self.current, "error": self.error,
            "created": self.created, "finished": self.finished,
            "log": list(self.log),
        }


class JobManager:
    """Runs jobs one at a time, in order, on a worker thread."""

    def __init__(self, keep: int = 50):
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job")
        self._jobs: dict[int, Job] = {}
        self._keep = keep
        self._lock = threading.Lock()

    def submit(self, kind: str, work: Callable[[Job], None]) -> Job:
        job = Job(kind)
        with self._lock:
            self._jobs[job.id] = job
            self._prune()

        def run() -> None:
            if job.cancel.is_set():
                job.state = "cancelled"
                job.finished = time.time()
                return
            job.state = "running"
            try:
                work(job)
                job.state = "cancelled" if job.cancel.is_set() else "done"
            except Exception as exc:  # report, never kill the worker
                job.state = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
            finally:
                job.current = None
                job.finished = time.time()

        self._pool.submit(run)
        return job

    def get(self, job_id: int) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.id, reverse=True)

    def cancel(self, job_id: int) -> bool:
        job = self._jobs.get(job_id)
        if not job or job.state in ("done", "cancelled", "failed"):
            return False
        job.cancel.set()
        return True

    def shutdown(self) -> None:
        for job in self._jobs.values():
            job.cancel.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _prune(self) -> None:
        finished = [j for j in self._jobs.values() if j.finished is not None]
        for job in sorted(finished, key=lambda j: j.id)[: max(0, len(finished) - self._keep)]:
            del self._jobs[job.id]
