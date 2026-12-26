import hashlib
import threading
import time
from datetime import datetime, timezone

import pytest

from asset_bridge.backend.base import BackendError, VersionEntry
from asset_bridge.core.models import Asset, File, Version
from asset_bridge.services.browser import Browser
from asset_bridge.services.cache import FileCache

CONTENT = b"usd"
FILE = File(hashlib.sha256(CONTENT).hexdigest(), "usd", ".usda", len(CONTENT))
ASSET = Asset("a", "Tree", "model")


class FakeBackend:
    def __init__(self):
        self.gates = {}  # query -> event it waits for
        self.content = CONTENT

    def find_assets(self, query=""):
        if query in self.gates:
            self.gates[query].wait(5)
        if query == "fail":
            raise BackendError("no connection")
        return [Asset(query, query, "model")]

    def get_asset(self, asset_id):
        return ASSET

    def list_versions(self, asset_id):
        return [VersionEntry(Version("v1", "a", FILE.id, datetime.now(timezone.utc)), FILE)]

    def download_file(self, file_id):
        yield self.content


@pytest.fixture
def backend():
    return FakeBackend()


@pytest.fixture
def browser(backend, tmp_path):
    b = Browser(backend, FileCache(tmp_path))
    yield b
    b.shutdown()


def poll_until(browser, condition):
    ready, deadline = [], time.monotonic() + 5
    while not condition(ready):
        assert time.monotonic() < deadline, "timed out"
        ready += browser.poll()[1]
        time.sleep(0.005)
    return ready


def test_only_the_latest_search_shows(browser, backend):
    backend.gates["slow"] = threading.Event()
    browser.search("slow")
    browser.search("fast")
    poll_until(browser, lambda _: not browser.searching)
    backend.gates["slow"].set()
    time.sleep(0.05)
    browser.poll()
    assert [a.name for a in browser.assets] == ["fast"]


def test_search_error_shows_then_clears(browser):
    browser.search("fail")
    poll_until(browser, lambda _: browser.error)
    assert browser.error == "no connection"
    assert not browser.searching
    browser.search("ok")
    assert browser.error == ""


def test_select_then_load(browser):
    browser.select_asset("a")
    poll_until(browser, lambda _: browser.versions)
    assert browser.selected == ASSET
    assert FILE.id not in browser.cached
    browser.load("v1")
    assert browser.will_load("v1")
    assert FILE.id in browser.progress
    [ready] = poll_until(browser, lambda ready: ready)
    assert (ready.version_id, ready.path.read_bytes()) == ("v1", CONTENT)
    assert FILE.id in browser.cached
    assert browser.progress == {}
    assert browser.poll() == (False, [])


def test_failed_download_shows_and_can_be_retried(browser, backend):
    backend.content = b"bad"
    browser.select_asset("a")
    poll_until(browser, lambda _: browser.versions)
    browser.load("v1")
    poll_until(browser, lambda _: browser.file_errors)
    assert browser.progress == {}
    assert not browser.will_load("v1")
    backend.content = CONTENT
    browser.load("v1")
    assert browser.file_errors == {}
    poll_until(browser, lambda ready: ready)
