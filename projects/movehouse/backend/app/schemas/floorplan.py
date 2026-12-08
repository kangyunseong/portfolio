from enum import Enum
from typing import Literal

from pydantic import Field, model_validator

from . import _geometry as geo
from .common import (
    EXTERIOR,
    Degrees,
    Id,
    NonNegativeCm,
    Point,
    PositiveCm,
    ProvenanceTracked,
    Revision,
    SchemaModel,
)


class RoomType(str, Enum):
    living = "living"
    bedroom = "bedroom"
    bathroom = "bathroom"
    kitchen = "kitchen"
    entrance = "entrance"
    hallway = "hallway"
    utility = "utility"
    balcony = "balcony"
    other = "other"


class DoorKind(str, Enum):
    entrance = "entrance"
    interior = "interior"


class DoorOperation(str, Enum):
    hinged = "hinged"
    sliding = "sliding"
    folding = "folding"
    none = "none"


class FixtureType(str, Enum):
    toilet = "toilet"
    sink = "sink"
    shower = "shower"
    bathtub = "bathtub"
    kitchen_counter = "kitchen_counter"
    other = "other"


class Wall(ProvenanceTracked):
    """Centerline segment. Ends are flat (no extension), so a gap between ends is a full opening."""

    TRACKED_FIELDS = ("thickness_cm",)

    id: Id = Field(description="객체 식별자")
    start: Point = Field(description="선분의 시작점(cm)")
    end: Point = Field(description="선분의 끝점(cm)")
    thickness_cm: PositiveCm = Field(description="벽 두께(cm)")

    @model_validator(mode="after")
    def _non_zero_length(self):
        if geo.distance(self.start, self.end) <= geo.TOLERANCE_CM:
            raise ValueError(f"wall {self.id} has zero length")
        return self


class Door(ProvenanceTracked):
    """Opening between `start` and `end` on the wall centerline, bounded by `jamb_wall_ids`.

    `opening_width_cm` is the jamb-to-jamb gap; `clear_width_cm` is the usable width
    after frame and leaf, and is null until confirmed.
    """

    TRACKED_FIELDS = ("clear_width_cm", "threshold_height_cm", "leaf_width_cm")

    id: Id = Field(description="객체 식별자")
    kind: DoorKind = Field(description="문 종류: entrance=현관문, interior=실내문")
    start: Point = Field(description="선분의 시작점(cm)")
    end: Point = Field(description="선분의 끝점(cm)")
    jamb_wall_ids: list[Id] = Field(
        min_length=1, max_length=2, description="문 개구부를 경계 짓는 문틀 벽 ID 1~2개"
    )
    connects: tuple[Id, Id] = Field(
        description="문이 연결하는 두 공간 ID; 현관문만 exterior 포함"
    )
    clear_width_cm: PositiveCm | None = Field(
        default=None,
        description="문틀·문짝을 제외한 실제 유효 통과 폭(cm); 미확인은 null",
    )
    threshold_height_cm: NonNegativeCm | None = Field(
        default=None, description="문턱 높이(cm); 미확인은 null"
    )
    operation: DoorOperation | None = Field(
        default=None, description="문 개폐 방식; 미확인은 null"
    )
    hinge_side: Literal["start", "end"] | None = Field(
        default=None, description="여닫이문의 경첩 쪽 선분 끝; 미확인은 null"
    )
    opens_into: Id | None = Field(
        default=None, description="문이 열리는 공간 ID; 미확인은 null"
    )
    leaf_width_cm: PositiveCm | None = Field(
        default=None, description="문짝 폭(cm); 미확인은 null"
    )

    @property
    def opening_width_cm(self) -> float:
        return geo.distance(self.start, self.end)

    @property
    def center(self) -> Point:
        return Point(
            x=(self.start.x + self.end.x) / 2, y=(self.start.y + self.end.y) / 2
        )

    @model_validator(mode="after")
    def _consistent(self):
        if self.opening_width_cm <= geo.TOLERANCE_CM:
            raise ValueError(f"door {self.id} has zero opening width")
        if (
            self.clear_width_cm is not None
            and self.clear_width_cm > self.opening_width_cm + geo.TOLERANCE_CM
        ):
            raise ValueError(f"door {self.id} clear_width_cm exceeds its opening width")
        if self.connects[0] == self.connects[1]:
            raise ValueError(f"door {self.id} must connect two different spaces")
        if (self.kind == DoorKind.entrance) != (EXTERIOR in self.connects):
            raise ValueError(
                f"door {self.id}: only an entrance door connects '{EXTERIOR}', and it must"
            )
        if self.opens_into is not None and self.opens_into not in self.connects:
            raise ValueError(f"door {self.id} opens_into must be one of connects")
        if self.operation != DoorOperation.hinged and (
            self.hinge_side or self.opens_into
        ):
            raise ValueError(
                f"door {self.id} hinge_side/opens_into require operation 'hinged'"
            )
        return self


class Room(ProvenanceTracked):
    """Floor area polygon inside wall faces; openings lie between rooms."""

    id: Id = Field(description="객체 식별자")
    type: RoomType = Field(description="객체 유형")
    name: str | None = Field(default=None, description="표시 이름 또는 근거 항목 이름")
    polygon: list[Point] = Field(
        min_length=3, description="벽 안쪽 바닥 영역의 단순 다각형 꼭짓점(cm)"
    )

    @model_validator(mode="after")
    def _valid_polygon(self):
        if not geo.is_simple_polygon(self.polygon):
            raise ValueError(f"room {self.id} polygon intersects itself")
        if geo.polygon_area(self.polygon) <= 0:
            raise ValueError(f"room {self.id} polygon has zero area")
        return self


