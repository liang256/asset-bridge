import hashlib
import socket
import threading
import time
from dataclasses import replace

import pytest
import uvicorn

from asset_bridge.backend.base import BackendError, NotFoundError, VersionEntry
from asset_bridge.backend.http import HttpBackend
from asset_bridge.services.cache import FileCache
from asset_bridge.services.coordinator import LoadCoordinator, LoadReady
from asset_bridge.services.downloads import DownloadCancelled, DownloadProgress, DownloadService
from mock_backend.app import app


@pytest.fixture(scope="module")
def url():
    sock = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    server.should_exit = True
    thread.join(5)


@pytest.fixture
def backend(url):
    return HttpBackend(url)


def test_assets(backend):
    assets = backend.find_assets()
    assert [a.name for a in assets] == ["Xmas Tree", "Xmas Tree Spin"]
    assert backend.find_assets("xmas tree spin") == [assets[1]]
    assert backend.get_asset("asset-xmas-tree") == assets[0]


def test_versions_and_download(backend):
    entries = backend.list_versions("asset-xmas-tree")
    assert [e.version.id for e in entries] == ["tree-c", "tree-b", "tree-a"]
    file = entries[0].file
    content = b"".join(backend.download_file(file.id))
    assert (hashlib.sha256(content).hexdigest(), len(content)) == (file.id, file.size)


def test_not_found(backend):
    with pytest.raises(NotFoundError):
        backend.get_asset("nope")
    with pytest.raises(NotFoundError):
        backend.get_asset("a/../b?c")  # ids are escaped, not treated as a path
    with pytest.raises(NotFoundError):
        list(backend.download_file("nope"))


def test_unreachable_and_bad_answers(url):
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    with pytest.raises(BackendError):
        HttpBackend(f"http://127.0.0.1:{port}").find_assets()
    with pytest.raises(BackendError):  # an HTML page instead of JSON
        HttpBackend(url)._get_json("/docs")
    with pytest.raises(ValueError):
        HttpBackend("file:///etc")


def test_cancel_a_real_slow_download(backend, tmp_path, monkeypatch):
    monkeypatch.setenv("MOCK_KBPS", "50")
    file = backend.list_versions("asset-xmas-tree")[0].file
    service = DownloadService(backend, FileCache(tmp_path))
    service.request(file)
    events, deadline = [], time.monotonic() + 5
    while not events and time.monotonic() < deadline:
        time.sleep(0.01)
        events += service.poll_events()
    assert isinstance(events[0], DownloadProgress)
    assert events[0].received < file.size
    assert service.cancel(file.id)
    while any(p.is_file() for p in tmp_path.rglob("*")) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    assert isinstance(service.poll_events()[-1], DownloadCancelled)


def test_shared_file_downloads_once_and_loads_for_both_assets(backend, tmp_path):
    version, file = backend.list_versions("asset-xmas-tree")[-1]
    other = replace(version, id="other-a", asset_id="other")
    entries = [VersionEntry(version, file), VersionEntry(other, file)]
    coordinator = LoadCoordinator(DownloadService(backend, FileCache(tmp_path)))
    for e in entries:
        coordinator.request_load(e)
    ready, deadline = [], time.monotonic() + 5
    while len(ready) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
        ready += [e for e in coordinator.poll() if isinstance(e, LoadReady)]
    assert {r.version_id for r in ready} == {"tree-a", "other-a"}
    assert [p.name for p in tmp_path.iterdir()] == [file.id + ".usda"]
