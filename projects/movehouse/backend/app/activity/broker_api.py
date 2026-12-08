"""Broker registration and saved floorplan reads for the local presentation."""

import base64
import hashlib
from typing import Literal
from uuid import UUID
import cv2
import numpy as np
from fastapi import HTTPException, Path, Request, Response
from pydantic import Field
from .calculator import app, Model
from . import broker_store as store
from . import live_analysis as live


class BrokerFacts(Model):
    floor: int = Field(
        ge=1, le=100, description="시연 매물 층수. 실제 세대 실측이 아닌 등록자 가정값"
    )
    elevator: bool = Field(description="엘리베이터 유무에 대한 등록자 가정값")
    elevator_door_cm: float = Field(
        ge=0, le=500, description="엘리베이터 문 유효 폭 cm, 시연 입력"
    )
    elevator_width_cm: float = Field(
        ge=0, le=1000, description="엘리베이터 내부 폭 cm, 시연 입력"
    )
    elevator_depth_cm: float = Field(
        ge=0, le=1000, description="엘리베이터 내부 길이 cm, 시연 입력"
    )
    elevator_stops: bool = Field(description="해당 층에 정차하는지에 대한 시연 입력")
    step_free_entry: bool = Field(
        description="건물 입구까지 계단 없이 이동할 수 있는지에 대한 시연 입력"
    )
    entrance_door_cm: float = Field(
        gt=0, le=500, description="세대 출입문 유효 폭 cm, 등록자 가정값"
    )
    corridor_cm: float = Field(
        gt=0, le=1000, description="공용 복도 최소 폭 cm, 등록자 가정값"
    )
    threshold_cm: float = Field(
        ge=0, le=100, description="현관 문턱 높이 cm, 등록자 가정값"
    )
    bathroom_door_cm: float = Field(
        gt=0, le=300, description="욕실문 유효 폭 cm, 등록자 가정값"
    )
    bathroom_threshold_cm: float = Field(
        ge=0, le=100, description="욕실 문턱 높이 cm, 등록자 가정값"
    )
    bathroom_turn_cm: float = Field(
        gt=0, le=500, description="욕실 회전 공간 직경 cm, 등록자 가정값"
    )
    outdoor_width_cm: float = Field(
        gt=0, le=1000, description="선택 교통수단 이동로 최소 폭 cm, 시연 가정값"
    )
    outdoor_step_cm: float = Field(
        ge=0, le=100, description="선택 이동로의 최대 턱 높이 cm, 시연 가정값"
    )
    outdoor_slope_pct: float = Field(
        ge=0, le=100, description="선택 이동로의 최대 경사 %, 시연 가정값"
    )
    outdoor_step_free: bool = Field(
        description="정류장/역 입구까지 계단 없는 길 연결에 대한 시연 가정값"
    )
    interior_confirmed: bool = Field(
        description="등록자가 현재 내부 상태를 확인했다는 시연 가정값. 공급 입체도를 실제 사진으로 바꾸지 않음"
    )


