"""Check GLB structure and extrusion geometry without a rendering engine."""

import json
import math
from pathlib import Path
import struct
import tempfile
import unittest

from aha3d.plan_glb import write_glb


def _accessor(document, binary, index):
    item = document["accessors"][index]
    view = document["bufferViews"][item["bufferView"]]
    start = view["byteOffset"]
    data = binary[start:start + view["byteLength"]]
    fmt = {5126: "<3f", 5123: "<H", 5125: "<I"}[item["componentType"]]
    return list(struct.iter_unpack(fmt, data))


class PlanGlbTests(unittest.TestCase):
    def export(self, solids):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "room.glb"
            write_glb(path, solids)
            raw = path.read_bytes()
        self.assertEqual(struct.unpack_from("<4sII", raw), (b"glTF", 2, len(raw)))
        size, kind = struct.unpack_from("<I4s", raw, 12)
        self.assertEqual((size % 4, kind), (0, b"JSON"))
        doc = json.loads(raw[20:20 + size])
        binary = raw[28 + size:]
        self.assertEqual(struct.unpack_from("<I4s", raw, 20 + size), (len(binary), b"BIN\0"))
        self.assertEqual(doc["buffers"], [{"byteLength": len(binary)}])
        return doc, binary

    def test_concave_caps_and_outward_normals_in_either_winding(self):
        # A 4 x 3 floor with a 3 x 2 corner removed and a redundant edge point.
        ring = [(0, 0), (2, 0), (4, 0), (4, 1), (1, 1), (1, 3), (0, 3), (0, 0)]
        for points in (ring, ring[::-1]):
            with self.subTest(points=points):
                doc, binary = self.export([
                    dict(name="Floor", kind="wood", pts=points, y0=-0.2, y1=0),
                ])
                self.assertEqual(doc["nodes"][0]["translation"], [2, -0.1, 1.5])
                prim = doc["meshes"][0]["primitives"][0]
                pos = _accessor(doc, binary, prim["attributes"]["POSITION"])
                normals = _accessor(doc, binary, prim["attributes"]["NORMAL"])
                ids = [i for i, in _accessor(doc, binary, prim["indices"])]
                area = {-1: 0, 0: 0, 1: 0}
                for i in range(0, len(ids), 3):
                    a, b, c = ids[i:i + 3]
                    u = [x - y for x, y in zip(pos[b], pos[a])]
                    v = [x - y for x, y in zip(pos[c], pos[a])]
                    cross = [u[k - 2] * v[k - 1] - v[k - 2] * u[k - 1] for k in range(3)]
                    length = math.hypot(*cross)
                    self.assertGreater(length, 0)
                    for j in (a, b, c):
                        self.assertEqual(normals[j], tuple(x / length for x in cross))
                    area[normals[a][1]] += length / 2
                self.assertAlmostEqual(area[1], 6)
                self.assertAlmostEqual(area[-1], 6)
                self.assertAlmostEqual(area[0], 14 * 0.2, places=6)

    def test_independent_nodes_and_shared_materials(self):
        solids = [
            dict(name=f"Panel {i}", kind=kind, pts=[[0, 0], [2, 1], [0, 2]], y0=i, y1=i + 1)
            for i, kind in enumerate(("frame", "glass", "frame"))
        ]
        doc, _ = self.export(solids)
        self.assertEqual([n["name"] for n in doc["nodes"]], [s["name"] for s in solids])
        self.assertEqual([n["mesh"] for n in doc["nodes"]], [0, 1, 2])
        self.assertEqual([m["primitives"][0]["material"] for m in doc["meshes"]], [0, 1, 0])
        frame, glass = doc["materials"]
        self.assertEqual(frame["alphaMode"], "OPAQUE")
        self.assertEqual(glass["alphaMode"], "BLEND")
        self.assertTrue(0 < glass["pbrMetallicRoughness"]["baseColorFactor"][3] < 1)
