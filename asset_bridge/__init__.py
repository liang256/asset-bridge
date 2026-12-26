"""Asset Bridge: browse, download and load asset versions from a backend.

Only the `blender` subpackage may import bpy, so it is imported on register and
everything else stays usable, and testable, without Blender.
"""


def register() -> None:
    from . import blender

    blender.register()


def unregister() -> None:
    from . import blender

    blender.unregister()
