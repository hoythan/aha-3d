"""Extrude a validated metric floor plan into vertical prisms, with Y up."""

from itertools import pairwise
from math import dist, fsum


_EPS = 1e-9  # Metres, for matching cut boundaries after floating-point sums.


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _side(a, b, p):
    cross = _cross(a, b, p)
    if abs(cross) <= _EPS * dist(a, b):
        return 0
    return 1 if cross > 0 else -1


def _intersect(a, b, c, d):
    for k in (0, 1):
        lo = max(min(a[k], b[k]), min(c[k], d[k]))
        hi = min(max(a[k], b[k]), max(c[k], d[k]))
        if lo > hi + _EPS:
            return False
    return _side(a, b, c) * _side(a, b, d) <= 0 and _side(c, d, a) * _side(c, d, b) <= 0


def _floor_outline(outline, path):
    pts = [list(p) for p in outline]
    if pts and pts[-1] == pts[0]:
        pts.pop()
    n = len(pts)
    if n < 3:
        raise ValueError(f"{path} needs at least three distinct vertices")
    for i, a in enumerate(pts):
        prev, b = pts[i - 1], pts[(i + 1) % n]
        if dist(a, b) <= _EPS:
            raise ValueError(f"{path} has a zero-length edge at vertex {i}")
        if _side(prev, a, b) == 0:
            # Adjacent edges may continue straight but cannot double back.
            if sum((prev[k] - a[k]) * (b[k] - a[k]) for k in (0, 1)) > 0:
                raise ValueError(f"{path} has overlapping edges at vertex {i}")
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _intersect(a, b, pts[j], pts[(j + 1) % n]):
                raise ValueError(f"{path} self-intersects at edges {i} and {j}")
    area2 = fsum(_cross(pts[0], pts[i], pts[i + 1]) for i in range(1, n - 1))
    if abs(area2) <= _EPS**2:
        raise ValueError(f"{path} has zero area")
    return pts if area2 > 0 else pts[::-1]


def _window(left, right, bottom, top, depth):
    """Fit the frame and glazing entirely inside the opening."""
    border = min(0.04, (right - left) / 6, (top - bottom) / 6)
    frame = min(0.075, depth)
    a, b = left + border, right - border
    low, high = bottom + border, top - border
    yield "sill", left, right, bottom, low, depth
    yield "frame", left, right, high, top, frame
    yield "frame", left, a, low, high, frame
    yield "frame", b, right, low, high, frame
    yield "glass", a, b, low, high, min(0.012, frame)


def _wall_sections(wall, length, height, path):
    """Split the wall in local distance-height coordinates, leaving doorways empty."""
    depth = wall["thickness"]
    openings = []
    cuts = {0.0, length}
    for i, op in enumerate(wall.get("openings", [])):
        where = f"{path}.openings[{i}]"
        left, bottom = op["offset"], op["sill"]
        right, top = left + op["width"], bottom + op["height"]
        if op["kind"] == "door" and bottom != 0:
            raise ValueError(f"{where}.sill must be zero for a door")
        if not (0 <= left < right <= length + _EPS and 0 <= bottom < top <= height + _EPS):
            raise ValueError(f"{where} must have positive dimensions and fit inside the wall")
        right, top = min(length, right), min(height, top)
        openings.append((left, right, bottom, top, op["kind"]))
        cuts.update((left, right))

    # Each vertical strip can contain several openings, e.g. a transom above a door.
    for x0, x1 in pairwise(sorted(cuts)):
        if x1 - x0 <= _EPS:
            continue
        gaps = sorted(
            (bottom, top, i)
            for i, (left, right, bottom, top, _) in enumerate(openings)
            if left < x1 and right > x0
        )
        y = 0.0
        previous = None
        for bottom, top, i in gaps:
            if bottom < y - _EPS:
                raise ValueError(f"{path}.openings[{i}] overlaps {path}.openings[{previous}]")
            if bottom > y + _EPS:
                yield "wall", x0, x1, y, bottom, depth
            y, previous = top, i
        if height > y + _EPS:
            yield "wall", x0, x1, y, height, depth

    for left, right, bottom, top, kind in openings:
        if kind == "window":
            yield from _window(left, right, bottom, top, depth)


def _wall_solids(wall, height, index):
    path = f"walls[{index}]"
    start, end = wall["start"], wall["end"]
    length = dist(start, end)
    if length <= _EPS:
        raise ValueError(f"{path} has a zero-length centerline")
    dx, dz = ((end[k] - start[k]) / length for k in (0, 1))

    def point(along, across):
        return [start[0] + along * dx - across * dz, start[1] + along * dz + across * dx]

    sections = _wall_sections(wall, length, height, path)
    for j, (kind, a, b, y0, y1, depth) in enumerate(sections):
        half = depth / 2
        label = "panel" if kind == "wall" else kind
        yield {
            "name": f"Wall {index + 1} {label} {j + 1}",
            "kind": kind,
            "pts": [point(a, -half), point(b, -half), point(b, half), point(a, half)],
            "y0": y0,
            "y1": y1,
        }


def build_solids(plan: dict) -> list[dict]:
    """Check plan geometry and return counterclockwise XZ footprints with Y extents."""
    solids = []
    for i, room in enumerate(plan["rooms"]):
        solids.append(
            {
                "name": room["name"],
                "kind": room["finish"],
                "pts": _floor_outline(room["outline"], f"rooms[{i}].outline"),
                "y0": -0.08,
                "y1": 0.0,
            }
        )
    for i, wall in enumerate(plan["walls"]):
        solids.extend(_wall_solids(wall, plan["height"], i))
    return solids
