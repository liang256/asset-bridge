"""What the UI draws, and the commands it sends. Any DCC's UI can sit on top."""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from typing import Any

from ..backend.base import Backend, VersionEntry
from ..core.models import Asset
from .cache import FileCache
from .coordinator import LoadCoordinator, LoadReady
from .downloads import (
    DownloadCancelled, DownloadFailed, DownloadFinished, DownloadProgress, DownloadService,
)

_SEARCH, _SELECT = "search", "select"


class Browser:
    """Use from one thread only (Blender's main thread). Commands return at once;
    their results show up in the attributes after a later poll()."""

    def __init__(self, backend: Backend, cache: FileCache) -> None:
        self._backend = backend
        self._cache = cache
        self._downloads = DownloadService(backend, cache)
        self._coordinator = LoadCoordinator(self._downloads)
        self._results: queue.SimpleQueue[tuple[str, int, Callable, Any, str]] = queue.SimpleQueue()
        self._latest: dict[str, int] = {}  # kind of query -> id of the one we still want
        self._query_count = 0

        self.assets: list[Asset] = []
        self.selected_id = ""
        self.selected: Asset | None = None
        self.versions: list[VersionEntry] = []  # of the selected asset, newest first
        self.cached: set[str] = set()  # file ids known to be downloaded
        self.progress: dict[str, tuple[int, int]] = {}  # file id -> bytes received, total
        self.file_errors: dict[str, str] = {}  # file id -> why its download failed
        self.error = ""

    # --- commands

    def search(self, query: str) -> None:
        self._query(_SEARCH, lambda: self._backend.find_assets(query), self._show_assets)

    def select_asset(self, asset_id: str) -> None:
        self.selected_id, self.selected, self.versions = asset_id, None, []

        def fetch() -> tuple[Asset, list[VersionEntry], set[str]]:
            asset = self._backend.get_asset(asset_id)
            versions = self._backend.list_versions(asset_id)
            return asset, versions, {v.file.id for v in versions if self._is_cached(v)}

        self._query(_SELECT, fetch, self._show_versions)

    def load(self, version_id: str) -> None:
        """Load a version of the selected asset, downloading it first if needed."""
        entry = next((v for v in self.versions if v.version.id == version_id), None)
        if entry is None:
            self.error = "That version is no longer listed"
            return
        self.error = ""
        self.file_errors.pop(entry.file.id, None)
        self.progress.setdefault(entry.file.id, (0, entry.file.size))
        self._coordinator.request_load(entry)

    def cancel_download(self, file_id: str) -> None:
        self._coordinator.cancel_download(file_id)

    def forget_pending_loads(self) -> None:
        """Call when another .blend is opened. Downloads carry on."""
        self._coordinator.forget_pending_loads()

    def shutdown(self) -> None:
        self._latest.clear()
        self._downloads.shutdown()

    # --- state

    @property
    def searching(self) -> bool:
        return _SEARCH in self._latest

    @property
    def selecting(self) -> bool:
        return _SELECT in self._latest

    def will_load(self, version_id: str) -> bool:
        return self._coordinator.pending_version(self.selected_id) == version_id

    def poll(self) -> tuple[bool, list[LoadReady]]:
        """Returns whether anything changed, and the versions to load now."""
        changed = self._apply_results()
        ready = []
        for event in self._coordinator.poll():
            changed = True
            if isinstance(event, LoadReady):
                ready.append(event)
            elif isinstance(event, DownloadProgress):
                self.progress[event.file_id] = (event.received, event.total)
            else:
                self.progress.pop(event.file_id, None)
                if isinstance(event, DownloadFinished):
                    self.cached.add(event.file_id)
                elif isinstance(event, DownloadFailed):
                    self.file_errors[event.file_id] = event.error
                else:
                    assert isinstance(event, DownloadCancelled)
        return changed, ready

    # --- background queries

    def _query(self, kind: str, work: Callable[[], Any], done: Callable[[Any], None]) -> None:
        """Run work on a thread. A newer query of the same kind replaces this one."""
        self.error = ""
        self._query_count += 1
        number = self._latest[kind] = self._query_count

        def run() -> None:
            try:
                self._results.put((kind, number, done, work(), ""))
            except Exception as e:  # must reach the user, not kill the thread
                self._results.put((kind, number, done, None, str(e) or repr(e)))

        threading.Thread(target=run, daemon=True).start()

    def _apply_results(self) -> bool:
        changed = False
        while True:
            try:
                kind, number, done, result, error = self._results.get_nowait()
            except queue.Empty:
                return changed
            if self._latest.get(kind) != number:
                continue  # replaced by a newer query
            del self._latest[kind]
            changed = True
            if error:
                self.error = error
            else:
                done(result)

    def _show_assets(self, assets: list[Asset]) -> None:
        self.assets = assets

    def _show_versions(self, result: tuple[Asset, list[VersionEntry], set[str]]) -> None:
        self.selected, self.versions, cached = result
        self.cached -= {v.file.id for v in self.versions}
        self.cached |= cached

    def _is_cached(self, entry: VersionEntry) -> bool:
        try:
            return self._cache.has(entry.file)
        except ValueError:  # unsafe id: shown, and refused with a reason on load
            return False
