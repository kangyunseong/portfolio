"""Eligibility before AI ranking; scores are reproducible and auditable."""

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from threading import Lock
from typing import Literal
from fastapi import Request
from pydantic import Field, model_validator
from .calculator import Model, Chair, Furniture, Evaluate, evaluate, app
from . import broker_store as store
from .broker_api import ListingView, view
from .live_analysis import _local
from .recommendation_ai import request_ranking, validate_ranking, RankingFailure


class RecommendationRequest(Model):
    region: str = Field(
        default="",
        max_length=100,
        description="희망 지역. 기본 주소 포함 검색이며 외부 AI에 상세 주소를 전송하지 않음",
    )
    types: list[str] = Field(
        default=[], max_length=8, description="선택 주택 유형. 비어 있으면 모든 유형"
    )
    deposit_min: int | None = Field(
        default=None, ge=0, le=10**13, description="보증금 하한 원. null은 제한 없음"
    )
    deposit_max: int | None = Field(
        default=None,
        ge=0,
        le=10**13,
        description="보증금 상한 원. 초과 매물은 추천 제외",
    )
    rent_min: int | None = Field(
        default=None, ge=0, le=10**10, description="월세 하한 원"
    )
    rent_max: int | None = Field(
        default=None, ge=0, le=10**10, description="월세 상한 원. 초과 매물은 추천 제외"
    )
    mobility: Literal["wheelchair", "none", "crutch"] = Field(
        default="wheelchair",
        description="사용자 이동 보조기기. 휠체어에만 규격 기반 실내 경로 필수 조건 적용",
    )
    chair: Chair = Field(
        default_factory=Chair, description="휠체어 폭·길이·한쪽 여유 cm"
    )
    required_targets: list[Literal["kitchen", "bathroom", "bed", "desk"]] = Field(
        default=["kitchen", "bathroom", "bed", "desk"],
        max_length=4,
        description="필수 도달 시설. 검색 화면에서는 주방·욕실 문 앞·침대 옆·책상 앞 모두 확인. 미도달 또는 미확인은 추천 제외",
    )
    transit: Literal["either", "bus", "station"] = Field(
        default="either", description="가까운 교통수단 / 버스 / 지하철 선호"
    )
    max_transit_minutes: int | None = Field(
        default=None,
        ge=1,
        le=120,
        description="필수 교통 이동 시간 상한. 일반 보행 예상 분이며 null은 제한 없음",
    )
    max_threshold_cm: float = Field(
        default=2,
        ge=0,
        le=10,
        description="추천 비교용 문턱 상한 cm. 화면에서는 기본 2cm를 사용하며 공인 안전 기준이 아님",
    )
    max_slope_pct: float = Field(
        default=5,
        ge=0,
        le=20,
        description="추천 비교용 실외 경사 상한 %. 화면에서는 기본 5%를 사용하며 실제 통행 인증이 아님",
    )
    priority: Literal["balanced", "indoor", "transit", "budget"] = Field(
        default="balanced", description="필수 조건 통과 후 적용할 선호 가중치"
    )

    @model_validator(mode="after")
    def ordered(self):
        if len(set(self.required_targets)) != len(self.required_targets):
            raise ValueError("필수 시설은 중복 선택할 수 없습니다.")
        for low, high in (
            (self.deposit_min, self.deposit_max),
            (self.rent_min, self.rent_max),
        ):
            if low is not None and high is not None and low > high:
                raise ValueError("금액 하한이 상한보다 클 수 없습니다.")
        return self


class RecommendationItem(Model):
    listing: ListingView = Field(
        description="추천 매물 및 저장 분석 연결. 시연 자료임을 유지"
    )
    score: float = Field(
        description="공개 가중치로 계산한 0~100 조건 적합 점수. 안전 인증 점수가 아님"
    )
    components: dict[str, float] = Field(
        description="실내 활동성·건물 진입·교통 거리·예산·면적 항목별 0~100 점수"
    )
    reasons: list[str] = Field(
        description="AI가 선택한 근거 코드에 대응하는 검증된 한국어 설명"
    )
    cautions: list[str] = Field(
        description="시연 정보/미확인/거리 부담 등 생략하지 않은 주의 항목"
    )