class BrokerListing(Model):
    id: str = Field(
        pattern=r"^[a-z0-9_-]{1,64}$", description="로컬 시연 매물 및 도면 ID"
    )
    title: str = Field(min_length=1, max_length=100, description="매물명")
    address: str = Field(
        min_length=1,
        max_length=200,
        description="단지 기본 주소. 외부 AI 추천에는 전송하지 않음",
    )
    housing_type: str = Field(default="원룸", max_length=30, description="주택 유형")
    area_m2: float = Field(
        gt=0, le=10000, description="전용 면적 제곱미터. 공급자료 또는 시연 입력"
    )
    deposit_krw: int = Field(
        ge=0, le=10**13, description="보증금 원. 공급자료 대표 가격 또는 시연 입력"
    )
    monthly_rent_krw: int = Field(
        ge=0, le=10**10, description="월세 원. 공급자료 대표 가격 또는 시연 입력"
    )
    description: str = Field(
        max_length=2000, description="등록자 시연 설명. 모델 지시문으로 해석하지 않음"
    )
    data_kind: Literal["synthetic_demo"] = Field(
        default="synthetic_demo",
        description="중개인 등록을 가정한 시연 자료. 실제 확인 정보와 구분",
    )
    facts: BrokerFacts = Field(
        description="누락 항목을 채운 시연용 건물·실외 접근성 입력값"
    )
    bus_name: str = Field(
        max_length=100, description="시연 또는 조회된 버스 정류장 이름"
    )
    bus_minutes: int | None = Field(
        ge=0, le=240, description="일반 보행 예상 분. null은 미확인"
    )
    station_name: str = Field(
        max_length=100, description="시연 또는 조회된 지하철역 이름"
    )
    station_minutes: int | None = Field(
        ge=0,
        le=240,
        description="일반 보행 예상 분. null은 해당 지역 지하철 없음/미확인",
    )
    transit_basis: str = Field(
        max_length=300, description="실제 지도 조회와 시연 가정값의 출처 구분"
    )
    source_url: str = Field(
        default="", max_length=2000, description="원본 도면 및 공급자료 출처"
    )


class ListingView(BrokerListing):
    analysis_id: str | None = Field(
        default=None, description="영구 저장된 분석 ID. 완료 전 null"
    )
    updated_at: str = Field(description="마지막 등록/분석 저장 UTC 시각")
    analysis_status: Literal["ready", "pending"] = Field(
        description="도면 분석 저장 완료 또는 준비 필요"
    )


class RegisterRequest(Model):
    listing: BrokerListing = Field(description="중개인이 입력한 로컬 시연 매물 정보")
    image_base64: str | None = Field(
        default=None,
        max_length=12_000_000,
        description="PNG/JPEG/WebP 도면 base64. 새 업로드는 PNG로 정규화하고 변경 시 이전 분석 연결을 해제",
    )


class AnalyzeRequest(Model):
    request_id: UUID = Field(
        description="등록 시 분석 버튼 한 번당 UUID. 동일 요청의 중복 AI 호출 방지"
    )


def view(row):
    return dict(row, analysis_status="ready" if row.get("analysis_id") else "pending")


@app.get(
    "/activity-api/broker/listings",
    response_model=list[ListingView],
    summary="중개인 시연 등록 매물 목록",
    description="로컬 미리보기 전용. 서버 디스크에 저장된 시연 매물 및 도면 준비 상태를 반환합니다. 실제 계정/공용 매물 DB에 게시하지 않습니다. AI 호출은 없습니다. 외부 요청 403.",
)
def get_listings(request: Request):
    live._local(request)
    return [view(row) for row in store.listings()]


@app.post(
    "/activity-api/broker/listings",
    response_model=ListingView,
    summary="중개인 시연 매물과 평면도 저장",
    description="로컬 미리보기 전용 중개인 등록. 가상 자료임을 유지하며 입력 정보와 선택 이미지를 SQLite에 영구 저장합니다. PNG/JPEG/WebP 도면을 지원하고 PDF는 PNG로 변환해 첨부해야 합니다. 공간 분석은 별도 분석 시작 API로 요청합니다. 동일 이미지 재저장은 기존 분석을 유지하고 이미지 변경은 분석 연결을 해제합니다. 외부 요청403, 잘못된 이미지422. 원격 게시나 메시지 발송 없음.",
)
def register(body: RegisterRequest, request: Request):
    live._local(request)
    raw = None
    if body.image_base64:
        try:
            decoded = base64.b64decode(body.image_base64, validate=True)
            image = cv2.imdecode(
                np.frombuffer(decoded, dtype=np.uint8), cv2.IMREAD_COLOR
            )
            if image is None or image.shape[0] * image.shape[1] > 24_000_000:
                raise ValueError()
            ok, png = cv2.imencode(".png", image)
            if not ok:
                raise ValueError()
            raw = png.tobytes()
        except Exception:
            raise HTTPException(
                422, "평면도는 24메가픽셀 이하 PNG/JPEG/WebP 이미지로 올려주세요."
            ) from None
    if raw is None and store.image_bytes(body.listing.id) is None:
        raise HTTPException(422, "새 매물에는 평면도 이미지가 필요해요.")
    return view(store.save_listing(body.listing.model_dump(), raw))


