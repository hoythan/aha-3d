"""Write a Y-up, metre-scale GLB from simple floor-plan extrusions."""

import json
import math
import struct
from collections.abc import Iterable
from itertools import groupby
from pathlib import Path


# Display colour (sRGB), roughness, metallic factor, opacity.
_PALETTE = {
    "stone": ("e5dbcb", 0.68, 0, 1),
    "wood": ("d6b185", 0.71, 0, 1),
    "tile": ("92aaab", 0.52, 0, 1),
    "outdoor": ("c6c8c5", 0.86, 0, 1),
    "wall": ("f5f1e9", 0.88, 0, 1),
    "frame": ("414b54", 0.42, 0.4, 1),
    "glass": ("70bfd2", 0.16, 0, 0.28),
    "sill": ("c3bbae", 0.63, 0, 1),
    "rail": ("65727a", 0.36, 0.64, 1),
    "slab": ("92877c", 0.90, 0, 1),
    "trim": ("dfbf95", 0.61, 0, 1),
}


def _material(kind):
    if kind not in _PALETTE:
        raise ValueError(f"Unknown material: {kind}")
    colour, roughness, metal, alpha = _PALETTE[kind]
    # glTF stores base colour factors in linear space.
    rgb = [v / 255 for v in bytes.fromhex(colour)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    return {
        "name": kind,
        "alphaMode": "BLEND" if alpha < 1 else "OPAQUE",
        "pbrMetallicRoughness": {
            "baseColorFactor": [*linear, alpha],
            "metallicFactor": metal,
            "roughnessFactor": roughness,
        },
    }


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _ring(points):
    """Drop redundant corners and normalize to positive winding in XZ."""
    ring = [p for p, _ in groupby(map(tuple, points))]
    if ring and ring[0] == ring[-1]:
        ring.pop()
    ring = [
        p for i, p in enumerate(ring)
        if abs(_cross(ring[i - 1], p, ring[(i + 1) % len(ring)])) > 1e-12
    ]
    area = math.fsum(_cross(ring[0], ring[i - 1], ring[i]) for i in range(2, len(ring)))
    if not area:
        raise ValueError("Empty floor-plan polygon")
    if area < 0:
        ring.reverse()
    return ring


def _triangles(ring):
    """Clip convex ears, keeping corners on a candidate diagonal in the polygon."""
    remaining = list(range(len(ring)))
    while len(remaining) >= 3:
        for i, b in enumerate(remaining):
            a, c = remaining[i - 1], remaining[(i + 1) % len(remaining)]
            u, v, w = ring[a], ring[b], ring[c]
            if _cross(u, v, w) <= 1e-12:
                continue
            if any(
                _cross(u, v, ring[j]) >= -1e-12
                and _cross(v, w, ring[j]) >= -1e-12
                and _cross(w, u, ring[j]) >= -1e-12
                for j in remaining if j not in (a, b, c)
            ):
                continue
            yield a, b, c
            remaining.pop(i)
            break
        else:
            raise ValueError("Could not triangulate floor-plan polygon")


def _extrude(points, y0, y1):
    ring = _ring(points)
    if y1 <= y0:
        raise ValueError("An extrusion needs positive height")
    # Keep each node's pivot in the middle of its own bounding box.
    cx, cz = ((min(axis) + max(axis)) / 2 for axis in zip(*ring))
    centre = [cx, (y0 + y1) / 2, cz]
    h = (y1 - y0) / 2
    n = len(ring)
    positions = [(x - cx, y, z - cz) for y in (-h, h) for x, z in ring]
    normals = [(0, -1, 0)] * n + [(0, 1, 0)] * n
    indices = []
    # Positive winding in XZ faces down, so reverse the top triangles.
    for a, b, c in _triangles(ring):
        indices.extend((a, b, c, n + a, n + c, n + b))

    # Separate side vertices preserve sharp corners and flat face normals.
    for i, (x, z) in enumerate(ring):
        j = (i + 1) % n
        dx, dz = ring[j][0] - x, ring[j][1] - z
        length = math.hypot(dx, dz)
        k = len(positions)
        positions.extend((positions[i], positions[i + n], positions[j + n], positions[j]))
        normals.extend([(dz / length, 0, -dx / length)] * 4)
        indices.extend((k, k + 1, k + 2, k, k + 2, k + 3))
    return centre, positions, normals, indices


def write_glb(path: str | Path, solids: Iterable[dict]) -> None:
    """Export one editable mesh per solid with name, kind, XZ pts, y0 and y1."""
    binary = bytearray()
    views, accessors, nodes, meshes, materials = [], [], [], [], []
    material_ids = {}

    def accessor(values, *, indices=False, bounds=False):
        if indices:
            code, component = ("H", 5123) if max(values) < 65535 else ("I", 5125)
            data = struct.pack(f"<{len(values)}{code}", *values)
        else:
            component = 5126
            data = b"".join(struct.pack("<3f", *v) for v in values)
        views.append({
            "buffer": 0, "byteOffset": len(binary), "byteLength": len(data),
            "target": 34963 if indices else 34962,
        })
        binary.extend(data)
        binary.extend(b"\0" * (-len(binary) % 4))
        item = {
            "bufferView": len(views) - 1, "componentType": component,
            "count": len(values), "type": "SCALAR" if indices else "VEC3",
        }
        if bounds:
            axes = list(zip(*struct.iter_unpack("<3f", data)))
            item.update(min=list(map(min, axes)), max=list(map(max, axes)))
        accessors.append(item)
        return len(accessors) - 1

    for solid in solids:
        name, kind = solid["name"], solid["kind"]
        if kind not in material_ids:
            material_ids[kind] = len(materials)
            materials.append(_material(kind))
        centre, positions, normals, faces = _extrude(solid["pts"], solid["y0"], solid["y1"])
        nodes.append({
            "name": name, "mesh": len(meshes), "translation": centre, "extras": {"kind": kind},
        })
        primitive = {
            "attributes": {"POSITION": accessor(positions, bounds=True), "NORMAL": accessor(normals)},
            "indices": accessor(faces, indices=True),
            "material": material_ids[kind],
        }
        meshes.append({"name": name, "primitives": [primitive]})
    if not nodes:
        raise ValueError("No solids to export")
    document = {
        "asset": {"version": "2.0", "generator": "AHA-3D floor plan"},
        "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes, "meshes": meshes, "materials": materials,
        "buffers": [{"byteLength": len(binary)}], "bufferViews": views, "accessors": accessors,
    }
    header = json.dumps(document, separators=(",", ":"), allow_nan=False).encode()
    header += b" " * (-len(header) % 4)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as stream:
        stream.write(struct.pack("<4sII", b"glTF", 2, 28 + len(header) + len(binary)))
        stream.write(struct.pack("<I4s", len(header), b"JSON"))
        stream.write(header)
        stream.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        stream.write(binary)
