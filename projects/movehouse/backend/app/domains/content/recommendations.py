"""Recommendations read the same PostgreSQL catalog and immutable AI spaces as detail pages."""

from copy import deepcopy
from uuid import UUID
from sqlalchemy import select
from fastapi import APIRouter
from pydantic import Field
from app.core.schemas import ApiModel
from app.domains.auth.dependencies import OptionalUser
from app.domains.housing.models import Housing
from app.activity.recommendations import RecommendationRequest, recommend
from .dependencies import ContentDependency
from .models import HousingContent
from .activity import current
from app.core.errors import ServiceError
from app.core.openapi import error_responses

router = APIRouter(
    tags=["content"], responses=error_responses(401, 403, 404, 409, 413, 415, 422, 503)
)


class RecommendationRead(ApiModel):
    items: list[dict] = Field(
        description="필수 조건을 통과한 최대 3개 서버 매물과 점수·근거"
    )
    others: list[dict] = Field(description="추천 외 공개 매물과 확인할 점")
    excluded: list[dict] = Field(description="필수 조건 미충족·미확인 사유")
    weights: dict[str, int] = Field(description="합계100 항목별 가중치")
    method: str = Field(
        description="ai/rules/empty: 검증한 AI 추천·조건 비교·적합 매물 없음"
    )
    message: str = Field(description="사용자용 추천 상태 안내")
    provider: str | None = Field(description="실제 호출 제공사 또는 null")
    model: str | None = Field(description="실제 호출 모델 또는 null")
    catalog_version: str = Field(description="자료·공간 버전 해시")


class Catalog:
    def __init__(self, service):
        self.service = service
        self.jobs = {}
        self.cache = {}

    def setting(self, key, value=None):
        if value is not None:
            self.cache[key] = value
        return self.cache.get(key)

    def analysis(self, aid):
        return self.jobs.get(aid)

    def listings(self):
        db = self.service.repository.session
        rows = []
        for h in db.scalars(
            select(Housing).where(Housing.is_published.is_(True)).order_by(Housing.id)
        ):
            content = db.get(HousingContent, h.id)
            data = content.data if content else {}
            registration = data.get("registration") or {}
            snapshot = registration.get("broker_snapshot") or {}
            row = deepcopy(snapshot)
            aid = None
            try:
                job = current(self.service, h.id)
                if job.data.get("status") == "ready" and job.data.get("case"):
                    aid = job.id.hex
                    self.jobs[aid] = job.data
            except ServiceError as error:
                if error.status_code != 409:
                    raise
            base = "/backend/api/housing/" + str(h.id) + "/attachments/"
            row.update(
                legacy_plan_id=snapshot.get("id"),
                id=str(h.id),
                housing_id=str(h.id),
                title=h.title,
                address=h.address,
                housing_type=h.housing_type,
                area_m2=float(h.area_sqm) if h.area_sqm is not None else None,
                deposit_krw=h.deposit_won,
                monthly_rent_krw=h.monthly_rent_won,
                description=data.get("additional_information") or "",
                source_url=h.source_url or "",
                data_kind="synthetic_demo"
                if h.source_type == "demo_sample"
                else "real_listing",
                updated_at=h.updated_at.isoformat(),
                analysis_id=aid,
                photo_urls=[base + fid for fid in data.get("photo_ids", [])],
                floorplan_image_url=base + data["floorplan_file_id"]
                if data.get("floorplan_file_id")
                else None,
            )
            if snapshot:
                facts = row["facts"]
                missing = False
                for field, key in [
                    ("entrance_door_width_cm", "entrance_door_cm"),
                    ("threshold_height_cm", "threshold_cm"),
                ]:
                    value = registration.get(field)
                    if value not in (None, ""):
                        facts[key] = float(value)
                    elif (
                        field == "threshold_height_cm"
                        and registration.get("threshold_presence") is False
                    ):
                        facts[key] = 0
                    else:
                        missing = True
                corridor = registration.get("corridor_width") or {}
                if corridor.get("kind") == "cm" and corridor.get("width_cm"):
                    facts["corridor_cm"] = float(corridor["width_cm"])
                else:
                    missing = True
                if registration.get("elevator") in ("yes", "no"):
                    facts["elevator"] = registration["elevator"] == "yes"
                else:
                    missing = True
                steps, ramp = (
                    registration.get("entrance_steps_presence"),
                    registration.get("entrance_ramp_presence"),
                )
                if steps is not None:
                    facts["step_free_entry"] = not steps or ramp is True
                else:
                    missing = True
                row["missing_facts"] = missing
            if not snapshot:
                row.update(
                    facts={},
                    missing_facts=True,
                    bus_name="",
                    bus_minutes=None,
                    station_name="",
                    station_minutes=None,
                    transit_basis="미확인",
                )
            rows.append(row)
        return rows


@router.post(
    "/recommendations/housing",
    response_description="처리된 매물 자료와 상태",
    response_model=RecommendationRead,
    summary="서버 매물 맞춤 추천",
    description="공개 매물의 등록 정보·저장된 AI 공간을 비교해 최대3개를 추천합니다. 미확인 필수 조건은 제외하고 그 외 매물로 표시합니다. 로그인 시 익명 후보 지표만 AI에 전달하며 도면 AI는 재호출하지 않습니다. 비로그인은 동일 점수 규칙으로 비교합니다. 잘못된 조건422.",
)
def recommendations(
    body: RecommendationRequest, user: OptionalUser, service: ContentDependency
):
    return recommend(body, storage=Catalog(service), allow_ai=False)