@app.get(
    "/activity-api/broker/listings/{plan_id}",
    response_model=ListingView,
    summary="저장된 중개인 시연 매물 상세",
    description="로컬 전용. 같은 매물의 정보와 저장 분석 연결을 읽습니다. AI 호출 없음. 없는 매물404, 외부 요청403.",
)
def get_listing(
    request: Request,
    plan_id: str = Path(pattern=r"^[a-z0-9_-]{1,64}$", description="로컬 시연 매물 ID"),
):
    live._local(request)
    store.bootstrap()
    row = store.listing(plan_id)
    if not row:
        raise HTTPException(404, "등록 매물을 찾을 수 없어요.")
    return view(row)


@app.post(
    "/activity-api/broker/listings/{plan_id}/analyze",
    response_model=live.AnalysisView,
    status_code=202,
    summary="등록 평면도 AI 분석 후 영구 저장",
    description="로컬 중개인 시연 전용. 저장한 도면을 Gemini로 분석하고 검증된 공간·이미지 해시·모델·시각을 영구 저장합니다. 같은 이미지의 완료 분석은 재사용합니다. 사용자의 매물 열람/가구 편집에서는 AI를 호출하지 않습니다. 입력 변경 시 새 분석이 필요합니다. 외부403, 미등록404, 중복불일치409, 동시요청429, 키누락503. 실제 AI 사용량이 발생하며 실패 결과는 추천 후보로 올리지 않습니다.",
)
def analyze(
    body: AnalyzeRequest,
    request: Request,
    plan_id: str = Path(
        pattern=r"^[a-z0-9_-]{1,64}$", description="분석할 등록 매물 ID"
    ),
):
    live._local(request)
    store.bootstrap()
    row = store.listing(plan_id)
    if not row:
        raise HTTPException(404, "먼저 매물을 저장해주세요.")
    if row.get("analysis_id"):
        saved = store.analysis(row["analysis_id"])
        if saved:
            return live._view(saved)
    raw = store.image_bytes(plan_id)
    if not raw:
        raise HTTPException(404, "등록 평면도 이미지가 없어요.")
    source = {
        "id": plan_id,
        "label": row["title"],
        "image_url": f"/activity-api/plans/{plan_id}/image",
        "source_url": row["source_url"],
        "image_sha256": hashlib.sha256(raw).hexdigest(),
    }
    return live.start(plan_id, body.request_id, persist=True, uploaded=(source, raw))


@app.get(
    "/activity-api/broker/listings/{plan_id}/space",
    response_model=live.AnalysisView,
    summary="사용자 열람용 저장 공간 조회",
    description="로컬 전용. 중개인 등록 시 분석·저장한 공간을 읽으며 외부 AI 호출을 하지 않습니다. 서버 재시작 후에도 유지됩니다. 미등록404, 분석 준비 전409, 외부403. 반환한 analysis_id로 가구별 경로만 다시 계산할 수 있습니다.",
)
def space(
    request: Request,
    response: Response,
    plan_id: str = Path(
        pattern=r"^[a-z0-9_-]{1,64}$", description="열람할 시연 매물 ID"
    ),
):
    live._local(request)
    response.headers["Cache-Control"] = "no-store"
    row = store.listing(plan_id)
    job = store.analysis(row["analysis_id"]) if row and row.get("analysis_id") else None
    if not job:
        raise HTTPException(
            409, "중개인이 평면도를 준비하고 있어요. 분석 저장 후 이용할 수 있습니다."
        )
    result = live._view(job)
    # A metadata edit changes the display title, not the immutable geometry/hash.
    result["plan"] = {**result["plan"], "label": row["title"]}
    return result