class Footprint(ProvenanceTracked):
    """Rectangle centered on `center`; width runs along local x, depth along local y.

    At rotation 0 the front faces +y (down on screen).
    """

    TRACKED_FIELDS = ("width_cm", "depth_cm", "height_cm")

    id: Id = Field(description="객체 식별자")
    center: Point = Field(description="객체 중심점(cm)")
    width_cm: PositiveCm = Field(description="로컬 x축 방향 전체 폭(cm)")
    depth_cm: PositiveCm = Field(description="로컬 y축 방향 전체 깊이(cm)")
    rotation_deg: Degrees = Field(
        default=0, description="화면 기준 시계 방향 회전각(도); 0은 +x, 가구 앞면은 +y"
    )
    height_cm: PositiveCm | None = Field(
        default=None, description="객체 높이(cm); 미확인은 null"
    )

    def corners(self) -> list[Point]:
        return geo.rectangle_corners(
            self.center, self.width_cm, self.depth_cm, self.rotation_deg
        )


class Fixture(Footprint):
    type: FixtureType = Field(description="객체 유형")
    room_id: Id = Field(description="소속 또는 목적 방 ID")


class EntryPoint(ProvenanceTracked):
    """Start of the indoor path: a point just inside the entrance door, heading into the room.

    The entrance door itself (width, threshold, outside approach) is checked separately.
    """

    id: Id = Field(description="객체 식별자")
    door_id: Id = Field(description="연결된 현관문 ID")
    position: Point = Field(description="현관 안쪽 방 내부의 실내 출발 좌표(cm)")
    heading_deg: Degrees | None = Field(
        default=None,
        description="화면 기준 시계 방향 진행각(도); 0은 +x, 미확인은 null",
    )


class Floorplan(ProvenanceTracked):
    TRACKED_FIELDS = ("width_cm", "height_cm")

    id: Id = Field(description="객체 식별자")
    revision: Revision = Field(
        default=1, description="객체 수정 버전; 1부터 시작하며 해당 객체 변경 시 증가"
    )
    width_cm: PositiveCm = Field(description="도면 가로 길이(cm); 오른쪽이 +x")
    height_cm: PositiveCm = Field(description="도면 세로 길이(cm); 아래쪽이 +y")
    rooms: list[Room] = Field(default_factory=list, description="방 영역 목록")
    walls: list[Wall] = Field(default_factory=list, description="벽 목록")
    doors: list[Door] = Field(default_factory=list, description="문 개구부 목록")
    fixtures: list[Fixture] = Field(default_factory=list, description="고정시설 목록")
    entry_points: list[EntryPoint] = Field(
        default_factory=list, description="실내 경로 시작점 목록; 현관 안쪽 방 내부"
    )

    def object_ids(self) -> list[str]:
        groups = (self.rooms, self.walls, self.doors, self.fixtures, self.entry_points)
        return [item.id for group in groups for item in group]

    @model_validator(mode="after")
    def _references_and_bounds(self):
        ids = self.object_ids()
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate ids in floorplan: {duplicates}")
        if EXTERIOR in ids:
            raise ValueError(f"'{EXTERIOR}' is reserved and cannot be used as an id")

        rooms = {room.id for room in self.rooms}
        walls = {wall.id: wall for wall in self.walls}
        doors = {door.id: door for door in self.doors}

        for door in self.doors:
            for space in door.connects:
                if space != EXTERIOR and space not in rooms:
                    raise ValueError(f"door {door.id} connects unknown room {space}")
            for wall_id in door.jamb_wall_ids:
                if wall_id not in walls:
                    raise ValueError(
                        f"door {door.id} references unknown wall {wall_id}"
                    )
                _check_jamb(door, walls[wall_id])
        for fixture in self.fixtures:
            if fixture.room_id not in rooms:
                raise ValueError(
                    f"fixture {fixture.id} references unknown room {fixture.room_id}"
                )
        for entry in self.entry_points:
            if entry.door_id not in doors:
                raise ValueError(
                    f"entry point {entry.id} references unknown door {entry.door_id}"
                )
            if doors[entry.door_id].kind != DoorKind.entrance:
                raise ValueError(
                    f"entry point {entry.id} must reference an entrance door"
                )

        bounded = [(f"room {r.id}", p) for r in self.rooms for p in r.polygon]
        bounded += [(f"wall {w.id}", p) for w in self.walls for p in (w.start, w.end)]
        bounded += [(f"door {d.id}", p) for d in self.doors for p in (d.start, d.end)]
        bounded += [(f"fixture {f.id}", p) for f in self.fixtures for p in f.corners()]
        for label, point in bounded:
            if not geo.in_bounds(point, self.width_cm, self.height_cm):
                raise ValueError(
                    f"{label} has point ({point.x}, {point.y}) outside the floorplan bounds"
                )
        return self


def _check_jamb(door: Door, wall: Wall) -> None:
    """A jamb wall must lie on the door line, end at one side of the opening and extend away from it."""
    for near, far in ((wall.start, wall.end), (wall.end, wall.start)):
        for jamb, away_from_opening in (
            (door.start, lambda r: r <= 0),
            (door.end, lambda r: r >= 1),
        ):
            if geo.distance(near, jamb) <= geo.TOLERANCE_CM:
                if not geo.is_collinear(door.start, door.end, far):
                    raise ValueError(
                        f"door {door.id} is not aligned with jamb wall {wall.id}"
                    )
                if not away_from_opening(
                    geo.projection_ratio(door.start, door.end, far)
                ):
                    raise ValueError(
                        f"jamb wall {wall.id} overlaps the opening of door {door.id}"
                    )
                return
    raise ValueError(
        f"door {door.id} opening does not touch an end of jamb wall {wall.id}"
    )
