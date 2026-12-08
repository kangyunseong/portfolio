"""Shared types. Units are centimeters; origin top-left, x right, y down.

Angles (`rotation_deg`, `heading_deg`) are degrees in [0, 360), clockwise on screen,
0 pointing to +x.
"""

from enum import Enum
from typing import Annotated, Any, ClassVar, Iterator

from pydantic import BaseModel, ConfigDict, Field, model_validator

Id = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")]
Coordinate = Annotated[float, Field(allow_inf_nan=False)]
PositiveCm = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonNegativeCm = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Degrees = Annotated[float, Field(ge=0, lt=360, allow_inf_nan=False)]
Revision = Annotated[int, Field(ge=1)]

EXTERIOR = "exterior"


class SchemaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Point(SchemaModel):
    x: Coordinate = Field(description="좌상단 원점 기준 오른쪽 방향 좌표(cm)")
    y: Coordinate = Field(description="좌상단 원점 기준 아래쪽 방향 좌표(cm)")


class DataKind(str, Enum):
    synthetic = "synthetic"
    real = "real"


class Provenance(str, Enum):
    measured = "measured"  # confirmed by on-site measurement
    derived = "derived"  # computed from other recorded values
    estimated = "estimated"  # AI/visual estimate, not confirmed
    unknown = "unknown"  # value not available; the field must be null
    synthetic = "synthetic"  # invented for synthetic test data only


class CheckStatus(str, Enum):
    passed = "pass"
    failed = "fail"
    needs_verification = "needs_verification"
    not_applicable = "not_applicable"


class ProvenanceTracked(SchemaModel):
    """Records the source of each dimension listed in `TRACKED_FIELDS`.

    A non-null tracked value needs a provenance entry other than `unknown`;
    a null value may only be `unknown` or absent. `geometry` describes positions.
    """

    TRACKED_FIELDS: ClassVar[tuple[str, ...]] = ()

    provenance: dict[str, Provenance] = Field(
        default_factory=dict,
        description="치수·위치별 실측·계산·추정·미확인·가상 출처. 미확인 수치는 null로 유지",
    )

    @model_validator(mode="after")
    def _check_provenance(self):
        allowed = set(self.TRACKED_FIELDS) | {"geometry"}
        unexpected = sorted(set(self.provenance) - allowed)
        if unexpected:
            raise ValueError(f"provenance keys not allowed: {unexpected}")
        for name in self.TRACKED_FIELDS:
            source = self.provenance.get(name)
            if getattr(self, name) is None:
                if source not in (None, Provenance.unknown):
                    raise ValueError(f"{name} is null but provenance is {source.value}")
            elif source in (None, Provenance.unknown):
                raise ValueError(f"{name} has a value but no known provenance")
        return self


def iter_provenance(value: Any) -> Iterator[Provenance]:
    if isinstance(value, ProvenanceTracked):
        yield from value.provenance.values()
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from iter_provenance(getattr(value, name))
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from iter_provenance(item)
