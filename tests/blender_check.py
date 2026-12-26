"""End-to-end check inside Blender, against a running mock backend.

    tests/run_blender_check.sh
"""

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

import bpy

PACKAGE = "bl_ext.user_default.asset_bridge"


def main():
    from bl_ext.user_default.asset_bridge.blender import loader, session

    prefs = bpy.context.preferences.addons[PACKAGE].preferences
    prefs.base_url = os.environ["MOCK_URL"]
    ops = bpy.ops.asset_bridge

    def wait(condition, what):
        deadline = time.monotonic() + 20
        while not condition():
            assert time.monotonic() < deadline, f"timed out: {what}"
            session.tick()  # timers don't run while a script does
            time.sleep(0.01)

    def current(asset_id):
        cache = loader.loaded_assets().get(asset_id)
        return cache.get(loader.VERSION_ID) if cache else None

    def select(asset_id):
        ops.select_asset(asset_id=asset_id)
        wait(lambda: session.current().versions, "versions")

    def load(version_id):
        ops.load_version(version_id=version_id)
        wait(lambda: current(session.current().selected_id) == version_id, version_id)

    def verts():
        """(asset id, prim path) -> evaluated vertex count"""
        depsgraph = bpy.context.evaluated_depsgraph_get()
        return {
            (m.cache_file[loader.ASSET_ID], m.object_path): len(ob.evaluated_get(depsgraph).data.vertices)
            for ob in bpy.data.objects for m in ob.modifiers if m.type == 'MESH_SEQUENCE_CACHE'
        }

    ops.search()
    wait(lambda: session.current().assets, "search")
    assert [a.name for a in session.current().assets] == ["Forest", "Forest Anim"]

    # new prims get objects; switching reuses them and changes the geometry
    select("asset-forest")
    load("forest-a")
    first = verts()
    assert set(first) == {("asset-forest", "/mesh")} and first["asset-forest", "/mesh"] > 0, first
    load("forest-c")
    third = verts()
    assert set(third) == {("asset-forest", "/mesh"), ("asset-forest", "/sphere")}, third
    assert all(third.values()) and third["asset-forest", "/mesh"] != first["asset-forest", "/mesh"], third
    print("vertices v1:", first, "v3:", third)

    # going back keeps the gone prim's object, and one CacheFile per asset
    load("forest-a")
    assert set(verts()) == set(third)
    assert len(bpy.data.cache_files) == 1

    # a second asset is independent, even with the same prim names and file
    select("asset-forest-anim")
    load("anim-a")
    assert current("asset-forest") == "forest-a"
    assert len(bpy.data.cache_files) == 2 and len(bpy.data.objects) - BASE_OBJECTS == 3
    load("anim-c")
    assert current("asset-forest") == "forest-a"
    assert bpy.data.cache_files["Forest"].filepath != bpy.data.cache_files["Forest Anim"].filepath

    # a deleted object comes back on the next load
    victim = next(o for o in bpy.data.objects for m in o.modifiers
                  if m.type == 'MESH_SEQUENCE_CACHE' and m.cache_file[loader.ASSET_ID] == "asset-forest-anim")
    bpy.data.objects.remove(victim)
    load("anim-a")
    assert ("asset-forest-anim", "/mesh") in verts()

    # a broken file changes nothing
    bad = Path(tempfile.mkdtemp()) / "bad.usda"
    bad.write_text("not usd")
    before = {c.name: c.filepath for c in bpy.data.cache_files}
    try:
        loader.load("asset-forest", "Forest", "nope", bad)
        raise SystemExit("a broken file was accepted")
    except Exception:
        pass
    assert before == {c.name: c.filepath for c in bpy.data.cache_files}
    assert current("asset-forest") == "forest-a"

    # the .blend remembers its versions; opening a file drops pending loads
    blend = os.path.join(tempfile.mkdtemp(), "scene.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    select("asset-forest")
    ops.load_version(version_id="forest-b")
    bpy.ops.wm.open_mainfile(filepath=blend)
    assert not session.current().will_load("forest-b")
    wait(lambda: not session.current().progress, "download of forest-b")
    assert (current("asset-forest"), current("asset-forest-anim")) == ("forest-a", "anim-a")
    load("forest-c")
    assert len(bpy.data.cache_files) == 2

    # turning the add-on off and on again leaves nothing behind
    bpy.ops.preferences.addon_disable(module=PACKAGE)
    assert not bpy.app.timers.is_registered(session.tick)
    bpy.ops.preferences.addon_enable(module=PACKAGE)
    bpy.ops.asset_bridge.search()


BASE_OBJECTS = len(bpy.data.objects)
try:
    main()
except BaseException:
    traceback.print_exc()
    print("BLENDER CHECK FAILED")
    sys.stdout.flush()
    os._exit(1)
print("BLENDER CHECK PASSED")
