from datetime import datetime, timezone
from pathlib import Path

import pytest

from asset_bridge.backend.base import VersionEntry
from asset_bridge.core.models import File, Version
from asset_bridge.services.coordinator import LoadCoordinator, LoadReady
from asset_bridge.services.downloads import DownloadCancelled, DownloadFailed, DownloadFinished


class FakeDownloads:
    """The test decides when each download ends."""

    def __init__(self):
        self.active, self.events, self.count = {}, [], 0

    def request(self, file):
        if file.id not in self.active:
            self.count += 1
            self.active[file.id] = self.count
        return self.active[file.id]

    def cancel(self, file_id):
        if file_id not in self.active:
            return False
        self.events.append(DownloadCancelled(self.active.pop(file_id), file_id))
        return True

    def finish(self, file_id):
        self.events.append(DownloadFinished(self.active.pop(file_id), file_id, Path(file_id)))

    def fail(self, file_id):
        self.events.append(DownloadFailed(self.active.pop(file_id), file_id, "boom"))

    def poll_events(self):
        events, self.events = self.events, []
        return events


def entry(asset_id, version_id, file_id):
    now = datetime.now(timezone.utc)
    return VersionEntry(Version(version_id, asset_id, file_id, now), File(file_id, "usd", ".usda", 1))


V2, V3 = entry("a", "v2", "f2"), entry("a", "v3", "f3")


@pytest.fixture
def downloads():
    return FakeDownloads()


@pytest.fixture
def coordinator(downloads):
    return LoadCoordinator(downloads)


def loads(coordinator):
    return [(e.asset_id, e.version_id) for e in coordinator.poll() if isinstance(e, LoadReady)]


def test_loads_once_when_the_download_finishes(coordinator, downloads):
    coordinator.request_load(V2)
    assert coordinator.pending_version("a") == "v2"
    assert loads(coordinator) == []
    downloads.finish("f2")
    finished, ready = coordinator.poll()
    assert isinstance(finished, DownloadFinished)
    assert ready == LoadReady("a", "v2", Path("f2"))
    assert coordinator.pending_version("a") is None
    assert coordinator.poll() == []


@pytest.mark.parametrize("order", [("f2", "f3"), ("f3", "f2")])
def test_only_the_latest_request_loads(coordinator, downloads, order):
    coordinator.request_load(V2)
    coordinator.request_load(V3)
    loaded = []
    for file_id in order:
        downloads.finish(file_id)
        loaded += loads(coordinator)
    assert loaded == [("a", "v3")]


def test_newer_request_wins_over_a_finish_not_polled_yet(coordinator, downloads):
    coordinator.request_load(V2)
    downloads.finish("f2")
    coordinator.request_load(V3)
    assert loads(coordinator) == []
    downloads.finish("f3")
    assert loads(coordinator) == [("a", "v3")]


def test_assets_are_independent_and_can_share_a_file(coordinator, downloads):
    coordinator.request_load(V2)
    coordinator.request_load(entry("b", "b1", "f2"))
    downloads.finish("f2")
    assert loads(coordinator) == [("a", "v2"), ("b", "b1")]


def test_opening_another_blend_forgets_loads_but_not_downloads(coordinator, downloads):
    coordinator.request_load(V2)
    coordinator.forget_pending_loads()
    assert "f2" in downloads.active
    downloads.finish("f2")
    assert loads(coordinator) == []


def test_cancel_drops_the_load_even_if_it_just_finished(coordinator, downloads):
    coordinator.request_load(V2)
    downloads.finish("f2")
    coordinator.cancel_download("f2")
    assert loads(coordinator) == []


def test_failure_drops_the_load(coordinator, downloads):
    coordinator.request_load(V2)
    downloads.fail("f2")
    assert loads(coordinator) == []
    assert coordinator.pending_version("a") is None


@pytest.mark.parametrize("end", ["cancel", "fail"])
def test_retry_survives_the_end_of_the_old_attempt(coordinator, downloads, end):
    coordinator.request_load(V2)
    getattr(downloads, end)("f2")  # its event is still queued
    coordinator.request_load(V2)
    assert loads(coordinator) == []
    assert coordinator.pending_version("a") == "v2"
    downloads.finish("f2")
    assert loads(coordinator) == [("a", "v2")]
