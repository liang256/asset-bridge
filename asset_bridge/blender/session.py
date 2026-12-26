"""The running Browser, and the timer that brings its results to the main thread."""

from __future__ import annotations

import traceback

import bpy
from bpy.app.handlers import persistent

from ..backend.http import HttpBackend
from ..services.browser import Browser
from ..services.cache import FileCache
from . import loader

PACKAGE = __package__.rpartition(".")[0]  # the add-on's own id
POLL_INTERVAL = 0.1  # seconds

_browser: Browser | None = None


def preferences() -> bpy.types.AddonPreferences:
    return bpy.context.preferences.addons[PACKAGE].preferences


def current() -> Browser | None:
    """For drawing: never creates anything."""
    return _browser


def browser() -> Browser:
    """For commands. Raises ValueError if the preferences are unusable."""
    global _browser
    if _browser is None:
        prefs = preferences()
        root = bpy.path.abspath(prefs.cache_dir) or bpy.utils.extension_path_user(PACKAGE, path="cache")
        _browser = Browser(HttpBackend(prefs.base_url), FileCache(root))
    return _browser


def reset() -> None:
    """Stop everything. The next command starts afresh with the current preferences."""
    global _browser
    if _browser is not None:
        _browser.shutdown()
        _browser = None


def tick() -> float:
    try:
        _poll()
    except Exception:  # an escaping error would end the timer for good
        traceback.print_exc()
    return POLL_INTERVAL


def _poll() -> None:
    if _browser is None:
        return
    changed, ready = _browser.poll()
    for item in ready:
        try:
            loader.load(item.asset_id, _asset_name(item.asset_id), item.version_id, item.path)
            bpy.ops.ed.undo_push(message="Load Asset Version")
        except Exception as e:
            traceback.print_exc()
            _browser.error = f"Could not load: {e}"
    if changed:
        redraw()


def _asset_name(asset_id: str) -> str:
    known = [*_browser.assets, *([_browser.selected] if _browser.selected else [])]
    for asset in known:
        if asset.id == asset_id:
            return asset.name
    cache = loader.loaded_assets().get(asset_id)
    return cache[loader.ASSET_NAME] if cache else asset_id


def redraw() -> None:
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


@persistent
def _on_file_opened(*_args) -> None:
    if _browser is not None:
        _browser.forget_pending_loads()


def register() -> None:
    bpy.app.handlers.load_post.append(_on_file_opened)
    bpy.app.timers.register(tick, first_interval=POLL_INTERVAL, persistent=True)


def unregister() -> None:
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    bpy.app.handlers.load_post.remove(_on_file_opened)
    reset()
