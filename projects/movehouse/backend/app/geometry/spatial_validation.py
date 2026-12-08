"""Physical consistency of walls, doors, rooms, fixtures, furniture and entry points.

Runs after Pydantic validation and before accessibility analysis. It reports:
- spatial_error: the spatial data is physically impossible or contradictory; analysis must not run
- needs_verification: information is missing or only estimated; analysis must not pass it as confirmed

A valid but obstructive layout (e.g. a bed blocking a doorway) is not reported here;
that is a result of accessibility analysis.
"""

import math
from enum import Enum
from itertools import combinations

from pydantic import model_validator
from shapely import Polygon, is_valid_reason, unary_union

from app.schemas import EXTERIOR, Location, Point, Provenance, SpatialInput
from app.schemas.common import SchemaModel

from .shapes import (
    AREA_TOLERANCE_CM2,
    LENGTH_TOLERANCE_CM,
    build_walls,
    centerline,
    door_depth,
    door_normals,
    door_opening,
    footprint_polygon,
    room_polygon,
    to_location,
    to_point,
)

SIDE_PROBE_CM = 1.0


class IssueCategory(str, Enum):
    spatial_error = "spatial_error"
    needs_verification = "needs_verification"


class IssueCode(str, Enum):
    wall_end_not_joined = "wall_end_not_joined"
    room_invalid_polygon = "room_invalid_polygon"
    room_overlap = "room_overlap"
    room_wall_overlap = "room_wall_overlap"
    room_boundary_open = "room_boundary_open"
    door_opening_blocked = "door_opening_blocked"
    door_connection_mismatch = "door_connection_mismatch"
    fixture_wall_overlap = "fixture_wall_overlap"
    fixture_overlap = "fixture_overlap"
    fixture_room_mismatch = "fixture_room_mismatch"
    furniture_wall_overlap = "furniture_wall_overlap"
    furniture_fixture_overlap = "furniture_fixture_overlap"
    furniture_overlap = "furniture_overlap"
    furniture_outside_floor = "furniture_outside_floor"
    entry_point_outside_room = "entry_point_outside_room"
    entry_point_in_fixture = "entry_point_in_fixture"
    entry_point_heading_outward = "entry_point_heading_outward"
    door_clear_width_unverified = "door_clear_width_unverified"
    door_threshold_unverified = "door_threshold_unverified"
    door_operation_unknown = "door_operation_unknown"
    dimension_estimated = "dimension_estimated"
    geometry_unverified = "geometry_unverified"


class SpatialIssue(SchemaModel):
    code: IssueCode
    category: IssueCategory
    target_ids: list[str]
    message: str
    location: Location | None = None


class SpatialValidationReport(SchemaModel):
    floorplan_id: str
    floorplan_revision: int
    layout_id: str
    layout_revision: int
    is_valid: bool
    issues: list[SpatialIssue]

    @model_validator(mode="after")
    def _validity_matches_issues(self):
        if self.is_valid != (not self.errors):
            raise ValueError(
                "is_valid must be true exactly when there are no spatial errors"
            )
        return self

    @property
    def errors(self) -> list[SpatialIssue]:
        return [i for i in self.issues if i.category == IssueCategory.spatial_error]

    @property
    def verification_items(self) -> list[SpatialIssue]:
        return [
            i for i in self.issues if i.category == IssueCategory.needs_verification
        ]


