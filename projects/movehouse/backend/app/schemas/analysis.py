from enum import Enum
from typing import Literal

from pydantic import Field, model_validator

from .case import SpatialInput
from .common import (
    CheckStatus,
    Coordinate,
    Degrees,
    Id,
    Point,
    Provenance,
    Revision,
    SchemaModel,
)
from .floorplan import Floorplan
from .layout import Layout


class Destination(SchemaModel):
    room_id: Id = Field(description="소속 또는 목적 방 ID")
    position: Point | None = Field(
        default=None, description="위치 좌표(cm); 미확인은 null"
    )


class AnalysisRequest(SpatialInput):
    """When `destinations` is empty, rooms matching `user_profile.required_rooms` are used."""

    entry_point_id: Id | None = Field(
        default=None, description="분석할 실내 시작점 ID; 생략하면 도면 시작점 사용"
    )
    destinations: list[Destination] = Field(
        default_factory=list,
        description="목적 방·지점 목록; 비어 있으면 개인 프로필 required_rooms 사용",
    )

    @model_validator(mode="after")
    def _references(self):
        entries = {entry.id for entry in self.floorplan.entry_points}
        if self.entry_point_id is not None and self.entry_point_id not in entries:
            raise ValueError(f"unknown entry point {self.entry_point_id}")
        rooms = {room.id for room in self.floorplan.rooms}
        for destination in self.destinations:
            if destination.room_id not in rooms:
                raise ValueError(
                    f"destination references unknown room {destination.room_id}"
                )
        return self


class CheckType(str, Enum):
    building_access = "building_access"
    door_clear_width = "door_clear_width"
    door_threshold = "door_threshold"
    passage_width = "passage_width"
    start_position = "start_position"
    turning_space = "turning_space"
    room_reachability = "room_reachability"
    fixture_access = "fixture_access"
    other = "other"


class Location(SchemaModel):
    kind: Literal["point", "polyline", "polygon"] = Field(
        description="객체 또는 도형의 종류"
    )
    points: list[Point] = Field(
        min_length=1, description="도형을 구성하는 순서 있는 점 좌표(cm)"
    )

    @model_validator(mode="after")
    def _point_count(self):
        minimum = {"point": 1, "polyline": 2, "polygon": 3}[self.kind]
        if len(self.points) < minimum:
            raise ValueError(f"{self.kind} location needs at least {minimum} points")
        return self


class Evidence(SchemaModel):
    """A value used in a judgement, e.g. required vs available width."""

    name: str = Field(min_length=1, description="표시 이름 또는 근거 항목 이름")
    value: float | str | bool | None = Field(
        description="판정에 사용한 원래 값; 미확인은 null"
    )
    unit: str | None = Field(default=None, description="값의 단위; 없으면 null")
    provenance: Provenance | None = Field(
        default=None,
        description="치수·위치별 실측·계산·추정·미확인·가상 출처. 미확인 수치는 null로 유지",
    )


class CheckResult(SchemaModel):
    id: Id = Field(description="객체 식별자")
    check_type: CheckType = Field(description="검사 항목 종류")
    status: CheckStatus = Field(
        description="검사 또는 탐색 결과 상태; 시간 초과를 불가능 판정으로 취급하지 않음"
    )
    target_ids: list[Id] = Field(
        default_factory=list, description="검사 대상 객체 ID 목록"
    )
    message: str = Field(min_length=1, description="검사 결과 또는 처리 안내")
    evidence: list[Evidence] = Field(
        default_factory=list, description="판정에 사용한 값·단위·출처 근거"
    )
    assumptions: list[str] = Field(
        default_factory=list, description="계산 시 사용한 가정과 검증 한계"
    )
    location: Location | None = Field(
        default=None, description="문제 또는 검사 위치; 없으면 null"
    )
    timed_out: bool = Field(
        default=False, description="검사 제한시간 초과 여부; true일 때 fail 판정 불가"
    )

    @model_validator(mode="after")
    def _timeout_is_not_failure(self):
        if self.timed_out and self.status == CheckStatus.failed:
            raise ValueError("a timed-out check cannot be reported as fail")
        return self


class Pose(SchemaModel):
    x: Coordinate = Field(description="좌상단 원점 기준 오른쪽 방향 좌표(cm)")
    y: Coordinate = Field(description="좌상단 원점 기준 아래쪽 방향 좌표(cm)")
    heading_deg: Degrees | None = Field(
        default=None,
        description="화면 기준 시계 방향 진행각(도); 0은 +x, 미확인은 null",
    )


class PathResult(SchemaModel):
    from_id: Id = Field(description="경로 시작점 ID")
    to_room_id: Id = Field(description="경로 목적 방 ID")
    status: CheckStatus = Field(
        description="검사 또는 탐색 결과 상태; 시간 초과를 불가능 판정으로 취급하지 않음"
    )
    poses: list[Pose] = Field(
        default_factory=list, description="경로를 따라 이동한 기기 위치·방향 목록"
    )


class VerificationItem(SchemaModel):
    """Information that must be measured or confirmed before the result can be final."""

    target_id: Id = Field(description="추가 확인이 필요한 객체 ID")
    field: str | None = Field(
        default=None, description="추가 확인할 필드 이름; 특정 필드가 아니면 null"
    )
    reason: str = Field(min_length=1, description="추가 확인 또는 판정 보류 사유")


def aggregate_status(statuses: list[CheckStatus]) -> CheckStatus:
    for status in (
        CheckStatus.failed,
        CheckStatus.needs_verification,
        CheckStatus.passed,
    ):
        if status in statuses:
            return status
    return CheckStatus.not_applicable


class AnalysisResult(SchemaModel):
    floorplan_id: Id = Field(description="참조한 고정 도면 ID")
    floorplan_revision: Revision = Field(
        description="분석에 사용한 고정 도면 수정 버전"
    )
    layout_id: Id = Field(description="분석에 사용한 가구 배치 ID")
    layout_revision: Revision = Field(description="분석에 사용한 가구 배치 수정 버전")
    input_hash: str | None = Field(
        default=None, description="입력 내용 해시; 제공되지 않으면 null"
    )
    ruleset_version: str | None = Field(
        default=None, description="실행한 검증 규칙 버전; 없으면 null"
    )
    is_mock: bool = Field(
        default=False, description="모의 결과 여부; 실제 계산은 false"
    )
    overall_status: CheckStatus = Field(
        description="해당 실내 검사들의 집계 상태; 외부 전체 동선 판정을 대신하지 않음"
    )
    checks: list[CheckResult] = Field(
        default_factory=list, description="항목별 검사 결과 목록"
    )
    paths: list[PathResult] = Field(
        default_factory=list, description="목적지별 실내 경로와 판정 목록"
    )
    verification_items: list[VerificationItem] = Field(
        default_factory=list, description="확정 전에 실측·확인이 필요한 항목 목록"
    )

    @model_validator(mode="after")
    def _overall_matches_checks(self):
        ids = [check.id for check in self.checks]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate check ids")
        expected = aggregate_status([check.status for check in self.checks])
        if self.overall_status != expected:
            raise ValueError(
                f"overall_status must be {expected.value} for the given checks"
            )
        return self

    def matches(self, floorplan: Floorplan, layout: Layout) -> bool:
        """False when the spatial data changed after this analysis, so the result must not be reused."""
        return (
            self.floorplan_id,
            self.floorplan_revision,
            self.layout_id,
            self.layout_revision,
        ) == (
            floorplan.id,
            floorplan.revision,
            layout.id,
            layout.revision,
        )