class RecommendationResponse(Model):
    items: list[RecommendationItem] = Field(
        description="필수 조건을 통과한 최대 3개 매물. 점수 내림차순"
    )
    others: list[dict] = Field(
        default=[],
        description="상위 추천 외 등록 매물. listing은 매물 정보, eligible은 필수 조건 충족 여부, reasons는 제외 사유. 조건 미충족 매물도 상세 열람 가능하며 추천과 구분",
    )
    excluded: list[dict] = Field(
        description="제외 매물 ID·이름 및 필수 조건 미충족/미확인 사유"
    )
    weights: dict[str, int] = Field(description="합계 100인 항목별 가중치")
    method: Literal["ai", "rules", "empty"] = Field(
        description="검증한 AI 추천 / AI 실패 시 명시적 조건 비교 / 충족 매물 없음"
    )
    message: str = Field(
        description="추천 상태 안내. AI 실패 시 완료한 것처럼 표시하지 않음"
    )
    provider: str | None = Field(
        default=None,
        description="내부 검증용 선택 제공사. 사용자 화면에서 모델명 표시 불필요",
    )
    model: str | None = Field(default=None, description="내부 검증용 사용 모델")
    catalog_version: str = Field(
        description="매물 정보와 공간 버전 해시. 조건 결과 캐시 분리"
    )


WEIGHTS = {
    "balanced": {"indoor": 40, "entry": 25, "transit": 20, "budget": 10, "area": 5},
    "indoor": {"indoor": 55, "entry": 25, "transit": 10, "budget": 5, "area": 5},
    "transit": {"indoor": 30, "entry": 20, "transit": 40, "budget": 5, "area": 5},
    "budget": {"indoor": 30, "entry": 20, "transit": 10, "budget": 35, "area": 5},
}
_lock = Lock()
_cache = {}


def normalize(text):
    for old, new in [
        ("경기도", "경기"),
        ("인천광역시", "인천"),
        ("경상북도", "경북"),
        ("서울특별시", "서울"),
    ]:
        text = text.replace(old, new)
    return "".join(text.split())


def route_summary(row, request, storage=store):
    job = storage.analysis(row["analysis_id"]) if row.get("analysis_id") else None
    if not job:
        return None
    case = job["case"]
    furniture = case["initial_furniture"]
    identity = json.dumps(
        [
            case["spatial_hash"],
            request.chair.model_dump(),
            furniture,
            "furniture-approaches-v2",
        ],
        sort_keys=True,
    )
    key = "evaluation:" + hashlib.sha256(identity.encode()).hexdigest()
    saved = storage.setting(key)
    if saved:
        return saved
    targets = ["kitchen", "bathroom", "bed", "desk"]
    result = evaluate(
        Evaluate(
            plan_id=row["id"],
            chair=request.chair,
            furniture=[Furniture(**f) for f in furniture],
            targets=targets,
        ),
        case=case,
    )
    summary = {
        "statuses": {r["id"]: r["status"] for r in result["results"]},
        "reachable": result["reachable"],
        "total": result["total"],
        "spatial_hash": case["spatial_hash"],
    }
    storage.setting(key, summary)
    return summary


