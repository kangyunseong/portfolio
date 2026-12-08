from enum import Enum

from pydantic import Field, field_validator

from .common import Id, NonNegativeCm, PositiveCm, ProvenanceTracked, SchemaModel
from .floorplan import RoomType


class WheelchairType(str, Enum):
    manual = "manual"
    power = "power"


class WheelchairSpec(ProvenanceTracked):
    """Overall wheelchair footprint including footrests; null means not yet confirmed."""

    TRACKED_FIELDS = (
        "width_cm",
        "length_cm",
        "turning_diameter_cm",
        "side_clearance_cm",
        "max_threshold_height_cm",
    )

    type: WheelchairType = Field(description="휠체어 종류: manual=수동, power=전동")
    width_cm: PositiveCm = Field(description="휠체어 전체 너비(cm)")
    length_cm: PositiveCm = Field(description="발판 포함 휠체어 전체 길이(cm)")
    turning_diameter_cm: PositiveCm | None = Field(
        default=None, description="필요 회전 지름(cm); 반경과 구분, 미확인은 null"
    )
    side_clearance_cm: NonNegativeCm | None = Field(
        default=None,
        description="이동 중 필요한 한쪽 여유 폭(cm); 전체 통과 폭은 기기 폭+2배 여유, 미확인은 null",
    )
    max_threshold_height_cm: NonNegativeCm | None = Field(
        default=None, description="사용자가 허용하는 최대 문턱 높이(cm); 미확인은 null"
    )


class UserProfile(SchemaModel):
    id: Id | None = Field(default=None, description="객체 식별자")
    wheelchair: WheelchairSpec = Field(
        description="기존 규격의 휠체어 전체 외형·출처·이용 조건"
    )
    required_rooms: list[RoomType] = Field(
        default_factory=list, description="이동이 필요한 방 유형 목록; 중복 불가"
    )

    @field_validator("required_rooms")
    @classmethod
    def _unique_rooms(cls, rooms: list[RoomType]) -> list[RoomType]:
        if len(set(rooms)) != len(rooms):
            raise ValueError("required_rooms contains duplicates")
        return rooms