class _Validator:
    def __init__(self, data: SpatialInput):
        self.data = data
        self.floorplan = data.floorplan
        self.issues: list[SpatialIssue] = []
        self.walls = {wall.id: wall for wall in self.floorplan.walls}
        self.wall_geometry = build_walls(self.floorplan)
        self.wall_polygons = self.wall_geometry.polygons
        self.wall_union = unary_union(list(self.wall_polygons.values()))
        self.openings = {
            door.id: door_opening(door, self.walls) for door in self.floorplan.doors
        }
        self.rooms: dict[str, Polygon] = {}
        self.fixtures = {f.id: footprint_polygon(f) for f in self.floorplan.fixtures}
        self.furniture = {f.id: footprint_polygon(f) for f in data.layout.furniture}

    def add(self, code, category, target_ids, message, geometry=None):
        location = to_location(geometry) if geometry is not None else None
        self.issues.append(
            SpatialIssue(
                code=code,
                category=category,
                target_ids=target_ids,
                message=message,
                location=location,
            )
        )

    def error(self, code, target_ids, message, geometry=None):
        self.add(code, IssueCategory.spatial_error, target_ids, message, geometry)

    def verify(self, code, target_ids, message, geometry=None):
        self.add(code, IssueCategory.needs_verification, target_ids, message, geometry)

    def overlaps(self, code, label, shapes_a, shapes_b):
        pairs = (
            combinations(shapes_a.items(), 2)
            if shapes_b is None
            else ((a, b) for a in shapes_a.items() for b in shapes_b.items())
        )
        for (id_a, a), (id_b, b) in pairs:
            overlap = a.intersection(b)
            if overlap.area > AREA_TOLERANCE_CM2:
                self.error(
                    code,
                    [id_a, id_b],
                    f"{label}: {id_a} and {id_b} overlap by {overlap.area:.1f} cm2",
                    overlap,
                )

    def run(self) -> list[SpatialIssue]:
        self.check_walls()
        self.check_rooms()
        self.check_doors()
        self.check_room_boundaries()
        self.check_fixtures()
        self.check_furniture()
        self.check_entry_points()
        self.check_provenance()
        return self.issues

    def check_walls(self):
        """Joined ends are closed by `build_walls`; an end that nearly meets a wall but is not joined leaves a slit."""
        for wall_id, end in self.wall_geometry.free_ends:
            wall = self.walls[wall_id]
            point = to_point(Point(x=end[0], y=end[1]))
            for other in self.floorplan.walls:
                if other.id == wall_id:
                    continue
                distance = centerline(other).distance(point)
                # Closer than one wall thickness yet not snapped: almost certainly a drawing error, not an opening.
                if (
                    LENGTH_TOLERANCE_CM
                    < distance
                    <= other.thickness_cm / 2 + wall.thickness_cm
                ):
                    self.error(
                        IssueCode.wall_end_not_joined,
                        [wall_id, other.id],
                        f"wall {wall_id} ends {distance:.1f} cm from wall {other.id} without joining it",
                        point,
                    )

    def check_rooms(self):
        for room in self.floorplan.rooms:
            polygon = room_polygon(room)
            if not polygon.is_valid:
                self.error(
                    IssueCode.room_invalid_polygon,
                    [room.id],
                    f"room {room.id}: {is_valid_reason(polygon)}",
                )
                continue
            self.rooms[room.id] = polygon
        self.overlaps(IssueCode.room_overlap, "rooms", self.rooms, None)
        self.overlaps(
            IssueCode.room_wall_overlap,
            "room inside wall",
            self.rooms,
            self.wall_polygons,
        )

    def door_sides(self, door) -> list[str | None]:
        """Space found just beyond each face of the opening: a room id, EXTERIOR, or None if ambiguous."""
        center = door.center
        offset = door_depth(door, self.walls) / 2 + SIDE_PROBE_CM
        sides = []
        for nx, ny in door_normals(door):
            probe = to_point(Point(x=center.x + nx * offset, y=center.y + ny * offset))
            found = [
                room_id
                for room_id, polygon in self.rooms.items()
                if polygon.covers(probe)
            ]
            sides.append(
                found[0] if len(found) == 1 else (EXTERIOR if not found else None)
            )
        return sides

    def check_doors(self):
        for door in self.floorplan.doors:
            opening = self.openings[door.id]
            for wall_id, polygon in self.wall_polygons.items():
                blocked = opening.intersection(polygon)
                if blocked.area > AREA_TOLERANCE_CM2:
                    self.error(
                        IssueCode.door_opening_blocked,
                        [door.id, wall_id],
                        f"wall {wall_id} blocks the opening of door {door.id}",
                        blocked,
                    )
            sides = self.door_sides(door)
            if None in sides or set(sides) != set(door.connects):
                self.error(
                    IssueCode.door_connection_mismatch,
                    [door.id],
                    f"door {door.id} connects {list(door.connects)} but its sides are {sides}",
                    opening,
                )

            if (
                door.clear_width_cm is None
                or door.provenance.get("clear_width_cm") == Provenance.estimated
            ):
                self.verify(
                    IssueCode.door_clear_width_unverified,
                    [door.id],
                    f"clear width of {door.id} is not confirmed",
                )
            if (
                door.threshold_height_cm is None
                or door.provenance.get("threshold_height_cm") == Provenance.estimated
            ):
                self.verify(
                    IssueCode.door_threshold_unverified,
                    [door.id],
                    f"threshold of {door.id} is not confirmed",
                )
            if door.operation is None:
                self.verify(
                    IssueCode.door_operation_unknown,
                    [door.id],
                    f"how {door.id} opens is unknown; its swing area cannot be checked",
                )

    def check_room_boundaries(self):
        """Every room edge must face a wall, a door opening or another room; anything else is a leak."""
        enclosure = [self.wall_union, *self.openings.values()]
        for room_id, polygon in self.rooms.items():
            neighbours = [
                p for other_id, p in self.rooms.items() if other_id != room_id
            ]
            cover = unary_union(enclosure + neighbours).buffer(LENGTH_TOLERANCE_CM)
            open_edge = polygon.exterior.difference(cover)
            if open_edge.length > LENGTH_TOLERANCE_CM:
                self.error(
                    IssueCode.room_boundary_open,
                    [room_id],
                    f"{open_edge.length:.1f} cm of room {room_id} boundary has no wall, door or adjacent room",
                    open_edge,
                )

    def check_fixtures(self):
        self.overlaps(
            IssueCode.fixture_wall_overlap,
            "fixture inside wall",
            self.fixtures,
            self.wall_polygons,
        )
        self.overlaps(IssueCode.fixture_overlap, "fixtures", self.fixtures, None)
        for fixture in self.floorplan.fixtures:
            room = self.rooms.get(fixture.room_id)
            polygon = self.fixtures[fixture.id]
            if room is not None and not room.buffer(LENGTH_TOLERANCE_CM).covers(
                polygon
            ):
                self.error(
                    IssueCode.fixture_room_mismatch,
                    [fixture.id, fixture.room_id],
                    f"fixture {fixture.id} is not inside its room {fixture.room_id}",
                    polygon.difference(room),
                )

    def check_furniture(self):
        self.overlaps(
            IssueCode.furniture_wall_overlap,
            "furniture inside wall",
            self.furniture,
            self.wall_polygons,
        )
        self.overlaps(
            IssueCode.furniture_fixture_overlap,
            "furniture and fixture",
            self.furniture,
            self.fixtures,
        )
        self.overlaps(IssueCode.furniture_overlap, "furniture", self.furniture, None)
        # Furniture standing in a door opening is allowed here; whether it blocks passage is an accessibility result.
        floor = unary_union(
            [*self.rooms.values(), *self.openings.values(), self.wall_union]
        ).buffer(LENGTH_TOLERANCE_CM)
        for furniture_id, polygon in self.furniture.items():
            outside = polygon.difference(floor)
            if outside.area > AREA_TOLERANCE_CM2:
                self.error(
                    IssueCode.furniture_outside_floor,
                    [furniture_id],
                    f"furniture {furniture_id} extends {outside.area:.1f} cm2 outside every room",
                    outside,
                )

    def check_entry_points(self):
        doors = {door.id: door for door in self.floorplan.doors}
        for entry in self.floorplan.entry_points:
            door = doors[entry.door_id]
            room_id = next(space for space in door.connects if space != EXTERIOR)
            room = self.rooms.get(room_id)
            if room is None:
                continue
            point = to_point(entry.position)
            if not room.buffer(LENGTH_TOLERANCE_CM).covers(point):
                self.error(
                    IssueCode.entry_point_outside_room,
                    [entry.id, room_id],
                    f"entry point {entry.id} must be inside {room_id}, just inside door {door.id}",
                    point,
                )
                continue
            for fixture_id, polygon in self.fixtures.items():
                if polygon.contains(point):
                    self.error(
                        IssueCode.entry_point_in_fixture,
                        [entry.id, fixture_id],
                        f"entry point {entry.id} lies inside fixture {fixture_id}",
                        point,
                    )
            sides = self.door_sides(door)
            if entry.heading_deg is not None and room_id in sides:
                inward = door_normals(door)[sides.index(room_id)]
                heading = (
                    math.cos(math.radians(entry.heading_deg)),
                    math.sin(math.radians(entry.heading_deg)),
                )
                if heading[0] * inward[0] + heading[1] * inward[1] <= 1e-9:
                    self.error(
                        IssueCode.entry_point_heading_outward,
                        [entry.id],
                        f"entry point {entry.id} heading {entry.heading_deg} does not point into {room_id}",
                        point,
                    )

    def check_provenance(self):
        groups = [
            self.floorplan.walls,
            self.floorplan.rooms,
            self.floorplan.doors,
            self.floorplan.fixtures,
            self.floorplan.entry_points,
            self.data.layout.furniture,
        ]
        door_fields = {"clear_width_cm", "threshold_height_cm"}
        for item in (item for group in groups for item in group):
            if item.provenance.get("geometry") in (
                None,
                Provenance.unknown,
                Provenance.estimated,
            ):
                self.verify(
                    IssueCode.geometry_unverified,
                    [item.id],
                    f"position of {item.id} is not confirmed",
                )
            for name in item.TRACKED_FIELDS:
                if name in door_fields:
                    continue
                if item.provenance.get(name) == Provenance.estimated:
                    self.verify(
                        IssueCode.dimension_estimated,
                        [item.id],
                        f"{name} of {item.id} is only estimated",
                    )
        for name in self.floorplan.TRACKED_FIELDS:
            if self.floorplan.provenance.get(name) == Provenance.estimated:
                self.verify(
                    IssueCode.dimension_estimated,
                    [self.floorplan.id],
                    f"floorplan {name} is only estimated",
                )


def validate_spatial(data: SpatialInput) -> SpatialValidationReport:
    issues = _Validator(data).run()
    return SpatialValidationReport(
        floorplan_id=data.floorplan.id,
        floorplan_revision=data.floorplan.revision,
        layout_id=data.layout.id,
        layout_revision=data.layout.revision,
        is_valid=not any(i.category == IssueCategory.spatial_error for i in issues),
        issues=issues,
    )