def candidate(row, request, storage=store):
    failures = []
    f = row["facts"]
    needed = request.chair.width + 2 * request.chair.clearance
    if row.get("missing_facts") or any(
        row.get(k) is None for k in ("deposit_krw", "monthly_rent_krw", "area_m2")
    ):
        return {
            "listing_id": row["id"],
            "eligible": False,
            "total_score": 0,
            "components": {},
            "evidence": {},
            "cautions": {},
            "failures": ["추천에 필요한 등록 정보 확인 필요"],
        }
    if request.region and normalize(request.region) not in normalize(row["address"]):
        failures.append("희망 지역과 다름")
    if request.types and row["housing_type"] not in request.types:
        failures.append("주택 유형 불일치")
    for title, value, low, high in [
        ("보증금", row["deposit_krw"], request.deposit_min, request.deposit_max),
        ("월세", row["monthly_rent_krw"], request.rent_min, request.rent_max),
    ]:
        if (low is not None and value < low) or (high is not None and value > high):
            failures.append(title + " 범위 벗어남")
    choices = (
        [("버스", row["bus_minutes"])]
        if request.transit == "bus"
        else [("지하철", row["station_minutes"])]
        if request.transit == "station"
        else [("버스", row["bus_minutes"]), ("지하철", row["station_minutes"])]
    )
    available = [c for c in choices if c[1] is not None]
    transport, minutes = (
        min(available, key=lambda c: c[1]) if available else ("교통", None)
    )
    if request.max_transit_minutes is not None and (
        minutes is None or minutes > request.max_transit_minutes
    ):
        failures.append("교통 시간 조건 미충족 또는 미확인")
    evaluation = None
    if request.mobility == "wheelchair":
        if not f["step_free_entry"]:
            failures.append("건물 입구에 계단 없는 길이 없음")
        if min(f["entrance_door_cm"], f["corridor_cm"]) < needed:
            failures.append("출입문 또는 복도 폭 부족")
        if f["threshold_cm"] > request.max_threshold_cm:
            failures.append("현관 문턱이 기본 비교 기준보다 높음")
        if f["floor"] > 1 and (
            not f["elevator"]
            or not f["elevator_stops"]
            or f["elevator_door_cm"] < needed
            or f["elevator_width_cm"] < needed
            or f["elevator_depth_cm"] < request.chair.length
        ):
            failures.append("해당 층 엘리베이터 이용 조건 미충족")
        if (
            not f["outdoor_step_free"]
            or f["outdoor_width_cm"] < needed
            or f["outdoor_step_cm"] > request.max_threshold_cm
            or f["outdoor_slope_pct"] > request.max_slope_pct
        ):
            failures.append("외부 이동로 폭·턱·경사 조건 미충족")
        if "bathroom" in request.required_targets and (
            f["bathroom_door_cm"] < needed
            or f["bathroom_threshold_cm"] > request.max_threshold_cm
        ):
            failures.append("등록된 욕실문 폭 또는 문턱 조건 미충족")
        if not row.get("analysis_id"):
            failures.append("등록 평면도 분석 준비 중")
        if not failures:
            try:
                evaluation = route_summary(row, request, storage)
            except Exception:
                failures.append("실내 계산 확인 필요")
            if not evaluation:
                failures.append("저장된 실내 공간 확인 필요")
            if evaluation:
                labels = {
                    "kitchen": "주방",
                    "bathroom": "욕실 문 앞",
                    "bed": "침대 옆",
                    "desk": "책상 앞",
                }
                for target in request.required_targets:
                    if evaluation["statuses"].get(target) != "reachable":
                        failures.append(
                            labels[target] + " 필수 경로 미충족 또는 미확인"
                        )
    activity = 100 * evaluation["reachable"] / evaluation["total"] if evaluation else 0
    entry = (
        min(
            100,
            max(0, 50 + (min(f["entrance_door_cm"], f["corridor_cm"]) - needed) * 2),
        )
        if request.mobility == "wheelchair"
        else 100
    )
    transit = (
        0
        if minutes is None
        else 100
        if minutes <= 5
        else 70
        if minutes <= 10
        else 35
        if minutes <= 20
        else 5
    )
    budget = []
    for value, cap in [
        (row["deposit_krw"], request.deposit_max),
        (row["monthly_rent_krw"], request.rent_max),
    ]:
        if cap and cap > 0:
            budget.append(max(0, min(100, 50 + 50 * (1 - value / cap))))
    budget_score = (
        sum(budget) / len(budget)
        if budget
        else max(0, 100 - row["monthly_rent_krw"] / 4000)
    )
    components = {
        "indoor": round(activity if request.mobility == "wheelchair" else 100, 1),
        "entry": round(entry, 1),
        "transit": transit,
        "budget": round(budget_score, 1),
        "area": round(min(100, row["area_m2"] / 30 * 100), 1),
    }
    weights = WEIGHTS[request.priority]
    score = round(sum(components[k] * weights[k] / 100 for k in weights), 1)
    evidence = {
        "entry": f"출입문 {f['entrance_door_cm']:g}cm · 복도 {f['corridor_cm']:g}cm",
        "budget": f"보증금 {row['deposit_krw'] / 10000:g}만원 · 월세 {row['monthly_rent_krw'] / 10000:g}만원",
        "area": f"전용 {row['area_m2']:g}m²",
    }
    if minutes is not None:
        evidence["transit"] = f"{transport}까지 일반 보행 약 {minutes}분"
    if evaluation:
        evidence["indoor"] = (
            f"현재 배치에서 {evaluation['total']}곳 중 {evaluation['reachable']}곳 도달 가능"
        )
    cautions = {"demo": "중개인 등록을 가정한 시연 정보가 포함돼요."}
    if evaluation and evaluation["reachable"] < evaluation["total"]:
        cautions["layout"] = "선택하지 않은 시설은 배치 조정이나 추가 확인이 필요해요."
    if minutes is None:
        cautions["transit_unknown"] = "선택한 교통수단의 이동 시간이 미확인이에요."
    elif minutes > 10:
        cautions["transit_far"] = "교통수단까지 이동 거리가 멀어요."
    if request.mobility == "wheelchair":
        cautions["scope"] = "욕실 내부 이용과 실제 현장 통행은 별도 확인이 필요해요."
    return {
        "listing_id": row["id"],
        "eligible": not failures,
        "total_score": score,
        "components": components,
        "evidence": evidence,
        "cautions": cautions,
        "failures": failures,
    }


