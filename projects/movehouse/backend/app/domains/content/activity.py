"""Server-backed floorplan interpretation and furniture evaluation."""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID, uuid4
import hashlib
import cv2
import numpy as np
from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_engine
from app.core.errors import ServiceError
from app.core.schemas import ApiModel
from app.domains.auth.dependencies import CurrentUser, OptionalUser
from app.domains.housing.models import Housing
from app.activity import live_analysis as live
from app.activity.calculator import Evaluate, EvaluationResponse, evaluate
from .dependencies import ContentDependency
from .router import HousingId
from .models import HousingContent
from .activity_models import HousingActivityAnalysis as Analysis
from .files import file_path
from app.core.openapi import error_responses

router = APIRouter(
    tags=["content"], responses=error_responses(401, 403, 404, 409, 413, 415, 422, 503)
)


class StartRequest(ApiModel):
    request_id: UUID = Field(
        description="분석 시작 UUID. 동일 요청은 AI를 다시 호출하지 않음"
    )


def source(service, housing_id):
    content = service.repository.document(HousingContent, housing_id)
    fid = content.data.get("floorplan_file_id") if content else None
    file = service.repository.attachment(housing_id, UUID(fid)) if fid else None
    if not file:
        raise ServiceError(
            409, "floorplan_missing", "매물에 평면도를 먼저 저장해주세요."
        )
    return file


def latest(service, housing_id):
    return service.repository.session.scalar(
        select(Analysis)
        .where(Analysis.housing_id == housing_id)
        .order_by(Analysis.created_at.desc(), Analysis.id.desc())
    )


def current(service, housing_id):
    file = source(service, housing_id)
    row = latest(service, housing_id)
    if not row or row.source_file_id != file.id or row.source_sha256 != file.sha256:
        raise ServiceError(
            409,
            "analysis_missing",
            "현재 평면도의 분석이 필요해요. 등록자가 분석을 완료하면 이용할 수 있어요.",
        )
    return row


def public_job(row, housing):
    result = live.AnalysisView.model_validate(live._view(row.data)).model_dump()
    result["plan_id"] = str(housing.id)
    if result.get("plan"):
        result["plan"] = {
            **result["plan"],
            "id": str(housing.id),
            "analysis_id": row.id.hex,
            "label": housing.title,
            "image_url": f"/backend/api/housing/{housing.id}/attachments/{row.source_file_id}",
        }
    if (
        result["status"] == "running"
        and (datetime.now(timezone.utc) - row.created_at).total_seconds() > 600
    ):
        result.update(
            status="failed",
            error_code="interrupted",
            message="분석이 중단됐어요. 등록 화면에서 다시 시작해주세요.",
        )
    return result


def persist_result(housing_id, analysis_id, job):
    data = live._view(job)
    if job.get("case"):
        data["case"] = job["case"]
    with Session(get_engine()) as db:
        # Wait until the start transaction releases its parent-row lock.
        db.scalar(select(Housing).where(Housing.id == housing_id).with_for_update())
        row = db.get(Analysis, analysis_id)
        if row:
            row.data = data
            db.commit()


@router.get(
    "/housing/{housing_id}/floorplan-analysis",
    response_description="처리된 매물 자료와 상태",
    response_model=live.AnalysisView,
    summary="매물 AI 도면 분석 조회",
    description="공개 매물 또는 인증한 소유자의 현재 평면도 분석을 PostgreSQL에서 조회합니다. 모델·공간·원본 해시를 보존하며 AI는 호출하지 않습니다. 비공개404, 원본 변경 또는 미분석409.",
)
def read_analysis(
    housing_id: HousingId, user: OptionalUser, service: ContentDependency
):
    housing = service.readable(housing_id, user)
    return public_job(current(service, housing_id), housing)


