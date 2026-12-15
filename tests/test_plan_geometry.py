"""Geometric invariants of the floor-plan extrusion step."""

import unittest
from copy import deepcopy
from math import dist

from aha3d.plan_geometry import build_solids


def plan(*openings):
    room = {"name": "Hall", "outline": [[0, 0], [5, 0], [5, 4], [0, 4]], "finish": "wood"}
    wall = {"start": [0, 0], "end": [5, 0], "thickness": 0.14, "openings": list(openings)}
    return {"units": "m", "height": 2.8, "rooms": [room], "walls": [wall]}


def door(offset=0.2, width=0.9):
    return {"kind": "door", "offset": offset, "width": width, "sill": 0, "height": 2.1}


def window(offset=2.5, width=1.5, sill=0.9, height=1.2):
    return {"kind": "window", "offset": offset, "width": width, "sill": sill, "height": height}


def area(pts):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2


def wall_volume(solids):
    return sum(area(s["pts"]) * (s["y1"] - s["y0"]) for s in solids if s["kind"] == "wall")


class PlanGeometryTests(unittest.TestCase):
    def test_closed_concave_floor_preserves_shape_and_input(self):
        p = plan()
        p["rooms"][0]["outline"] = [[0, 0], [0, 3], [1, 3], [1, 1], [4, 1], [4, 0], [0, 0]]
        original = deepcopy(p)
        solids = build_solids(p)
        floor = solids[0]
        self.assertEqual(p, original)
        self.assertEqual((floor["name"], floor["kind"]), ("Hall", "wood"))
        self.assertEqual(len(floor["pts"]), 6)
        self.assertEqual(area(floor["pts"]), 6)
        self.assertEqual(floor["y1"], 0)
        self.assertLess(floor["y0"], 0)

    def test_invalid_rooms(self):
        for outline in (
            [[0, 0], [1, 0], [0, 0]],  # two vertices
            [[0, 0], [2, 0], [2, 0], [0, 1]],  # repeated vertex
            [[0, 0], [1, 0], [2, 0]],  # collinear
            [[0, 0], [2, 0], [1, 0], [1, 2], [0, 2]],  # backtracking
            [[0, 0], [2, 2], [3, 0], [0, 1]],  # crossing with nonzero signed area
            [[0, 0], [2, 0], [2, 2], [1, 0], [0, 2]],  # nonadjacent touch
        ):
            with self.subTest(outline=outline):
                p = plan()
                p["rooms"].append(dict(p["rooms"][0], outline=outline))
                with self.assertRaisesRegex(ValueError, r"rooms\[1\]\.outline"):
                    build_solids(p)

    def test_zero_length_wall(self):
        p = plan()
        p["walls"][0]["end"] = [0, 0]
        with self.assertRaisesRegex(ValueError, r"walls\[0\]"):
            build_solids(p)

    def test_door_and_window_remove_exact_wall_volume(self):
        solids = build_solids(plan(window(), door()))
        self.assertAlmostEqual(wall_volume(solids), 0.14 * (5 * 2.8 - 0.9 * 2.1 - 1.5 * 1.2))
        self.assertTrue({"glass", "sill", "frame"} <= {s["kind"] for s in solids})
        for s in solids:
            self.assertLess(s["y0"], s["y1"])
            self.assertGreater(area(s["pts"]), 0)
            if s["kind"] == "wood":
                continue
            xs = [x for x, _ in s["pts"]]
            if min(xs) < 1.1 and max(xs) > 0.2:
                self.assertGreaterEqual(s["y0"], 2.1)
            if s["kind"] != "wall":
                self.assertTrue(2.5 <= min(xs) < max(xs) <= 4.0)
                self.assertTrue(0.9 <= s["y0"] < s["y1"] <= 2.1)

    def test_diagonal_wall_offset_starts_at_centerline_origin(self):
        p = plan(door(1, 1))
        p["walls"][0].update(start=[3, 4], end=[0, 0])
        a, b, c, d = build_solids(p)[1]["pts"]
        self.assertAlmostEqual(dist(a, b), 1)
        self.assertAlmostEqual(dist(a, d), 0.14)
        self.assertAlmostEqual((b[0] + c[0]) / 2, 2.4)
        self.assertAlmostEqual((b[1] + c[1]) / 2, 3.2)
        self.assertAlmostEqual(wall_volume(build_solids(p)), 0.14 * (5 * 2.8 - 2.1))

    def test_abutting_and_stacked_openings(self):
        solids = build_solids(plan(door(0.1, 0.2), door(0.3, 1), window(0.3, 1, 2.1, 0.7)))
        self.assertAlmostEqual(wall_volume(solids), 0.14 * (5 * 2.8 - 1.2 * 2.1 - 0.7))
        for s in solids:
            self.assertGreater(area(s["pts"]), 0)
            self.assertLess(s["y0"], s["y1"])

    def test_opening_outside_wall_or_raised_door(self):
        invalid = [door(-0.2), door(4.5), window(sill=-0.1), window(sill=2), dict(door(), sill=0.1)]
        for op in invalid:
            with self.subTest(opening=op):
                with self.assertRaisesRegex(ValueError, r"walls\[0\]\.openings\[0\]"):
                    build_solids(plan(op))

    def test_overlapping_openings(self):
        for a, b in ((door(), window(1)), (window(), window(2.7, 0.5)), (door(), door())):
            with self.subTest(a=a, b=b):
                with self.assertRaisesRegex(ValueError, r"walls\[0\]\.openings\[\d\] overlaps"):
                    build_solids(plan(a, b))


if __name__ == "__main__":
    unittest.main()
