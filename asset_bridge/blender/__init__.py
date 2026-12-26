"""The Blender side: the only code here that may import bpy."""

from __future__ import annotations

from . import session, ui


def register() -> None:
    ui.register()
    session.register()


def unregister() -> None:
    session.unregister()
    ui.unregister()
