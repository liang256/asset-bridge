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

    def points():
        """(asset id, prim name) -> evaluated vertex positions"""
        depsgraph = bpy.context.evaluated_depsgraph_get()
        return {
            (m.cache_file[loader.ASSET_ID], m.object_path.rpartition("/")[2]):
                [tuple(v.co) for v in ob.evaluated_get(depsgraph).data.vertices]
            for ob in bpy.data.objects for m in ob.modifiers if m.type == 'MESH_SEQUENCE_CACHE'
        }

    def root_empty(asset_id):
        found = [o for o in bpy.data.objects if o.type == 'EMPTY' and o.get(loader.ASSET_ID) == asset_id]
        assert len(found) == 1, found
        return found[0]

    def prim_objects(asset_id):
        return [
            ob for ob in bpy.data.objects for m in ob.modifiers
            if m.type == 'MESH_SEQUENCE_CACHE' and m.cache_file and m.cache_file.get(loader.ASSET_ID) == asset_id
        ]

    def world_loc(ob):
        bpy.context.view_layer.update()
        return tuple(ob.matrix_world.translation)

    tree, spin = "asset-xmas-tree", "asset-xmas-tree-spin"
    ops.search()
    wait(lambda: session.current().assets, "search")
    assert [a.name for a in session.current().assets] == ["Xmas Tree", "Xmas Tree Spin"]

    # v1 -> v2 keeps the prims but changes the cone; v3 adds the star
    select(tree)
    load("tree-a")
    v1 = points()
    assert set(v1) == {(tree, "trunk"), (tree, "cone")} and all(v1.values()), v1.keys()
    root = root_empty(tree)
    assert all(o.parent == root for o in prim_objects(tree))
    root.location = (5.0, 0.0, 0.0)
    load("tree-b")
    v2 = points()
    assert set(v2) == set(v1)
    assert v2[tree, "trunk"] == v1[tree, "trunk"]
    assert len(v2[tree, "cone"]) > len(v1[tree, "cone"])
    assert root_empty(tree) == root and tuple(root.location) == (5.0, 0.0, 0.0)
    load("tree-c")
    v3 = points()
    assert set(v3) == {*v2, (tree, "star")} and all(v3.values())
    star = next(o for o in prim_objects(tree) if o.modifiers[0].object_path.endswith("/star"))
    assert star.parent == root
    assert all(abs(a - b) < 1e-5 for a, b in zip(world_loc(star), (5.0, 0.0, 0.0)))
    print("vertices:", *({k[1]: len(p) for k, p in v.items()} for v in (v1, v2, v3)))

    assert {m.object_path for o in bpy.data.objects for m in o.modifiers} == {
        "/xmas_tree/geo/trunk", "/xmas_tree/geo/cone", "/xmas_tree/geo/star"}

    # going back keeps the gone prim's object, and one CacheFile per asset
    load("tree-a")
    assert set(points()) == set(v3)
    assert len(bpy.data.cache_files) == 1

    # a second asset is independent, even with the same prim names
    select(spin)
    load("spin-a")
    assert current(tree) == "tree-a"
    assert len(bpy.data.cache_files) == 2 and len(bpy.data.objects) - BASE_OBJECTS == 8
    assert all(o.parent == root_empty(spin) for o in prim_objects(spin))

    # it is v3, turning: a full turn (125 frames) is back at the start
    def star_at(frame):
        bpy.context.scene.frame_set(frame)
        return points()[spin, "star"]

    def same(a, b):
        return len(a) == len(b) and all(abs(x - y) < 1e-3 for p, q in zip(a, b) for x, y in zip(p, q))

    start = star_at(1)
    assert same(start, v3[tree, "star"])
    assert not same(start, star_at(21))
    assert same(start, star_at(126)) and same(start, star_at(251))
    bpy.context.scene.frame_set(1)

    # a deleted object comes back on the next load
    victim = next(o for o in bpy.data.objects for m in o.modifiers if m.type == 'MESH_SEQUENCE_CACHE'
                  and m.cache_file[loader.ASSET_ID] == tree and m.object_path.endswith("/trunk"))
    bpy.data.objects.remove(victim)
    select(tree)
    load("tree-b")
    assert points()[tree, "trunk"]
    restored = next(o for o in prim_objects(tree) if o.modifiers[0].object_path.endswith("/trunk"))
    assert restored.parent == root_empty(tree)
    assert all(abs(a - b) < 1e-5 for a, b in zip(world_loc(restored), (5.0, 0.0, 0.0)))
    load("tree-a")

    # a broken file changes nothing
    bad = Path(tempfile.mkdtemp()) / "bad.usda"
    bad.write_text("not usd")
    before = {c.name: c.filepath for c in bpy.data.cache_files}
    try:
        loader.load(tree, "Xmas Tree", "nope", bad)
        raise SystemExit("a broken file was accepted")
    except Exception:
        pass
    assert before == {c.name: c.filepath for c in bpy.data.cache_files}
    assert current(tree) == "tree-a"

    # the .blend remembers its versions; opening a file drops pending loads
    blend = os.path.join(tempfile.mkdtemp(), "scene.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    select(tree)
    ops.load_version(version_id="tree-b")
    bpy.ops.wm.open_mainfile(filepath=blend)
    assert not session.current().will_load("tree-b")
    wait(lambda: not session.current().progress, "download of tree-b")
    assert (current(tree), current(spin)) == ("tree-a", "spin-a")
    load("tree-c")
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
