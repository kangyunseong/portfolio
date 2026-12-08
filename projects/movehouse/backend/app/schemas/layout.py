from enum import Enum

from pydantic import Field, model_validator

from .common import Id, Revision, SchemaModel
from .floorplan import Footprint


class FurnitureType(str, Enum):
    bed = "bed"
    desk = "desk"
    chair = "chair"
    table = "table"
    sofa = "sofa"
    wardrobe = "wardrobe"
    shelf = "shelf"
    other = "other"


class Furniture(Footprint):
    type: FurnitureType = Field(description="객체 유형")
    movable: bool = Field(
        default=True, description="가구 이동 가능 여부; false인 가구는 최적화 중 고정"
    )


class Layout(SchemaModel):
    id: Id = Field(description="객체 식별자")
    floorplan_id: Id = Field(description="참조한 고정 도면 ID")
    revision: Revision = Field(
        default=1, description="객체 수정 버전; 1부터 시작하며 해당 객체 변경 시 증가"
    )
    furniture: list[Furniture] = Field(
        default_factory=list, description="가구 배치 목록"
    )

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [item.id for item in self.furniture]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate furniture ids: {duplicates}")
        return self
