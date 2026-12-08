"""Wheelchair footprint and collision checks against fixed and movable obstacles.

The footprint is the physical chair outline: `length_cm` along the heading, `width_cm` across it.
Side clearance is a requirement on passages, not part of the outline.
"""

from dataclasses import dataclass

from shapely import Polygon, unary_union

from app.schemas import Point, SpatialInput, WheelchairSpec
from app.schemas._geometry import rectangle_corners

from .shapes import (
    AREA_TOLERANCE_CM2,
    build_walls,
    door_opening,
    footprint_polygon,
    room_polygon,
)

OUTSIDE_FLOOR = "outside_floor"


def wheelchair_footprint(
    spec: WheelchairSpec, center: Point, heading_deg: float
) -> Polygon:
    corners = rectangle_corners(center, spec.length_cm, spec.width_cm, heading_deg)
    return Polygon([(p.x, p.y) for p in corners])


@dataclass(frozen=True)
class Collision:
    obstacle_id: str  # wall, fixture or furniture id, or OUTSIDE_FLOOR
    kind: str  # "wall", "fixture", "furniture" or "outside_floor"
    area_cm2: float
    geometry: Polygon
    movable: bool = False


class Obstacles:
    """Shapely obstacles of one spatial input, built once and queried per pose."""

    def __init__(self, data: SpatialInput):
        floorplan = data.floorplan
        walls = {wall.id: wall for wall in floorplan.walls}
        self.items: list[tuple[str, str, Polygon, bool]] = [
            (wall_id, "wall", polygon, False)
            for wall_id, polygon in build_walls(floorplan).polygons.items()
        ]
        self.items += [
            (f.id, "fixture", footprint_polygon(f), False) for f in floorplan.fixtures
        ]
        self.items += [
            (f.id, "furniture", footprint_polygon(f), f.movable)
            for f in data.layout.furniture
        ]
        self.floor = unary_union(
            [room_polygon(room) for room in floorplan.rooms]
            + [door_opening(door, walls) for door in floorplan.doors]
        )

    def free_space(self):
        """Floor (rooms and door openings) minus walls, fixtures and the current furniture."""
        return self.floor.difference(
            unary_union([polygon for _, _, polygon, _ in self.items])
        )

    def collisions(self, footprint: Polygon) -> list[Collision]:
        found = []
        for obstacle_id, kind, polygon, movable in self.items:
            overlap = footprint.intersection(polygon)
            if overlap.area > AREA_TOLERANCE_CM2:
                found.append(
                    Collision(obstacle_id, kind, overlap.area, overlap, movable)
                )
        outside = footprint.difference(self.floor)
        walls_and_fixtures = unary_union(
            [p for _, kind, p, _ in self.items if kind != "furniture"]
        )
        outside = outside.difference(walls_and_fixtures)
        if outside.area > AREA_TOLERANCE_CM2:
            found.append(Collision(OUTSIDE_FLOOR, OUTSIDE_FLOOR, outside.area, outside))
        return found
