"""Work that goes on while pages are open, such as a verification or the building of a reference.

Work tells what it is doing as it goes, and a page that shows it asks again every moment.
"""
from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Job:
    """One piece of work. `about` is what it works on, and the same work on the same thing runs once at a time."""
    kind: str
    about: str
    id: str = field(default_factory=lambda: secrets.token_hex(4))
    state: str = "running"  # then "done" or "failed"
    said: str = ""  # what it is doing now, in words for a reader
    view: dict = field(default_factory=dict)  # whatever its page shows of it
    result: Any = None
    error: Exception | None = None
    started: float = field(default_factory=time.time)
    stop: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def busy(self) -> bool:
        return self.state == "running"

    def tell(self, said: str | None = None, **view) -> None:
        """Says what is going on. The view is replaced as a whole, so a page never reads half of a change."""
        if said is not None:
            self.said = said
        if view:
            self.view = {**self.view, **view}


class Jobs:
    def __init__(self, threaded: bool = True, keep: int = 50):
        self.threaded, self.keep = threaded, keep
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()

    def start(self, kind: str, about: str, work: Callable[[Job], Any], **view) -> Job:
        """Starts work, or gives back the same work when it is running already."""
        with self._lock:
            running = next((job for job in self._jobs.values() if job.busy and (job.kind, job.about) == (kind, about)), None)
            if running is not None:
                return running
            job = Job(kind, about, view=dict(view))
            self._jobs[job.id] = job
            ended = [key for key, old in self._jobs.items() if not old.busy]
            for key in ended[:max(0, len(self._jobs) - self.keep)]:
                del self._jobs[key]

        def run() -> None:
            try:
                job.result = work(job)
                job.state = "done"
            except Exception as error:  # work that breaks must not leave its page waiting forever
                job.error, job.state = error, "failed"

        if self.threaded:
            threading.Thread(target=run, name=f"oiv-{kind}", daemon=True).start()
        else:
            run()
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def latest(self, kind: str, about: str) -> Job | None:
        with self._lock:
            return next((job for job in reversed(self._jobs.values()) if (job.kind, job.about) == (kind, about)), None)

    def busy(self) -> list[Job]:
        with self._lock:
            return [job for job in self._jobs.values() if job.busy]

    def stop(self, job_id: str) -> None:
        job = self.get(job_id)
        if job is not None:
            job.stop.set()
