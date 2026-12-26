"""Downloads files into the cache on background threads. Knows nothing about loading."""

from __future__ import annotations

import itertools
import queue
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from ..backend.base import Backend
from ..core.models import File
from .cache import FileCache

PROGRESS_INTERVAL = 0.1  # seconds between progress events per download


@dataclass(frozen=True)
class DownloadEvent:
    download_id: int  # what request() returned
    file_id: str


@dataclass(frozen=True)
class DownloadProgress(DownloadEvent):
    received: int  # bytes
    total: int


@dataclass(frozen=True)
class DownloadFinished(DownloadEvent):
    path: Path


@dataclass(frozen=True)
class DownloadFailed(DownloadEvent):
    error: str


@dataclass(frozen=True)
class DownloadCancelled(DownloadEvent):
    pass


class _Stopped(Exception):
    pass


@dataclass(eq=False)
class _Job:
    id: int
    file: File
    stop: threading.Event = field(default_factory=threading.Event)

    @property
    def key(self) -> tuple[int, str]:
        """The fields every event starts with."""
        return self.id, self.file.id


class DownloadService:
    """Every request ends in exactly one Finished, Failed or Cancelled event.

    Requests for a file that is already downloading share that download. Methods
    don't block on the network, so they are safe on Blender's main thread.
    """

    def __init__(self, backend: Backend, cache: FileCache, max_parallel: int = 3) -> None:
        self._backend = backend
        self._cache = cache
        self._max_parallel = max_parallel
        self._events: queue.SimpleQueue[DownloadEvent] = queue.SimpleQueue()
        self._lock = threading.Lock()  # guards everything below
        self._ids = itertools.count(1)
        self._active: dict[str, _Job] = {}  # by file id; waiting or running
        self._waiting: deque[_Job] = deque()
        self._running = 0
        self._closed = False

    def request(self, file: File) -> int:
        """Returns the id that this download's events carry."""
        with self._lock:
            if self._closed:
                raise RuntimeError("DownloadService is shut down")
            if file.id in self._active:
                return self._active[file.id].id
            job = _Job(next(self._ids), file)
            try:
                cached = self._cache.has(file)
            except (OSError, ValueError) as e:
                self._events.put(DownloadFailed(*job.key, str(e)))
                return job.id
            if cached:
                self._events.put(DownloadFinished(*job.key, self._cache.path_for(file)))
                return job.id
            self._active[file.id] = job
            self._waiting.append(job)
            self._start_waiting()
            return job.id

    def cancel(self, file_id: str) -> bool:
        """Returns False if there is no such active download."""
        with self._lock:
            job = self._active.get(file_id)
            if job is None:
                return False
            self._cancel(job)
            return True

    def shutdown(self) -> None:
        """Cancel everything. Doesn't wait: threads stop at their next chunk."""
        with self._lock:
            self._closed = True
            for job in list(self._active.values()):
                self._cancel(job)

    def poll_events(self) -> list[DownloadEvent]:
        """Events since the last call, oldest first."""
        events = []
        while True:
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                return events

    # The two methods below need the lock held.

    def _cancel(self, job: _Job) -> None:
        # Dropped right away, so the same file can be requested again even
        # while the old thread is still winding down.
        job.stop.set()
        del self._active[job.file.id]
        if job in self._waiting:
            self._waiting.remove(job)
        self._events.put(DownloadCancelled(*job.key))

    def _start_waiting(self) -> None:
        while self._waiting and self._running < self._max_parallel:
            job = self._waiting.popleft()
            self._running += 1
            # daemon: a stuck connection must not keep Blender from quitting
            threading.Thread(target=self._run, args=(job,), daemon=True).start()

    # Worker threads.

    def _run(self, job: _Job) -> None:
        end: DownloadEvent
        try:
            path = self._cache.store(job.file, self._chunks(job))
            end = DownloadFinished(*job.key, path)
        except _Stopped:
            end = DownloadCancelled(*job.key)  # already reported by _cancel
        except Exception as e:  # anything else must reach the user, not kill the thread
            end = DownloadFailed(*job.key, str(e) or repr(e))
        with self._lock:
            self._running -= 1
            if self._active.get(job.file.id) is job:
                del self._active[job.file.id]
                self._events.put(end)
            self._start_waiting()

    def _chunks(self, job: _Job) -> Iterator[bytes]:
        received, last_report = 0, 0.0
        with closing(self._backend.download_file(job.file.id)) as chunks:
            for chunk in chunks:
                if job.stop.is_set():
                    raise _Stopped
                received += len(chunk)
                now = time.monotonic()
                if now - last_report >= PROGRESS_INTERVAL or received == job.file.size:
                    last_report = now
                    self._report_progress(job, received)
                yield chunk

    def _report_progress(self, job: _Job, received: int) -> None:
        with self._lock:
            if self._active.get(job.file.id) is job:  # nothing may follow Cancelled
                self._events.put(DownloadProgress(*job.key, received, job.file.size))
