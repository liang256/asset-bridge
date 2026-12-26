"""Writes the USD test assets. Plain Python, no dependencies:

    python3 test_assets/make_xmas_tree.py

asset_v0001.usda   cylinder trunk + plain cone
asset_v0002.usda   same two prims, but the cone has more vertices: tiers and branch tips
asset_v0003.usda   adds a new prim: the star
xmas_tree_spin/asset_v0001.usda   v3 spinning around Z

Every file has the same layout, so prim paths stay stable across versions and
between the model and its animation:

    /xmas_tree         Xform, kind = component, defaultPrim
      /geo             Scope
        /trunk /cone /star

The spin is baked into the points, not a transform, because Mesh Sequence Cache
modifiers read mesh data only.
"""

from math import cos, pi, sin
from pathlib import Path

HERE = Path(__file__).parent
FPS = 24
FRAMES_PER_TURN = 125  # two turns fill Blender's default frames 1-250 and loop cleanly
SAMPLE_STEP = 5  # USD interpolates in between

Point = tuple[float, float, float]
Mesh = tuple[list[Point], list[list[int]]]  # points, faces


def revolve(profile: list[tuple[float, float, float]], segments: int) -> Mesh:
    """Spin (radius, z, notch) rows, bottom to top, around Z.

    notch pulls every other point inwards by that fraction, for branch tips.
    """
    points: list[Point] = []
    rings: list[list[int]] = []
    for radius, z, notch in profile:
        count = segments if radius else 1
        rings.append(list(range(len(points), len(points) + count)))
        for i in range(count):
            r = radius * (1 - notch * (i % 2))
            a = 2 * pi * i / segments
            points.append((r * cos(a), r * sin(a), z))
    faces = [rings[0][::-1]]  # bottom cap
    for low, high in zip(rings, rings[1:]):
        for i in range(segments):
            j = (i + 1) % segments
            if len(high) == 1:
                faces.append([low[i], low[j], high[0]])
            else:
                faces.append([low[i], low[j], high[j], high[i]])
    if len(rings[-1]) > 1:
        faces.append(rings[-1])
    return points, faces


def star(center_z: float, outer: float, inner: float, depth: float) -> Mesh:
    """Five points, facing -Y and +Y, with a raised middle."""
    points: list[Point] = [(0, -depth, center_z), (0, depth, center_z)]
    for i in range(10):
        r = inner if i % 2 else outer
        a = pi / 2 + pi * i / 5
        points.append((r * cos(a), 0, center_z + r * sin(a)))
    faces = []
    for i in range(10):
        a, b = 2 + i, 2 + (i + 1) % 10
        faces += [[0, b, a], [1, a, b]]
    # seen from -Y, X points right and Z up, so counter-clockwise is a -> b
    return points, [f[::-1] for f in faces]


TRUNK = revolve([(0.15, 0.0, 0), (0.15, 0.5, 0)], 16)
PLAIN_CONE = revolve([(0.9, 0.4, 0), (0, 2.4, 0)], 16)
TIERED_CONE = revolve(
    [
        (0.90, 0.40, 0.25), (0.40, 1.05, 0),
        (0.70, 1.00, 0.25), (0.28, 1.65, 0),
        (0.50, 1.60, 0.25), (0, 2.40, 0),
    ],
    32,
)
STAR = star(center_z=2.47, outer=0.25, inner=0.1, depth=0.07)


def rotated(points: list[Point], angle: float) -> list[Point]:
    c, s = cos(angle), sin(angle)
    return [(c * x - s * y, s * x + c * y, z) for x, y, z in points]


def format_points(points: list[Point]) -> str:
    # + 0.0 turns -0.0 into 0.0
    return "[" + ", ".join(f"({', '.join(f'{round(v, 4) + 0.0:g}' for v in p)})" for p in points) + "]"


def mesh_usda(name: str, mesh: Mesh, frames: list[int]) -> str:
    points, faces = mesh
    if frames:
        samples = "".join(
            f"                {f}: {format_points(rotated(points, 2 * pi * (f - 1) / FRAMES_PER_TURN))},\n"
            for f in frames
        )
        points_usda = f"point3f[] points.timeSamples = {{\n{samples}            }}"
    else:
        points_usda = f"point3f[] points = {format_points(points)}"
    return f"""
        def Mesh "{name}"
        {{
            uniform token subdivisionScheme = "none"
            int[] faceVertexCounts = {[len(f) for f in faces]}
            int[] faceVertexIndices = {[i for f in faces for i in f]}
            {points_usda}
        }}
"""


def write(path: Path, meshes: dict[str, Mesh], frames: list[int] = []) -> None:
    timing = f"""    startTimeCode = {frames[0]}
    endTimeCode = {frames[-1]}
    timeCodesPerSecond = {FPS}
    framesPerSecond = {FPS}
""" if frames else ""
    body = "".join(mesh_usda(name, mesh, frames) for name, mesh in meshes.items())
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"""#usda 1.0
(
    defaultPrim = "xmas_tree"
    metersPerUnit = 1
    upAxis = "Z"
{timing})

def Xform "xmas_tree" (
    kind = "component"
)
{{
    def Scope "geo"
    {{{body}    }}
}}
""", encoding="utf-8", newline="\n")
    print(f"{path.relative_to(HERE)}: {path.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    v3 = {"trunk": TRUNK, "cone": TIERED_CONE, "star": STAR}
    write(HERE / "asset_v0001.usda", {"trunk": TRUNK, "cone": PLAIN_CONE})
    write(HERE / "asset_v0002.usda", {"trunk": TRUNK, "cone": TIERED_CONE})
    write(HERE / "asset_v0003.usda", v3)
    frames = list(range(1, 2 * FRAMES_PER_TURN + 2, SAMPLE_STEP))
    write(HERE / "xmas_tree_spin" / "asset_v0001.usda", v3, frames)
