"""Convert schema objects into Shapely geometry in centimeters.

Wall ends are treated by role instead of all being extended:
- door jamb end: flat, so the opening keeps its full width
- end touching another wall (L/T joint): extended by half the other wall's thickness to close the corner
- free end: flat
"""

import math
from dataclasses import dataclass, field

from shapely import LineString, Polygon
from shapely import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry

from app.schemas import Door, Floorplan, Location, Point, Room, Wall
from app.schemas.floorplan import Footprint

LENGTH_TOLERANCE_CM = 0.5
AREA_TOLERANCE_CM2 = 1.0


def to_point(point) -> ShapelyPoint:
    return ShapelyPoint(point.x, point.y)


def to_location(geometry: BaseGeometry) -> Location | None:
    """Schema location of a Shapely geometry; for multi-part geometry the largest part is used."""
    if geometry.is_empty:
        return None
    if hasattr(geometry, "geoms"):
        geometry = max(geometry.geoms, key=lambda g: (g.area, g.length))
    if isinstance(geometry, Polygon):
        coords = list(geometry.exterior.coords)[:-1]
        kind = "polygon"
    elif isinstance(geometry, LineString):
        coords = list(geometry.coords)
        kind = "polyline"
    else:
        coords = [(geometry.x, geometry.y)]
        kind = "point"
    return Location(
        kind=kind, points=[Point(x=round(x, 2), y=round(y, 2)) for x, y in coords]
    )


def centerline(item: Wall | Door) -> LineString:
    return LineString([(item.start.x, item.start.y), (item.end.x, item.end.y)])


def room_polygon(room: Room) -> Polygon:
    return Polygon([(p.x, p.y) for p in room.polygon])


def footprint_polygon(item: Footprint) -> Polygon:
    """Occupied area including rotation."""
    return Polygon([(p.x, p.y) for p in item.corners()])


def door_depth(door: Door, walls: dict[str, Wall]) -> float:
    return max(walls[wall_id].thickness_cm for wall_id in door.jamb_wall_ids)


def door_opening(door: Door, walls: dict[str, Wall]) -> Polygon:
    """Opening area: the door segment swept through the jamb wall thickness."""
    return centerline(door).buffer(door_depth(door, walls) / 2, cap_style="flat")


def door_normals(door: Door) -> tuple[tuple[float, float], tuple[float, float]]:
    dx, dy = door.end.x - door.start.x, door.end.y - door.start.y
    length = math.hypot(dx, dy)
    normal = (-dy / length, dx / length)
    return normal, (-normal[0], -normal[1])


@dataclass(frozen=True)
class WallJoint:
    point: tuple[float, float]
    wall_ids: tuple[str, ...]


@dataclass
class WallGeometry:
    polygons: dict[str, Polygon] = field(default_factory=dict)
    joints: list[WallJoint] = field(default_factory=list)
    free_ends: list[tuple[str, tuple[float, float]]] = field(default_factory=list)


def _jamb_ends(floorplan: Floorplan) -> set[tuple[str, int]]:
    walls = {wall.id: wall for wall in floorplan.walls}
    ends = set()
    for door in floorplan.doors:
        jambs = [to_point(door.start), to_point(door.end)]
        for wall_id in door.jamb_wall_ids:
            for index, end in enumerate((walls[wall_id].start, walls[wall_id].end)):
                if any(
                    to_point(end).distance(jamb) <= LENGTH_TOLERANCE_CM
                    for jamb in jambs
                ):
                    ends.add((wall_id, index))
    return ends


def build_walls(floorplan: Floorplan) -> WallGeometry:
    jamb_ends = _jamb_ends(floorplan)
    lines = {wall.id: centerline(wall) for wall in floorplan.walls}
    result = WallGeometry()
    seen_joints = set()

    for wall in floorplan.walls:
        extensions = []
        for index, end in enumerate((wall.start, wall.end)):
            if (wall.id, index) in jamb_ends:
                extensions.append(0.0)
                continue
            touching = [
                other
                for other in floorplan.walls
                if other.id != wall.id
                and lines[other.id].distance(to_point(end)) <= LENGTH_TOLERANCE_CM
            ]
            if not touching:
                extensions.append(0.0)
                result.free_ends.append((wall.id, (end.x, end.y)))
                continue
            extensions.append(max(other.thickness_cm for other in touching) / 2)
            key = (round(end.x, 1), round(end.y, 1))
            if key not in seen_joints:
                seen_joints.add(key)
                wall_ids = tuple(sorted(m.id for m in (wall, *touching)))
                result.joints.append(WallJoint(point=(end.x, end.y), wall_ids=wall_ids))

        length = lines[wall.id].length
        ux, uy = (
            (wall.end.x - wall.start.x) / length,
            (wall.end.y - wall.start.y) / length,
        )
        start = (wall.start.x - ux * extensions[0], wall.start.y - uy * extensions[0])
        end = (wall.end.x + ux * extensions[1], wall.end.y + uy * extensions[1])
        result.polygons[wall.id] = LineString([start, end]).buffer(
            wall.thickness_cm / 2, cap_style="flat"
        )
    return result