@router.post(
    "/housing/{housing_id}/floorplan-analysis",
    response_description="처리된 매물 자료와 상태",
    response_model=live.AnalysisView,
    status_code=202,
    summary="내 매물 평면도 AI 분석 저장",
    description="Bearer 인증한 소유자만 실행합니다. 저장된 PNG/JPEG/WebP를 AI로 해석하고 검증 결과를 같은 매물에 영구 저장합니다. 완료된 같은 원본은 재사용합니다. 실제 AI 사용량이 발생하며 가구 이동은 AI를 재호출하지 않습니다. 타인403, 파일없음409, PDF·이미지형식415, 키누락503, 동시요청429.",
)
def start_analysis(
    housing_id: HousingId,
    body: StartRequest,
    user: CurrentUser,
    service: ContentDependency,
):
    housing = service.writable(housing_id, user)
    file = source(service, housing_id)
    db = service.repository.session
    previous = db.scalar(
        select(Analysis).where(
            Analysis.housing_id == housing_id, Analysis.request_id == body.request_id
        )
    )
    if previous:
        if previous.source_file_id != file.id:
            raise ServiceError(
                409, "analysis_request_conflict", "다른 평면도에 사용한 요청 ID입니다."
            )
        return public_job(previous, housing)
    old = latest(service, housing_id)
    if (
        old
        and old.source_file_id == file.id
        and old.source_sha256 == file.sha256
        and public_job(old, housing)["status"] in ("ready", "running")
    ):
        return public_job(old, housing)
    raw = file_path(file.id).read_bytes()
    if file.content_type == "application/pdf":
        raise ServiceError(
            415,
            "image_required",
            "AI 분석에는 평면도를 PNG/JPEG/WebP 이미지로 올려주세요. PDF 원본은 서버에 보관돼요.",
        )
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[0] * image.shape[1] > 24000000:
        raise ServiceError(
            415, "image_invalid", "분석 가능한 24메가픽셀 이하 이미지가 필요해요."
        )
    if hashlib.sha256(raw).hexdigest() != file.sha256:
        raise ServiceError(409, "source_changed", "평면도 원본을 다시 확인해주세요.")
    aid = uuid4()
    src = {
        "id": str(housing_id),
        "label": housing.title,
        "image_url": f"/backend/api/housing/{housing_id}/attachments/{file.id}",
        "source_url": housing.source_url or "",
        "image_sha256": file.sha256,
    }
    db.add(
        Analysis(
            id=aid,
            housing_id=housing_id,
            request_id=body.request_id,
            source_file_id=file.id,
            source_sha256=file.sha256,
            data={},
        )
    )
    db.flush()
    job = live.start(
        str(housing_id),
        body.request_id,
        uploaded=(src, raw),
        analysis_id=aid.hex,
        on_complete=lambda result: persist_result(housing_id, aid, result),
    )
    record = db.get(Analysis, aid)
    record.data = job
    db.commit()
    db.refresh(record)
    return public_job(record, housing)


@router.post(
    "/housing/{housing_id}/activity/evaluate",
    response_description="처리된 매물 자료와 상태",
    response_model=EvaluationResponse,
    summary="저장 도면의 가구 이동 경로 계산",
    description="공개 매물 또는 인증한 소유자의 현재 AI 공간으로 휠체어·가구 배치를 계산합니다. 책상 앞면과 침대 양옆 중 한쪽 접근을 판정하며 AI는 호출하지 않습니다. 비공개404, 도면·분석ID 불일치409, 배치 오류422. 탐색 미해결은 unknown입니다.",
)
def evaluate_housing(
    housing_id: HousingId,
    body: Evaluate,
    user: OptionalUser,
    service: ContentDependency,
):
    service.readable(housing_id, user)
    row = current(service, housing_id)
    if (
        body.plan_id != str(housing_id)
        or body.analysis_id != row.id.hex
        or row.data.get("status") != "ready"
    ):
        raise ServiceError(
            409, "analysis_mismatch", "현재 매물의 최신 분석으로 다시 계산해주세요."
        )
    result = evaluate(body, case=deepcopy(row.data.get("case") or row.data["plan"]))
    result["plan_id"] = str(
        housing_id
    )  # Imported geometry retains its historical source id internally.
    result["analysis_id"] = row.id.hex
    return result


from .schemas import ContentRead, AttachmentRead
from app.domains.housing.schemas import HousingRead


class HousingBundle(ApiModel):
    housing: HousingRead = Field(description="서버 매물 기본 정보")
    content: ContentRead | None = Field(
        description="서버 부가자료; 아직 저장하지 않았으면 null"
    )
    attachments: list[AttachmentRead] = Field(description="같은 매물의 첨부 메타데이터")
    analysis: live.AnalysisView | None = Field(
        description="현재 원본과 일치하는 AI 분석; 미분석·원본 변경은 null"
    )


@router.get(
    "/housing/{housing_id}/bundle",
    response_description="처리된 매물 자료와 상태",
    response_model=HousingBundle,
    summary="매물 통합 자료 조회",
    description="공개 매물 또는 인증한 소유자의 기본 정보·사진·평면도·접근성·AI 분석을 같은 매물 ID로 조회합니다. 소유자 외에는 상세주소를 숨기고 비공개 매물은404입니다. AI 호출·브라우저 자료 의존이 없습니다.",
)
def bundle(housing_id: HousingId, user: OptionalUser, service: ContentDependency):
    housing = service.readable(housing_id, user)
    content = (
        service.content(housing_id, user)
        if service.repository.document(HousingContent, housing_id)
        else None
    )
    try:
        job = public_job(current(service, housing_id), housing)
    except ServiceError as error:
        if error.status_code != 409:
            raise
        job = None
    return HousingBundle(
        housing=housing,
        content=content,
        attachments=service.attachments(housing_id, user),
        analysis=job,
    )
