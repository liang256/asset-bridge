from usd_chunks.frontends.blender import nodegraph as bg
from usd_chunks import chunk_naming

stage = bg.active_view().stage
out_path = "/Users/lane/projects/asset-bridge/test_assets/asset_v0002.usda"

flat = stage.Flatten()

chunks_spec = flat.GetPrimAtPath(chunk_naming.CHUNKS_ROOT)
if chunks_spec:
    del flat.rootPrims[chunks_spec.name]

flat.Export(out_path)
print("Exported:", out_path)