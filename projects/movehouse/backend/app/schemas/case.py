from pydantic import Field, model_validator

from . import _geometry as geo
from .common import EXTERIOR, DataKind, Id, Provenance, SchemaModel, iter_provenance
from .floorplan import Floorplan
from .layout import Layout
from .profile import UserProfile


class SpatialInput(SchemaModel):
    """Profile, fixed floorplan and movable layout shared by analysis and optimization."""

    data_kind: DataKind = Field(
        description="실제(real) 또는 가상(synthetic) 자료 구분; 출처 유형과 일관되어야 함"
    )
    user_profile: UserProfile = Field(
        description="분석에 사용하는 개인별 기존 이동 규격"
    )
    floorplan: Floorplan = Field(description="기존 cm 규격의 고정 도면")
    layout: Layout = Field(description="기존 cm 규격의 가구 배치")

    @model_validator(mode="after")
    def _consistent(self):
        if self.layout.floorplan_id != self.floorplan.id:
            raise ValueError(
                f"layout {self.layout.id} references floorplan {self.layout.floorplan_id}, not {self.floorplan.id}"
            )
        clashes = sorted(
            {f.id for f in self.layout.furniture}
            & (set(self.floorplan.object_ids()) | {EXTERIOR})
        )
        if clashes:
            raise ValueError(f"furniture ids collide with floorplan ids: {clashes}")
        for item in self.layout.furniture:
            for point in item.corners():
                if not geo.in_bounds(
                    point, self.floorplan.width_cm, self.floorplan.height_cm
                ):
                    raise ValueError(
                        f"furniture {item.id} extends outside the floorplan bounds"
                    )

        sources = set(iter_provenance(self))
        if self.data_kind == DataKind.synthetic and Provenance.measured in sources:
            raise ValueError("synthetic data cannot contain measured values")
        if self.data_kind == DataKind.real and Provenance.synthetic in sources:
            raise ValueError("real data cannot contain synthetic values")
        return self


class SpatialCase(SpatialInput):
    """Test/example case file such as data/examples/studio_01.json."""

    case_id: Id = Field(description="예제·테스트 사례 식별자")
