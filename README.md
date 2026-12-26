# asset-bridge

Blender add-on that keeps **one Mesh Sequence Cache modifier per USD mesh prim** while you switch between versions of an asset.

Prims can come and go between versions:

```
v1.usd {/tree}
v2.usd {/tree, /stone}   # /stone is new → create its modifier
v3.usd {/stone}          # /tree is gone → its modifier is left broken
```

## Usage

1. Install `load_usd_version.py` (Preferences → Add-ons → Install from Disk), or run it in the Text Editor.
2. 3D View → `N` → **Asset Bridge** tab.
3. Set **Root Dir** to the folder holding all versions, pick a **Version**, press **Load Version**.

## Design

- **One shared CacheFile per asset.** Changing its path switches every modifier at once, so none is left on an old version.
- **Gone prims stay, broken.** Their modifier still points at the new file, so you can see what was removed instead of keeping stale data.
- **The scene is the state.** Modifiers are matched by their `object_path`, so nothing extra is stored.
- **Cache found by tag, not name.** Our CacheFile has an `asset_bridge_asset` property, so a user's own `asset_cache` is never touched.
- **Tag = folder name, not full path.** The .blend still matches after moving to another machine or OS.
- **One folder = one asset.** All versions of an asset live in one folder; the dropdown lists the USD files there.
