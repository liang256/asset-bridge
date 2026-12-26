import hashlib
import threading
import time

import pytest

from asset_bridge.core.models import File
from asset_bridge.services.cache import CorruptFileError, FileCache
from asset_bridge.services.downloads import (
    DownloadCancelled, DownloadFailed, DownloadFinished, DownloadProgress, DownloadService,
)


def make_file(content: bytes) -> File:
    return File(hashlib.sha256(content).hexdigest(), "usd", ".usda", len(content))


CONTENTS = [f"content {i}".encode() for i in range(5)]
FILES = [make_file(c) for c in CONTENTS]


class FakeBackend:
    """Sends one byte, then waits for `gate` before sending the rest."""

    def __init__(self):
        self.contents = {f.id: c for f, c in zip(FILES, CONTENTS)}
        self.gate = threading.Event()
        self.started = []

    def download_file(self, file_id):
        self.started.append(file_id)
        content = self.contents[file_id]
        yield content[:1]
        assert self.gate.wait(5)
        yield content[1:]


@pytest.fixture
def backend():
    b = FakeBackend()
    yield b
    b.gate.set()


@pytest.fixture
def cache(tmp_path):
    return FileCache(tmp_path)


@pytest.fixture
def service(backend, cache):
    s = DownloadService(backend, cache)
    yield s
    s.shutdown()


def wait_until(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


def wait_for_ends(service, count):
    ends = []

    def enough():
        ends.extend(e for e in service.poll_events() if not isinstance(e, DownloadProgress))
        return len(ends) >= count

    wait_until(enough)
    return ends


def files_in(root):
    return [p for p in root.rglob("*") if p.is_file()]


# --- cache

def test_store(cache):
    assert not cache.has(FILES[0])
    path = cache.store(FILES[0], [CONTENTS[0]])
    assert path == cache.path_for(FILES[0])
    assert path.read_bytes() == CONTENTS[0]
    assert cache.has(FILES[0])


@pytest.mark.parametrize("content", [CONTENTS[1], CONTENTS[0][:-1], CONTENTS[0] + b"x"])
def test_bad_content_leaves_nothing_behind(cache, tmp_path, content):
    with pytest.raises(CorruptFileError):
        cache.store(FILES[0], [content])
    assert files_in(tmp_path) == []


def test_unsafe_path_parts_are_rejected(cache):
    good = FILES[0]
    with pytest.raises(ValueError):
        cache.path_for(File("../x", "usd", ".usda", 1))
    with pytest.raises(ValueError):
        cache.path_for(File(good.id, "usd", "/../x", 1))


# --- service

def test_download_then_reuse_the_cache(service, backend, cache):
    backend.gate.set()
    first = service.request(FILES[0])
    [done] = wait_for_ends(service, 1)
    assert done == DownloadFinished(first, FILES[0].id, cache.path_for(FILES[0]))
    second = service.request(FILES[0])
    assert second != first
    assert service.poll_events() == [DownloadFinished(second, done.file_id, done.path)]
    assert len(backend.started) == 1


def test_at_most_three_run_and_the_rest_wait_in_order(service, backend):
    for f in FILES:
        service.request(f)
    wait_until(lambda: len(backend.started) == 3)
    time.sleep(0.05)
    assert set(backend.started) == {f.id for f in FILES[:3]}
    backend.gate.set()
    ends = wait_for_ends(service, 5)
    assert all(isinstance(e, DownloadFinished) for e in ends)


def test_repeated_requests_share_one_download(service, backend):
    assert service.request(FILES[0]) == service.request(FILES[0])
    backend.gate.set()
    assert len(wait_for_ends(service, 1)) == 1
    time.sleep(0.05)
    assert service.poll_events() == []
    assert len(backend.started) == 1


def test_cancel_running_then_request_again(service, backend, tmp_path):
    service.request(FILES[0])
    wait_until(lambda: backend.started)
    assert service.cancel(FILES[0].id)
    assert not service.cancel(FILES[0].id)
    service.request(FILES[0])
    backend.gate.set()
    cancelled, finished = wait_for_ends(service, 2)
    assert isinstance(cancelled, DownloadCancelled)
    assert isinstance(finished, DownloadFinished)
    wait_until(lambda: len(files_in(tmp_path)) == 1)


def test_cancel_waiting_never_starts_it(service, backend):
    for f in FILES[:4]:
        service.request(f)
    assert service.cancel(FILES[3].id)
    backend.gate.set()
    wait_for_ends(service, 4)
    assert FILES[3].id not in backend.started


def test_failures_are_reported_and_free_the_slot(service, backend):
    backend.gate.set()
    backend.contents[FILES[0].id] = b"corrupt"
    del backend.contents[FILES[1].id]  # the backend raises
    service.request(FILES[0])
    service.request(FILES[1])
    service.request(File("../x", "usd", ".usda", 1))  # refused by the cache
    assert all(isinstance(e, DownloadFailed) for e in wait_for_ends(service, 3))
    for f in FILES[2:]:
        service.request(f)
    assert all(isinstance(e, DownloadFinished) for e in wait_for_ends(service, 3))


def test_shutdown_cancels_everything(service, backend):
    for f in FILES:
        service.request(f)
    service.shutdown()
    ends = wait_for_ends(service, 5)
    assert all(isinstance(e, DownloadCancelled) for e in ends)
    with pytest.raises(RuntimeError):
        service.request(FILES[0])
