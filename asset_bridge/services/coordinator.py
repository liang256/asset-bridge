"""Connects downloading to loading: "load this version once its file is here"."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..backend.base import VersionEntry
from .downloads import DownloadEvent, DownloadFinished, DownloadProgress, DownloadService


@dataclass(frozen=True)
class LoadReady:
    """The file is cached: load it now, on the main thread."""

    asset_id: str
    version_id: str
    path: Path


@dataclass(frozen=True)
class _PendingLoad:
    version_id: str
    file_id: str
    download_id: int


class LoadCoordinator:
    """Use from one thread only (Blender's main thread). Never blocks on the network."""

    def __init__(self, downloads: DownloadService) -> None:
        self._downloads = downloads
        self._pending: dict[str, _PendingLoad] = {}  # by asset id: only the latest request

    def request_load(self, entry: VersionEntry) -> None:
        """Download if needed, then load. Replaces the asset's earlier request,
        whose download still finishes and stays cached."""
        version, file = entry
        download_id = self._downloads.request(file)
        self._pending[version.asset_id] = _PendingLoad(version.id, file.id, download_id)

    def cancel_download(self, file_id: str) -> None:
        """Also drops every load waiting for the file, even if it just finished."""
        self._downloads.cancel(file_id)
        self._drop(lambda p: p.file_id == file_id)

    def forget_pending_loads(self) -> None:
        """Call when another .blend is opened. Downloads carry on."""
        self._pending.clear()

    def pending_version(self, asset_id: str) -> str | None:
        pending = self._pending.get(asset_id)
        return pending.version_id if pending else None

    def poll(self) -> list[DownloadEvent | LoadReady]:
        """Download events since the last call, each LoadReady right after its Finished."""
        out: list[DownloadEvent | LoadReady] = []
        for event in self._downloads.poll_events():
            out.append(event)
            if isinstance(event, DownloadProgress):
                continue
            # Matching the download, not the file, ignores the end of an older
            # attempt when the same file was requested again.
            ended = self._drop(lambda p: p.download_id == event.download_id)
            if isinstance(event, DownloadFinished):
                out += [LoadReady(a, p.version_id, event.path) for a, p in ended.items()]
        return out

    def _drop(self, matches: Callable[[_PendingLoad], bool]) -> dict[str, _PendingLoad]:
        dropped = {a: p for a, p in self._pending.items() if matches(p)}
        for asset_id in dropped:
            del self._pending[asset_id]
        return dropped
