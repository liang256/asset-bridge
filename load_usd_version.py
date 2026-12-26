"""Sync Mesh Sequence Cache modifiers with a chosen USD version.

Every mesh prim path in the USD gets exactly one MSC modifier. All modifiers
share one CacheFile datablock, so switching versions repoints every modifier at
once -- including ones whose prim no longer exists (they go broken on purpose
instead of silently staying on an old version). New prim objects parent to one
Root Empty per asset, so moving that Empty keeps the layout across versions.

Run in Blender's Text Editor (or install as add-on); panel: 3D View > N > Asset Bridge.
"""

from __future__ import annotations

bl_info = {"name": "Asset Bridge USD Versions", "blender": (4, 0, 0), "category": "Import-Export"}

import os
from typing import Literal

import bpy
from pxr import Usd, UsdGeom

CACHE_NAME: str = "asset_cache"
KEY_PROP: str = "asset_bridge_asset"  # custom prop on our CacheFile and Root Empty = version folder's NAME
USD_EXTS: tuple[str, ...] = (".usd", ".usda", ".usdc", ".usdz")

EnumItem = tuple[str, str, str]  # (identifier, label, description)
OperatorResult = set[Literal['FINISHED', 'CANCELLED']]


# ---------------------------------------------------------------- core logic

def mesh_prim_paths(usd_file: str) -> list[str]:
    stage = Usd.Stage.Open(usd_file)
    return [str(p.GetPath()) for p in stage.Traverse() if p.IsA(UsdGeom.Mesh)]


def folder_key(folder: str) -> str:
    """Folder NAME only (not full path), so the tag survives moving the
    .blend + versions to another machine / OS."""
    return os.path.basename(os.path.normpath(folder))


def asset_key(usd_file: str) -> str:
    """One asset = one version folder."""
    return folder_key(os.path.dirname(usd_file))


def is_ours(cache: bpy.types.CacheFile | None, key: str) -> bool:
    return cache is not None and cache.get(KEY_PROP) == key


def existing_modifiers(key: str) -> dict[str, bpy.types.MeshSequenceCacheModifier]:
    """prim_path -> MSC modifier, only modifiers using one of OUR caches."""
    out: dict[str, bpy.types.MeshSequenceCacheModifier] = {}
    for ob in bpy.data.objects:
        for m in ob.modifiers:
            if m.type == 'MESH_SEQUENCE_CACHE' and is_ours(m.cache_file, key):
                out[m.object_path] = m
    return out


def get_cache(usd_file: str, key: str) -> bpy.types.CacheFile:
    # Identify by tag, never by name: a user cache that happens to be called
    # "asset_cache" is left alone; single-user copies keep the tag and are found.
    ours = [c for c in bpy.data.cache_files if is_ours(c, key)]
    if ours:
        return max(ours, key=lambda c: c.users)
    before = set(bpy.data.cache_files)
    bpy.ops.cachefile.open(filepath=usd_file)
    cache = (set(bpy.data.cache_files) - before).pop()
    cache[KEY_PROP] = key
    cache.name = CACHE_NAME  # cosmetic; Blender adds .001 if the name is taken
    return cache


def find_cache(key: str) -> bpy.types.CacheFile | None:
    ours = [c for c in bpy.data.cache_files if is_ours(c, key)]
    return max(ours, key=lambda c: c.users) if ours else None


def find_root(key: str) -> bpy.types.Object | None:
    # Identify by tag, never by name: a user Empty that happens to share the name is left alone.
    for ob in bpy.data.objects:
        if ob.type == 'EMPTY' and ob.get(KEY_PROP) == key:
            return ob
    return None


def get_root(key: str) -> bpy.types.Object:
    """One Empty per asset. Artists move it; new prims inherit that layout."""
    root = find_root(key)
    if root is not None:
        return root
    root = bpy.data.objects.new(f"{key}_root", None)
    bpy.context.scene.collection.objects.link(root)
    root[KEY_PROP] = key
    return root


def load(usd_file: str) -> list[str]:
    """Point all our MSC modifiers at usd_file; return newly created prim paths."""
    usd_file = os.path.abspath(bpy.path.abspath(usd_file))
    key = asset_key(usd_file)
    cache = get_cache(usd_file, key)
    cache.filepath = usd_file

    mods = existing_modifiers(key)
    for m in mods.values():          # repoint ALL, including gone prims
        m.cache_file = cache

    stray = [c for c in bpy.data.cache_files      # unused copies of our cache
             if c != cache and is_ours(c, key) and c.users == 0]
    if stray:
        bpy.data.batch_remove(stray)

    root = get_root(key)
    created: list[str] = []
    for prim_path in mesh_prim_paths(usd_file):
        if prim_path in mods:
            continue
        name = prim_path.strip("/").replace("/", "_")
        ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
        bpy.context.scene.collection.objects.link(ob)
        ob.parent = root  # identity local: sits at the USD pose relative to the moved root
        m = ob.modifiers.new("MeshSequenceCache", 'MESH_SEQUENCE_CACHE')
        m.cache_file = cache
        m.object_path = prim_path
        created.append(prim_path)
    return created


# ---------------------------------------------------------------------- UI

_ITEMS: list[EnumItem] = []  # keep enum strings alive (Blender dynamic-enum requirement)


def _list_usd(self: bpy.types.Scene, ctx: bpy.types.Context) -> list[EnumItem]:
    global _ITEMS
    d = bpy.path.abspath(ctx.scene.ab_root_dir)
    files = sorted(f for f in os.listdir(d) if f.lower().endswith(USD_EXTS)) if os.path.isdir(d) else []
    _ITEMS = [(f, f, "") for f in files] or [("", "(no usd files)", "")]
    return _ITEMS


class ASSET_BRIDGE_OT_load_version(bpy.types.Operator):
    bl_idname = "asset_bridge.load_version"
    bl_label = "Load Version"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, ctx: bpy.types.Context) -> OperatorResult:
        s = ctx.scene
        if not s.ab_usd_version:
            self.report({'ERROR'}, "No USD file selected")
            return {'CANCELLED'}
        path = os.path.join(bpy.path.abspath(s.ab_root_dir), s.ab_usd_version)
        created = load(path)
        self.report({'INFO'}, f"Loaded {s.ab_usd_version}; new prims: {created or 'none'}")
        return {'FINISHED'}


class ASSET_BRIDGE_PT_panel(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Bridge"
    bl_label = "USD Versions"

    def draw(self, ctx: bpy.types.Context) -> None:
        col = self.layout.column()
        col.prop(ctx.scene, "ab_root_dir")
        col.prop(ctx.scene, "ab_usd_version")
        col.operator(ASSET_BRIDGE_OT_load_version.bl_idname)
        cache = find_cache(folder_key(bpy.path.abspath(ctx.scene.ab_root_dir)))
        if cache:
            col.label(text=f"Current: {os.path.basename(cache.filepath)}")


_CLASSES: tuple[type, ...] = (ASSET_BRIDGE_OT_load_version, ASSET_BRIDGE_PT_panel)


def register() -> None:
    bpy.types.Scene.ab_root_dir = bpy.props.StringProperty(name="Root Dir", subtype='DIR_PATH')
    bpy.types.Scene.ab_usd_version = bpy.props.EnumProperty(name="Version", items=_list_usd)
    for c in _CLASSES:
        bpy.utils.register_class(c)


def unregister() -> None:
    for c in reversed(_CLASSES):
        bpy.utils.unregister_class(c)
    del bpy.types.Scene.ab_usd_version
    del bpy.types.Scene.ab_root_dir


if __name__ == "__main__":
    register()
