"""Geometric clearance of a found path. Evidence only: no threshold is applied here.

- `path_side_clearance`: the largest side clearance per side (same meaning as
  `WheelchairSpec.side_clearance_cm`) with which the chair could follow the returned poses unchanged, i.e.
  the chair widened to width + 2 x s stays in free space. It describes that particular path; the search
  does not maximise clearance, so another path through the same layout may keep more.
- `passage_width`: diameter of the widest disk that can travel from the start to a place where it fits
  inside the destination. It does not depend on the path found and is an upper bound: no chair whose
  required width (body + 2 x side clearance) exceeds it can reach the destination on any path.
"""

import math

import numpy as np
import shapely
from shapely import Polygon
from shapely import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry

from app.schemas import Point

from .shapes import LENGTH_TOLERANCE_CM

TURN_SAMPLE_DEG = 1.0
UNIT_RECTANGLE = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1)], dtype=float)


def _rigid_steps(a: tuple, b: tuple) -> list[tuple]:
    """Poses of the rigid motion from a to b: a translation, or a rotation about one fixed point.

    Straight motions run along the heading, so their two end footprints cover everything in between.
    """
    (x0, y0, h0), (x1, y1, h1) = a, b
    turn = ((h1 - h0 + 180) % 360) - 180
    if abs(turn) < 1e-9:
        return [a, b]
    t = math.radians(turn)
    k = 1 / (2 * math.tan(t / 2))
    cx, cy = (x0 + x1) / 2 - k * (y1 - y0), (y0 + y1) / 2 + k * (x1 - x0)
    n = max(1, math.ceil(abs(turn) / TURN_SAMPLE_DEG))
    return [
        (
            cx + (x0 - cx) * math.cos(t * i / n) - (y0 - cy) * math.sin(t * i / n),
            cy + (x0 - cx) * math.sin(t * i / n) + (y0 - cy) * math.cos(t * i / n),
            h0 + turn * i / n,
        )
        for i in range(n + 1)
    ]


def _footprints(samples: np.ndarray, length_cm: float, width_cm: float) -> np.ndarray:
    """Chair rectangles (length along the heading) for an (n, 3) array of x, y, heading."""
    local = UNIT_RECTANGLE * (length_cm / 2, width_cm / 2)
    heading = np.radians(samples[:, 2])[:, None]
    cos, sin = np.cos(heading), np.sin(heading)
    x = samples[:, 0:1] + local[:, 0] * cos - local[:, 1] * sin
    y = samples[:, 1:2] + local[:, 0] * sin + local[:, 1] * cos
    return shapely.polygons(np.stack([x, y], axis=-1))


def path_side_clearance(
    free: BaseGeometry,
    length_cm: float,
    width_cm: float,
    poses: list[tuple],
    maximum_cm: float = 50.0,
    precision_cm: float = 0.5,
) -> tuple[float, bool]:
    """(clearance, capped): largest side clearance per side, rounded down to `precision_cm`, with which
    the same poses stay in free space (same 0.5 cm boundary tolerance as the search)."""
    samples = np.array(
        [s for a, b in zip(poses, poses[1:]) for s in _rigid_steps(a, b)] or poses,
        dtype=float,
    )
    area = free.buffer(LENGTH_TOLERANCE_CM)
    shapely.prepare(area)

    def fits(side: float) -> bool:
        return bool(
            np.all(
                shapely.covers(
                    area, _footprints(samples, length_cm, width_cm + 2 * side)
                )
            )
        )

    if not fits(0.0):
        return 0.0, False
    if fits(maximum_cm):
        return maximum_cm, True
    low, high = 0.0, maximum_cm
    while high - low > precision_cm / 2:
        middle = (low + high) / 2
        low, high = (middle, high) if fits(middle) else (low, middle)
    return math.floor(low / precision_cm) * precision_cm, False


def _disk_reaches(
    free: BaseGeometry, radius: float, start: Point, goal_area: Polygon
) -> bool:
    goal = goal_area.buffer(-radius)
    if goal.is_empty:
        return False
    core = free.buffer(-radius)
    center = ShapelyPoint(start.x, start.y)
    part = next((p for p in getattr(core, "geoms", [core]) if p.covers(center)), None)
    return part is not None and part.intersects(goal)


def passage_width(
    free: BaseGeometry,
    start: Point,
    goal_area: Polygon,
    maximum_cm: float = 200.0,
    precision_cm: float = 0.5,
) -> tuple[float, bool]:
    """(width, capped): widest disk diameter from the start into the destination, rounded down to
    `precision_cm`; `capped` when even `maximum_cm` passes."""
    if _disk_reaches(free, maximum_cm / 2, start, goal_area):
        return maximum_cm, True
    low, high = 0.0, maximum_cm / 2
    while high - low > precision_cm / 4:
        middle = (low + high) / 2
        low, high = (
            (middle, high)
            if _disk_reaches(free, middle, start, goal_area)
            else (low, middle)
        )
    return math.floor(2 * low / precision_cm) * precision_cm, False