def recommend(body, storage=store, allow_ai=True):
    # StrictMode/repeated HTTP requests share one calculation and one paid AI request.
    with _lock:
        return _recommend(body, storage, allow_ai)


def _recommend(body, storage=store, allow_ai=True):
    rows = storage.listings()
    version = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    selection = storage.setting("recommendation_provider") or {"provider": "gemini"}
    key = hashlib.sha256(
        (
            body.model_dump_json()
            + str(allow_ai)
            + version
            + json.dumps(selection, sort_keys=True)
        ).encode()
    ).hexdigest()
    if key in _cache:
        return deepcopy(_cache[key])
    candidates = [candidate(row, body, storage) for row in rows]
    eligible = [c for c in candidates if c["eligible"]]
    excluded = [
        {
            "id": c["listing_id"],
            "title": next(r["title"] for r in rows if r["id"] == c["listing_id"]),
            "reasons": c["failures"],
        }
        for c in candidates
        if not c["eligible"]
    ]
    result = {
        "items": [],
        "excluded": excluded,
        "weights": WEIGHTS[body.priority],
        "method": "empty",
        "message": "필수 조건을 모두 만족하는 매물이 없어요. 제외 사유를 확인하고 조건을 조정해보세요.",
        "provider": None,
        "model": None,
        "catalog_version": version,
    }
    if eligible:
        payload = {
            "priority": body.priority,
            "weights": WEIGHTS[body.priority],
            "candidates": [
                {k: v for k, v in c.items() if k != "failures"} for c in eligible
            ],
        }
        try:
            if not allow_ai:
                raise RankingFailure("sign in for AI")
            ranking, meta = request_ranking(selection["provider"], payload)
            chosen = validate_ranking(ranking, eligible)
            result.update(
                method="ai",
                message="필수 조건을 통과한 매물 중 내 우선순위에 맞는 집을 골랐어요.",
                provider=meta["provider"],
                model=meta["model"],
            )
        except RankingFailure:
            chosen = [
                {
                    "listing_id": c["listing_id"],
                    "reason_codes": list(c["evidence"])[:3],
                    "caution_codes": list(c["cautions"]),
                }
                for c in sorted(
                    eligible, key=lambda c: (-c["total_score"], c["listing_id"])
                )[:3]
            ]
            result.update(
                method="rules",
                message="AI 추천에 연결하지 못해, 같은 조건의 점수 비교 결과를 보여드려요.",
            )
        if not allow_ai:
            result["message"] = (
                "조건 점수로 비교한 결과예요. 로그인하면 AI 추천 근거도 확인할 수 있어요."
            )
        for item in chosen:
            c = next(c for c in eligible if c["listing_id"] == item["listing_id"])
            row = next(r for r in rows if r["id"] == c["listing_id"])
            result["items"].append(
                dict(
                    listing=view(row),
                    score=c["total_score"],
                    components=c["components"],
                    reasons=[c["evidence"][code] for code in item["reason_codes"]],
                    cautions=[c["cautions"][code] for code in item["caution_codes"]],
                )
            )
    selected_ids = {item["listing"]["id"] for item in result["items"]}
    result["others"] = [
        {
            "listing": view(next(r for r in rows if r["id"] == c["listing_id"])),
            "eligible": c["eligible"],
            "reasons": c["failures"],
        }
        for c in sorted(
            candidates,
            key=lambda c: (not c["eligible"], -c["total_score"], c["listing_id"]),
        )
        if c["listing_id"] not in selected_ids
    ]
    if result["method"] != "rules":
        if len(_cache) > 100:
            _cache.clear()
        _cache[key] = deepcopy(result)
    return result


@app.post(
    "/activity-api/recommendations",
    response_model=RecommendationResponse,
    summary="필수 조건 기반 AI 맞춤 매물 최대 3개 추천",
    description="로컬 시연 전용. 저장된 중개인 매물·AI 공간을 사용자 예산/지역/휠체어 규격/필수 시설과 비교해 미충족·미확인을 먼저 제외합니다. 실내 경로는 저장 공간으로 계산하고 도면 AI를 재호출하지 않습니다. 공개 가중치로 항목 점수를 계산하고 현재 설정된 AI에 최소한의 익명 후보 지표만 보내 상위 3개와 근거 코드를 받습니다. AI의 순위·필수 조건·근거는 서버에서 재검증합니다. 실패 시 조건 비교임을 명시하며 필수 조건을 완화하지 않습니다. 동일 조건·공간 버전은 캐시합니다. 외부403, 잘못된 조건422. AI 사용량이 발생합니다. 실제 통행 적합성 인증은 아닙니다.",
)
def recommend_endpoint(body: RecommendationRequest, request: Request):
    _local(request)
    return recommend(body)
