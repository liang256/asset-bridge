"""Panel, operators and preferences. Draws Browser state and sends it commands."""

from __future__ import annotations

import bpy

from ..backend.base import VersionEntry
from ..services.browser import Browser
from . import loader, session


class _Command:
    """An operator that sends one command to the Browser."""

    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, _context):
        if not bpy.app.online_access:
            cls.poll_message_set("Turn on Allow Online Access in Preferences > System")
            return False
        return True

    def execute(self, context):
        try:
            self.send(session.browser(), context)
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        session.redraw()
        return {'FINISHED'}


class ASSET_BRIDGE_OT_search(_Command, bpy.types.Operator):
    """Find assets by name or id. Leave empty to list all"""

    bl_idname = "asset_bridge.search"
    bl_label = "Search Assets"

    def send(self, browser: Browser, context) -> None:
        browser.search(context.window_manager.asset_bridge_query)


class ASSET_BRIDGE_OT_select_asset(_Command, bpy.types.Operator):
    """Show this asset's versions"""

    bl_idname = "asset_bridge.select_asset"
    bl_label = "Show Versions"

    asset_id: bpy.props.StringProperty()

    def send(self, browser: Browser, _context) -> None:
        browser.select_asset(self.asset_id)


class ASSET_BRIDGE_OT_load_version(_Command, bpy.types.Operator):
    """Load this version, downloading it first if needed"""

    bl_idname = "asset_bridge.load_version"
    bl_label = "Load"

    version_id: bpy.props.StringProperty()

    def send(self, browser: Browser, _context) -> None:
        browser.load(self.version_id)


class ASSET_BRIDGE_OT_cancel_download(_Command, bpy.types.Operator):
    """Stop this download"""

    bl_idname = "asset_bridge.cancel_download"
    bl_label = "Cancel Download"

    file_id: bpy.props.StringProperty()

    def send(self, browser: Browser, _context) -> None:
        browser.cancel_download(self.file_id)


class ASSET_BRIDGE_PT_panel(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Bridge"
    bl_label = "Asset Bridge"

    def draw(self, context):
        layout = self.layout
        if not bpy.app.online_access:
            col = layout.column(align=True)
            col.label(text="Blender is offline", icon='INTERNET_OFFLINE')
            col.label(text="Preferences > System > Allow Online Access")

        browser = session.current()
        loaded = loader.loaded_assets()
        if loaded:
            col = layout.column(align=True)
            col.label(text="In This File")
            for asset_id, cache in loaded.items():
                selected = browser is not None and browser.selected_id == asset_id
                _asset_button(col, asset_id, cache.get(loader.ASSET_NAME, asset_id), selected)

        row = layout.row(align=True)
        row.prop(context.window_manager, "asset_bridge_query", text="", icon='VIEWZOOM')
        row.operator(ASSET_BRIDGE_OT_search.bl_idname, text="Search")
        if browser is None:
            return
        if browser.error:
            layout.label(text=browser.error, icon='ERROR')
        if browser.searching:
            layout.label(text="Searching...")

        col = layout.column(align=True)
        for asset in browser.assets:
            _asset_button(col, asset.id, asset.name, asset.id == browser.selected_id)
        if browser.selecting:
            layout.label(text="Getting versions...")
        if browser.selected:
            _draw_versions(layout, browser, loaded.get(browser.selected_id))


def _asset_button(layout, asset_id: str, name: str, selected: bool) -> None:
    op = layout.operator(ASSET_BRIDGE_OT_select_asset.bl_idname, text=name, depress=selected)
    op.asset_id = asset_id


def _draw_versions(layout, browser: Browser, cache: bpy.types.CacheFile | None) -> None:
    box = layout.box()
    box.label(text=f"{browser.selected.name} ({browser.selected.type})")
    current = cache.get(loader.VERSION_ID) if cache else None
    if not browser.versions:
        box.label(text="No versions yet")
    for index, entry in enumerate(browser.versions):
        # numbers are for display only: they come from the time order, never stored
        _draw_version(box, browser, entry, len(browser.versions) - index, current)


def _draw_version(
    layout, browser: Browser, entry: VersionEntry, number: int, current: str | None
) -> None:
    version, file = entry
    is_current = version.id == current
    col = layout.column(align=True)
    row = col.row(align=True)
    icon = 'RADIOBUT_ON' if is_current else 'RADIOBUT_OFF'
    row.label(text=f"v{number}", icon=icon)
    if file.id in browser.cached:
        row.label(text="", icon='DISK_DRIVE')

    reason = loader.cannot_load_reason(file.format)
    downloading = browser.progress.get(file.id)
    if reason:
        col.label(text=reason, icon='INFO')
    elif downloading is None or not browser.will_load(version.id):
        op = row.operator(ASSET_BRIDGE_OT_load_version.bl_idname, text="Reload" if is_current else "Load")
        op.version_id = version.id
    date = version.created_at.astimezone().strftime("%Y-%m-%d %H:%M")
    col.label(text=date, icon='BLANK1')
    if version.message:
        col.label(text=version.message, icon='BLANK1')
    if downloading:
        received, total = downloading
        row = col.row(align=True)
        factor = received / total if total else 0.0
        row.progress(factor=factor, text=f"{factor:.0%}" if received else "Waiting...")
        row.operator(ASSET_BRIDGE_OT_cancel_download.bl_idname, text="", icon='X').file_id = file.id
    if file.id in browser.file_errors:
        col.label(text=browser.file_errors[file.id], icon='ERROR')


def _reset(_self, _context) -> None:
    session.reset()


class ASSET_BRIDGE_preferences(bpy.types.AddonPreferences):
    bl_idname = session.PACKAGE

    base_url: bpy.props.StringProperty(
        name="Backend URL", default="http://127.0.0.1:8000", update=_reset
    )
    cache_dir: bpy.props.StringProperty(
        name="Cache Folder",
        description="Where downloads are kept. Leave empty for the add-on's own folder",
        subtype='DIR_PATH',
        update=_reset,
    )

    def draw(self, _context):
        self.layout.prop(self, "base_url")
        self.layout.prop(self, "cache_dir")


_CLASSES = (
    ASSET_BRIDGE_preferences,
    ASSET_BRIDGE_OT_search,
    ASSET_BRIDGE_OT_select_asset,
    ASSET_BRIDGE_OT_load_version,
    ASSET_BRIDGE_OT_cancel_download,
    ASSET_BRIDGE_PT_panel,
)


def register() -> None:
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.asset_bridge_query = bpy.props.StringProperty(
        name="Search", description="Asset name or id. Leave empty to list all", options={'SKIP_SAVE'}
    )


def unregister() -> None:
    del bpy.types.WindowManager.asset_bridge_query
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
