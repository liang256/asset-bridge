# asset-bridge

Blender add-on that keeps **one Mesh Sequence Cache modifier per USD mesh prim** while you switch between versions of an asset.

Prims can come and go between versions:

```
v1.usd {/tree}
v2.usd {/tree, /stone}   # /stone is new → create its modifier
v3.usd {/stone}          # /tree is gone → its modifier is left broken
```

![Asset Bridge Demo](docs/demo.gif)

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

## Cloud versions (`asset_bridge/`)

A separate extension for Blender 4.2+ that browses, downloads and loads versions from a backend. `load_usd_version.py` above stays a self-contained script.

Set up once:

```
python3.11 -m venv .venv
.venv/bin/pip install -r mock_backend/requirements.txt
```

Try it:

1. Start the mock backend: `MOCK_KBPS=50 .venv/bin/uvicorn mock_backend.app:app --port 8000` (`MOCK_KBPS` slows downloads so you can see progress).
2. Build: `blender --command extension build --source-dir asset_bridge`, then install the zip (Preferences → Get Extensions → Install from Disk).
3. Turn on Preferences → System → **Allow Online Access**.
4. 3D View → `N` → **Asset Bridge** → **Search**, pick an asset, press **Load**.

The backend URL and cache folder are in the add-on's preferences.

Tests: `.venv/bin/python -m pytest` (no Blender needed) and `tests/run_blender_check.sh` (runs Blender in a throwaway profile).

## Architecture

- `core/`: `Asset`, `Version`, `File`. No I/O, no `bpy`.
- `backend/`: the `Backend` interface. `HttpBackend` is the REST client (stdlib only). Must not import `bpy`.
- `services/`: browse, download, cache, and load-when-ready. `Browser` is the UI-facing API; any DCC can sit on it. Must not import `bpy`.
- `blender/`: the only package that imports `bpy`. Panel, session timer, USD Mesh Sequence Cache loader.
- `load_usd_version.py` stays a standalone local swapper. It does not use the extension.
- USD and `mock_backend/` are the first implementations. Another format needs a loader in `blender/`; another API needs a `Backend`. `core/` and `services/` stay put.
