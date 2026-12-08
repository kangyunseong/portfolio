"""Minimal pure-Python geometry used only for schema validation."""

import math

from .common import Point

TOLERANCE_CM = 0.5


def distance(a: Point, b: Point) -> float:
    return math.hypot(b.x - a.x, b.y - a.y)


def polygon_area(points: list[Point]) -> float:
    total = 0.0
    for a, b in zip(points, points[1:] + points[:1]):
        total += a.x * b.y - b.x * a.y
    return abs(total) / 2


def _orientation(a: Point, b: Point, c: Point) -> float:
    return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)


def _segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    d1, d2 = _orientation(c, d, a), _orientation(c, d, b)
    d3, d4 = _orientation(a, b, c), _orientation(a, b, d)
    return d1 * d2 < 0 and d3 * d4 < 0


def is_simple_polygon(points: list[Point]) -> bool:
    edges = list(zip(points, points[1:] + points[:1]))
    for i, (a, b) in enumerate(edges):
        for j in range(i + 2, len(edges)):
            if i == 0 and j == len(edges) - 1:
                continue
            c, d = edges[j]
            if _segments_cross(a, b, c, d):
                return False
    return True


def rectangle_corners(
    center: Point, width: float, depth: float, rotation_deg: float
) -> list[Point]:
    """Corners of a width (local x) by depth (local y) rectangle rotated clockwise on screen."""
    angle = math.radians(rotation_deg)
    cos, sin = math.cos(angle), math.sin(angle)
    corners = []
    for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        lx, ly = dx * width / 2, dy * depth / 2
        corners.append(
            Point(x=center.x + lx * cos - ly * sin, y=center.y + lx * sin + ly * cos)
        )
    return corners


def is_collinear(a: Point, b: Point, c: Point) -> bool:
    length = distance(a, b)
    return length > 0 and abs(_orientation(a, b, c)) / length <= TOLERANCE_CM


def projection_ratio(a: Point, b: Point, p: Point) -> float:
    """Position of p projected onto segment a->b, where 0 is a and 1 is b."""
    dx, dy = b.x - a.x, b.y - a.y
    return ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy)


def in_bounds(point: Point, width: float, height: float) -> bool:
    return (
        -TOLERANCE_CM <= point.x <= width + TOLERANCE_CM
        and -TOLERANCE_CM <= point.y <= height + TOLERANCE_CM
    )
