from enum import Enum

from pydantic import Field, model_validator

from .analysis import AnalysisResult
from .case import SpatialInput
from .common import Degrees, Id, Point, Revision, SchemaModel
from .layout import Layout


class OptimizationRequest(SpatialInput):
    """Only furniture with `movable: true` may move; walls and fixtures stay fixed."""

    time_limit_s: float = Field(
        default=10,
        gt=0,
        le=300,
        description="탐색 제한시간(초); 시간 초과는 불가능 증명 아님",
    )
    max_candidates: int = Field(
        default=3, ge=1, le=20, description="반환할 재검증 후보 최대 개수"
    )


class OptimizationStatus(str, Enum):
    success = "success"
    no_valid_layout = "no_valid_layout"  # none found within the searched space, not proof of impossibility
    timeout = "timeout"
    error = "error"


class FurnitureMove(SchemaModel):
    furniture_id: Id = Field(description="이동한 가구 ID")
    from_center: Point = Field(description="이동 전 가구 중심점(cm)")
    to_center: Point = Field(description="이동 후 가구 중심점(cm)")
    from_rotation_deg: Degrees = Field(description="이동 전 회전각(도)")
    to_rotation_deg: Degrees = Field(description="이동 후 회전각(도)")


class LayoutCandidate(SchemaModel):
    rank: int = Field(ge=1, description="후보 순위; 1부터 시작")
    layout: Layout = Field(description="기존 cm 규격의 가구 배치")
    analysis: AnalysisResult = Field(
        description="해당 후보를 기존 분석기로 재검증한 결과"
    )
    moves: list[FurnitureMove] = Field(
        default_factory=list, description="가구 이동·회전 내역"
    )
    score: float | None = Field(
        default=None,
        description="구현된 최적화기의 후보 지표; 없으면 null, 주택 전체 접근성 점수 아님",
    )

    @model_validator(mode="after")
    def _analysis_matches_layout(self):
        if (self.analysis.layout_id, self.analysis.layout_revision) != (
            self.layout.id,
            self.layout.revision,
        ):
            raise ValueError(
                f"candidate {self.rank} analysis was not run on its layout"
            )
        return self


class SearchStats(SchemaModel):
    time_limit_s: float = Field(
        gt=0, description="탐색 제한시간(초); 시간 초과는 불가능 증명 아님"
    )
    elapsed_s: float = Field(ge=0, description="실제 탐색 소요시간(초)")
    explored_candidates: int | None = Field(
        default=None, ge=0, description="검증한 후보 수; 제공되지 않으면 null"
    )
    solver_status: str | None = Field(
        default=None, description="탐색 종료 사유; 없으면 null"
    )
    search_space: str | None = Field(
        default=None, description="탐색한 범위·제한 설명; 없으면 null"
    )


class ErrorInfo(SchemaModel):
    code: str = Field(min_length=1, description="오류를 구분하는 코드")
    message: str = Field(min_length=1, description="검사 결과 또는 처리 안내")


class OptimizationResult(SchemaModel):
    status: OptimizationStatus = Field(
        description="검사 또는 탐색 결과 상태; 시간 초과를 불가능 판정으로 취급하지 않음"
    )
    floorplan_id: Id = Field(description="참조한 고정 도면 ID")
    floorplan_revision: Revision = Field(
        description="분석에 사용한 고정 도면 수정 버전"
    )
    base_layout_id: Id = Field(description="최적화 기준 가구 배치 ID")
    base_layout_revision: Revision = Field(
        description="최적화 기준 가구 배치 수정 버전"
    )
    input_hash: str | None = Field(
        default=None, description="입력 내용 해시; 제공되지 않으면 null"
    )
    is_mock: bool = Field(
        default=False, description="모의 결과 여부; 실제 계산은 false"
    )
    baseline_analysis: AnalysisResult | None = Field(
        default=None, description="기준 배치를 분석한 결과; 없으면 null"
    )
    candidates: list[LayoutCandidate] = Field(
        default_factory=list, description="기존 분석기로 재검증한 개선 후보 목록"
    )
    search: SearchStats | None = Field(
        default=None, description="탐색 범위·시간·종료 사유; 없으면 null"
    )
    error: ErrorInfo | None = Field(
        default=None, description="실행 오류 상세; 정상 탐색 결과에서는 null"
    )

    @model_validator(mode="after")
    def _status_consistent(self):
        if self.status == OptimizationStatus.success and not self.candidates:
            raise ValueError("success requires at least one re-verified candidate")
        if (
            self.status
            in (OptimizationStatus.no_valid_layout, OptimizationStatus.error)
            and self.candidates
        ):
            raise ValueError(f"{self.status.value} cannot include candidates")
        if (self.status == OptimizationStatus.error) != (self.error is not None):
            raise ValueError(
                "error details are required for, and only for, status error"
            )
        floorplan = (self.floorplan_id, self.floorplan_revision)
        baseline = self.baseline_analysis
        if baseline is not None and (
            (baseline.floorplan_id, baseline.floorplan_revision) != floorplan
            or (baseline.layout_id, baseline.layout_revision)
            != (self.base_layout_id, self.base_layout_revision)
        ):
            raise ValueError(
                "baseline_analysis was not run on the base floorplan and layout"
            )
        for candidate in self.candidates:
            if candidate.layout.floorplan_id != self.floorplan_id:
                raise ValueError(
                    f"candidate {candidate.rank} uses a different floorplan"
                )
            if (
                candidate.analysis.floorplan_id,
                candidate.analysis.floorplan_revision,
            ) != floorplan:
                raise ValueError(
                    f"candidate {candidate.rank} was analyzed on another floorplan or revision"
                )
        ranks = [candidate.rank for candidate in self.candidates]
        if len(set(ranks)) != len(ranks):
            raise ValueError("duplicate candidate ranks")
        return self
