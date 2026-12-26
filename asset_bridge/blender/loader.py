"""Shows a cached USD file through Mesh Sequence Cache modifiers.

One shared CacheFile per asset, one modifier per mesh prim. Switching versions
repoints every modifier at once, including those whose prim is gone: they break
visibly instead of keeping stale data. New prim objects parent to one Root Empty
per asset, so moving that Empty keeps the layout across versions.

The .blend is the only state: our CacheFiles and Root Empties carry the asset id.
"""

from __future__ import annotations

from pathlib import Path

import bpy

ASSET_ID = "asset_bridge_asset_id"
ASSET_NAME = "asset_bridge_asset_name"
VERSION_ID = "asset_bridge_version_id"

LOADABLE_FORMATS = {"usd"}


def cannot_load_reason(file_format: str) -> str:
    """Empty if there is a loader. Asset.type will matter here once loaders differ."""
    return "" if file_format in LOADABLE_FORMATS else f"No loader for '{file_format}' files yet"


def loaded_assets() -> dict[str, bpy.types.CacheFile]:
    """asset id -> its CacheFile, for every asset in this .blend."""
    out: dict[str, bpy.types.CacheFile] = {}
    for cache in bpy.data.cache_files:
        asset_id = cache.get(ASSET_ID)
        if asset_id and cache.users and cache.library is None:
            if asset_id not in out or cache.users > out[asset_id].users:
                out[asset_id] = cache
    return out


def load(asset_id: str, asset_name: str, version_id: str, path: Path) -> list[str]:
    """Show this version. Returns the prim paths that got a new object."""
    prim_paths = _mesh_prim_paths(path)  # first: a bad file must not change the scene

    modifiers = _modifiers(asset_id)
    cache = loaded_assets().get(asset_id) or _new_cache_file(path)
    cache.name = asset_name
    cache.filepath = str(path)
    cache[ASSET_ID] = asset_id
    cache[ASSET_NAME] = asset_name
    cache[VERSION_ID] = version_id
    for modifier in modifiers:  # also gathers single-user copies back onto one cache
        modifier.cache_file = cache

    known = {m.object_path for m in modifiers}
    created = [p for p in prim_paths if p not in known]
    root = _root_empty(asset_id, asset_name)
    if created:
        collection = _collection(asset_id, asset_name)
        for prim_path in created:
            _new_object(prim_path, cache, collection, root)
    return created


def _mesh_prim_paths(path: Path) -> list[str]:
    from pxr import Usd, UsdGeom  # slow to import, so not at startup

    stage = Usd.Stage.Open(str(path))
    return [str(p.GetPath()) for p in stage.Traverse() if p.IsA(UsdGeom.Mesh)]


def _modifiers(asset_id: str) -> list[bpy.types.MeshSequenceCacheModifier]:
    return [
        m
        for ob in bpy.data.objects
        if ob.library is None and ob.users_scene
        for m in ob.modifiers
        if m.type == 'MESH_SEQUENCE_CACHE' and m.cache_file and m.cache_file.get(ASSET_ID) == asset_id
    ]


def _new_cache_file(path: Path) -> bpy.types.CacheFile:
    before = set(bpy.data.cache_files)
    bpy.ops.cachefile.open(filepath=str(path))  # bpy.data.cache_files has no new()
    return (set(bpy.data.cache_files) - before).pop()


def _new_object(
    prim_path: str,
    cache: bpy.types.CacheFile,
    collection: bpy.types.Collection,
    root: bpy.types.Object,
) -> None:
    name = prim_path.strip("/").replace("/", "_")
    ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    collection.objects.link(ob)
    ob.parent = root  # identity local: sits at the USD pose relative to the moved root
    modifier = ob.modifiers.new("MeshSequenceCache", 'MESH_SEQUENCE_CACHE')
    modifier.cache_file = cache
    modifier.object_path = prim_path


def _root_empty(asset_id: str, asset_name: str) -> bpy.types.Object:
    """One Empty per asset. Artists move it; new prims inherit that layout."""
    for ob in bpy.data.objects:
        if ob.library is None and ob.type == 'EMPTY' and ob.get(ASSET_ID) == asset_id:
            return ob
    ob = bpy.data.objects.new(f"{asset_name}_root", None)
    bpy.context.scene.collection.objects.link(ob)
    ob[ASSET_ID] = asset_id
    return ob


def _collection(asset_id: str, asset_name: str) -> bpy.types.Collection:
    root = bpy.context.scene.collection
    for collection in root.children_recursive:
        if collection.library is None and collection.get(ASSET_ID) == asset_id:
            return collection
    collection = bpy.data.collections.new(asset_name)
    collection[ASSET_ID] = asset_id
    root.children.link(collection)
    return collection
