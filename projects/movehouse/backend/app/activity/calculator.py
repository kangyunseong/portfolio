"""Local, curated-dataset activity API. No DB, credentials, paid AI or shared schema changes."""

import hashlib
import json
import math
from dataclasses import replace
from functools import lru_cache
from pathlib import Path as FilePath
from typing import Literal

from fastapi import FastAPI, HTTPException, Path, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from shapely import Point as SPoint, LineString, box, affinity, unary_union
from shapely.geometry import shape, mapping
from app.schemas import Point
from .motion import Body, Capabilities, MotionConfig, MotionPlanner
from .route_checks import check_path_sweeps, motion_stats

DATA = FilePath(__file__).resolve().parents[2] / "data/activity"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Chair(Model):
    width: float = Field(default=65, ge=30, le=160, description="휠체어 전체 폭 cm")
    length: float = Field(default=105, ge=40, le=220, description="발판 포함 길이 cm")
    clearance: float = Field(
        default=3, ge=0, le=20, description="이동 시 좌우 추가 여유 cm"
    )


class Furniture(Model):
    id: str = Field(min_length=1, max_length=50, description="배치 가구의 고유 ID")
    label: str = Field(min_length=1, max_length=50, description="화면 표시 이름")
    x: float = Field(ge=0, le=5000, description="가구 중심 x cm")
    y: float = Field(ge=0, le=5000, description="가구 중심 y cm")
    width: float = Field(ge=20, le=350, description="회전 전 가로 길이 cm")
    depth: float = Field(ge=20, le=350, description="회전 전 세로 길이 cm")
    rotation: Literal[0, 90, 180, 270] = Field(
        default=0, description="시계방향 회전 각도"
    )
    side: Literal["left", "right", "top", "bottom"] = Field(
        default="bottom",
        description="회전 전 책상 앞면 또는 일반 가구 접근 면. 침대는 이 값과 무관하게 로컬 left/right 양옆 중 한 면 도달로 판정",
    )


class Evaluate(Model):
    analysis_id: str | None = Field(
        default=None,
        pattern="^[a-f0-9]{32}$",
        description="이번 AI 해석 결과 ID. 지정하면 해당 서버 공간만 사용하고, 만료·실패 시 저장 자료로 대체하지 않음. 생략은 기존 고정 자료 API 호환용",
    )
    plan_id: str = Field(description="지원 도면 ID")
    chair: Chair = Field(
        default_factory=Chair, description="이번 시연에 적용할 사용자 규격"
    )
    furniture: list[Furniture] = Field(
        max_length=12, description="확정한 가구 배치; 실제 가구의 실측을 의미하지 않음"
    )
    targets: list[str] = Field(
        min_length=1,
        max_length=16,
        description="주방·욕실 문 앞, 배치 가구 최대 12개와 도면의 고정 침대·책상 최대 2개를 합친 대상 ID 최대 16개. 현재 배치에 존재하는 ID만 허용",
    )

    @field_validator("targets")
    @classmethod
    def unique_targets(cls, v):
        if len(v) != len(set(v)):
            raise ValueError("duplicate targets")
        return v


class ApproachCheck(Model):
    approach_side: Literal["left", "right", "top", "bottom"] = Field(
        description="회전 후 도면 기준 접근 면"
    )
    local_approach_side: Literal["left", "right", "top", "bottom"] = Field(
        description="회전 전 가구 기준 접근 면. 침대 left=A, right=B"
    )
    status: Literal["reachable", "blocked", "unknown"] = Field(
        description="해당 면 도달 확인 / 기하학적 막힘 확인 / 탐색 미해결"
    )
    reason: str = Field(description="해당 면 판정 이유")
    goal: list[float] = Field(
        description="도달한 최종 중심 또는 미해결 접근 영역 중심 [x,y] cm"
    )


class FacilityEvaluation(Model):
    # Preserve existing diagnostic/playback evidence without changing its schema.
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)
    id: str = Field(description="시설 또는 가구 ID")
    label: str = Field(description="시설 표시 이름")
    status: Literal["reachable", "blocked", "unknown"] = Field(
        description="시설 판정. 침대는 한 면 도달이면 reachable, 양면 모두 blocked일 때만 blocked"
    )
    reason: str = Field(description="시설 최종 판정 이유")
    goal: list[float] = Field(
        description="표시 경로의 도착점 또는 미해결 목표 중심 [x,y] cm"
    )
    poses: list[list[float]] = Field(
        description="검증된 성공 경로 [중심 x cm,중심 y cm,방향 도] 목록. 미도달은 빈 목록"
    )
    distance_cm: float = Field(description="표시 성공 경로의 이동 거리 cm")
    heading_change_deg: float = Field(description="표시 성공 경로의 누적 방향 변화 도")
    approach_policy: Literal["either_bed_side", "desk_front", "single_side"] | None = (
        Field(
            default=None,
            description="가구 접근 규칙: 침대 양옆 중 하나 / 책상 앞면 / 일반 단일 면",
        )
    )
    approach_side: str | None = Field(
        default=None, description="표시 경로 또는 진단의 회전 후 도면 기준 면"
    )
    local_approach_side: str | None = Field(
        default=None,
        description="표시 경로 또는 진단의 회전 전 면. 침대 left=A, right=B",
    )
    approaches: list[ApproachCheck] | None = Field(
        default=None,
        description="검사한 가구 면별 판정. 침대 2개, 책상 1개. 모두 실제 검사하며 머리·발끝은 침대 접근 후보가 아님",
    )


class EvaluationResponse(Model):
    analysis_id: str | None = Field(
        default=None, description="사용한 실제 AI 해석 ID. 기존 고정 자료 계산은 null"
    )
    spatial_hash: str | None = Field(
        default=None,
        description="사용한 AI 추출 공간 SHA-256. 같은 분석의 배치 편집 동안 유지",
    )
    plan_id: str = Field(description="계산한 지원 도면 ID")
    calculation_version: str = Field(
        description="계산 규칙 버전. 공간 자료 해시·입력 해시와 함께 캐시 구분"
    )
    input_hash: str = Field(
        description="사용자 조건·가구·시설 입력의 SHA-256. 규칙 버전은 별도 calculation_version 사용"
    )
    start: list[float] = Field(description="현관 안쪽 시작 자세 [x cm,y cm,방향 도]")
    results: list[FacilityEvaluation] = Field(
        description="시설별 판정·표시 경로와 가구 접근 면 결과"
    )
    reachable: int = Field(description="도달이 확인된 선택 시설 수")
    total: int = Field(description="선택 시설 총수")
    scope: str = Field(description="계산의 평가 범위")
    assumptions: list[str] = Field(description="계산 조건 및 평가에 포함하지 않은 항목")


class Identify(Model):
    sha256: str = Field(
        pattern="^[a-f0-9]{64}$",
        description="업로드 파일의 SHA-256; 파일 내용은 전송하지 않음",
    )


@lru_cache(maxsize=1)
def catalog():
    return {
        c["id"]: c
        for c in json.loads((DATA / "catalog.json").read_text(encoding="utf8"))
    }


def get_case(plan_id):
    if plan_id not in catalog():
        raise HTTPException(404, "지원하지 않는 도면입니다.")
    return catalog()[plan_id]


def furniture_shape(f):
    return affinity.rotate(
        box(f.x - f.width / 2, f.y - f.depth / 2, f.x + f.width / 2, f.y + f.depth / 2),
        f.rotation,
        origin=(f.x, f.y),
    )


def target_for(f):
    sides = ["right", "bottom", "left", "top"]
    return dict(
        id=f.id,
        label=f.label,
        bounds=list(furniture_shape(f).bounds),
        side=sides[(sides.index(f.side) + f.rotation // 90) % 4],
    )


def furniture_targets(f):
    """Rotate each semantic face with its furniture, never use bed head/foot."""
    kind = f.id.split("_")[0]
    local_sides = ["left", "right"] if kind == "bed" else [f.side]
    policy = (
        "either_bed_side"
        if kind == "bed"
        else "desk_front"
        if kind == "desk"
        else "single_side"
    )
    return [
        dict(
            target_for(f.model_copy(update={"side": side})),
            local_side=side,
            approach_policy=policy,
        )
        for side in local_sides
    ]


def approach(target, body):
    x1, y1, x2, y2 = target["bounds"]
    pad = body.length_cm / 2 + 4
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    side = target["side"]
    span = max(
        6,
        ((y2 - y1) if side in ("left", "right") else (x2 - x1)) / 2
        - body.moving_width_cm / 2,
    )
    if side == "right":
        return box(x2 + pad, cy - span, x2 + pad + 12, cy + span), 180
    if side == "left":
        return box(x1 - pad - 12, cy - span, x1 - pad, cy + span), 0
    if side == "bottom":
        return box(cx - span, y2 + pad, cx + span, y2 + pad + 12), 270
    return box(cx - span, y1 - pad - 12, cx + span, y1 - pad), 90


@lru_cache(maxsize=12)
def initial_layout(plan_id):
    case = get_case(plan_id)
    return (
        [dict(f) for f in case["initial_furniture"]]
        if "initial_furniture" in case
        else propose_layout(case)
    )


def propose_layout(c, *, seed=None):
    from random import Random

    rng = Random(seed) if seed is not None else None
    free = shape(c["free"])
    result = []
    # Room semantics constrain the WHOLE furniture footprint, not just its
    # center. Extraction's generic free-space hint may be inside the kitchen.
    rooms = c.get("rooms", [])
    residential = [
        shape(r["polygon"]) for r in rooms if r.get("kind") in ("living", "bedroom")
    ]
    bedrooms = [shape(r["polygon"]) for r in rooms if r.get("kind") == "bedroom"]
    if rooms and not residential:
        return []  # Unknown room use must not become an automatic bedroom.
    doorways = unary_union(
        [
            *[shape(o["polygon"]).buffer(5) for o in c.get("opening_regions", [])],
            *[box(*k["bounds"]) for k in c.get("furniture_keepouts", [])],
        ]
    )

    def access_footprint(target):
        zone, face = approach(target, Body(105, 65, 3))
        cx, cy = zone.centroid.coords[0]
        return affinity.rotate(
            box(cx - 52.5, cy - 35.5, cx + 52.5, cy + 35.5), face, origin=(cx, cy)
        )

    # A later desk must not occupy the space reserved to approach the bed.
    access_spaces = [
        access_footprint(f)
        for f in c["fixtures"]
        if f["id"].split("_")[0] in ("bed", "desk", "kitchen", "toilet", "sink")
    ]
    access_spaces = [p for p in access_spaces if free.covers(p)]
    ex, ey, heading = c["entry"]
    angle = math.radians(heading)
    entry_zone = box(ex - 80, ey - 80, ex + 80, ey + 80).union(
        SPoint(ex + math.cos(angle) * 100, ey + math.sin(angle) * 100).buffer(65)
    )
    x1, y1, x2, y2 = free.bounds
    for i, (fid, label, w, d, side) in enumerate(
        [("bed", "침대", 100, 200, "right"), ("desk", "책상", 100, 60, "bottom")]
    ):
        if fid in {f["id"] for f in c["fixtures"]}:
            continue
        regions = bedrooms if fid == "bed" and bedrooms else residential
        regions = [r.intersection(free) for r in regions] if regions else [free]
        placement = unary_union(regions)
        preferred = c["preferred"][i]
        if not placement.covers(SPoint(*preferred)):
            preferred = (
                list(placement.representative_point().coords[0])
                if not placement.is_empty
                else preferred
            )
        best = None
        candidates = []
        # Also sample a finer neighborhood of the intended room. A coarse
        # 20 cm grid can miss the only valid placement in a narrow bedroom.
        xs = sorted(
            set(range(math.ceil(x1 / 20) * 20, int(x2), 20))
            | set(
                range(
                    max(math.ceil(x1), round(preferred[0]) - 80),
                    min(int(x2), round(preferred[0]) + 81),
                    10,
                )
            )
        )
        ys = sorted(
            set(range(math.ceil(y1 / 20) * 20, int(y2), 20))
            | set(
                range(
                    max(math.ceil(y1), round(preferred[1]) - 80),
                    min(int(y2), round(preferred[1]) + 81),
                    10,
                )
            )
        )
        # Include positions close to the actual boundary, not only the 20cm grid.
        xs = sorted(
            set(xs)
            | {
                v
                for r in regions
                if not r.is_empty
                for half in (w / 2, d / 2)
                for v in (r.bounds[0] + half + 4, r.bounds[2] - half - 4)
            }
        )
        ys = sorted(
            set(ys)
            | {
                v
                for r in regions
                if not r.is_empty
                for half in (w / 2, d / 2)
                for v in (r.bounds[1] + half + 4, r.bounds[3] - half - 4)
            }
        )
        for rotation in (0, 90, 180, 270):
            for x in xs:
                for y in ys:
                    f = Furniture(
                        id=fid,
                        label=label,
                        x=x,
                        y=y,
                        width=w,
                        depth=d,
                        rotation=rotation,
                        side=side,
                    )
                    p = furniture_shape(f)
                    if (
                        not free.covers(p.buffer(2))
                        or not placement.covers(p.buffer(2))
                        or p.intersects(entry_zone)
                        or p.intersects(doorways)
                        or any(p.intersects(a) for a in access_spaces)
                    ):
                        continue
                    zone, face = approach(target_for(f), Body(105, 65, 3))
                    cx, cy = zone.centroid.coords[0]
                    chair = affinity.rotate(
                        box(cx - 52.5, cy - 35.5, cx + 52.5, cy + 35.5),
                        face,
                        origin=(cx, cy),
                    )
                    if not free.covers(chair):
                        continue
                    # Prefer TWO adjacent edges (a corner). The representative
                    # point is only a tie-breaker, never the main placement goal.
                    corner_gaps = []
                    for region in regions:
                        if not region.covers(p.buffer(2)):
                            continue
                        rx1, ry1, rx2, ry2 = region.bounds
                        px1, py1, px2, py2 = p.bounds
                        corner_gaps.append(
                            min(px1 - rx1, rx2 - px2) + min(py1 - ry1, ry2 - py2)
                        )
                    if not corner_gaps:
                        continue
                    score = (
                        min(corner_gaps) * 4
                        + math.dist((x, y), preferred) * 0.05
                        + rotation * 0.01
                    )
                    candidates.append((score, f, p, zone))
        candidates.sort(key=lambda row: row[0])
        if rng and candidates:
            shortlist = candidates[:40]
            rng.shuffle(shortlist)
            candidates = shortlist + candidates[40:]
        # Prefer a proposal whose approach zone remains connected to the entry.
        # This is a cheap necessary test; the actual chair motions are evaluated later.
        seed_start = SPoint(ex + math.cos(angle) * 57.5, ey + math.sin(angle) * 57.5)
        future_points = [
            SPoint(*point)
            for point in c["preferred"][i + 1 :]
            if free.covers(SPoint(*point))
        ]
        prior_zones = [
            approach(target_for(Furniture(**placed)), Body(105, 65, 3))[0]
            for placed in result
        ]
        for score, f, p, zone in candidates[:2000]:
            core = free.difference(p).buffer(-35)
            parts = getattr(core, "geoms", [core])
            component = next((part for part in parts if part.covers(seed_start)), None)
            if (
                component is not None
                and component.intersects(zone)
                and all(component.distance(point) < 40 for point in future_points)
                and all(component.intersects(prior) for prior in prior_zones)
            ):
                best = (score, f, p)
                break
        if best is None and candidates:
            best = candidates[0][:3]
        if best:
            result.append(best[1].model_dump())
            free = free.difference(best[2].buffer(2))
            access_spaces.append(access_footprint(target_for(best[1])))
    return result


def partial_route(planner, reach, zone, status):
    """Display-only checked prefix; never changes a verdict or the motion engine.

    Reconstruct a flood parent chain, not a line to the target. A bounded flood
    does not prove a globally closest stopping point.
    """
    if not len(reach):
        return dict(
            poses=[],
            stop_kind="start_blocked",
            reason="시작 위치에서 이동할 수 없습니다.",
        )
    node = min(
        range(len(reach)), key=lambda i: zone.distance(SPoint(*reach.centers[i]))
    )
    chain = []
    while node >= 0:
        chain.append(node)
        node = int(reach.parents[node])
    chain.reverse()
    states = [
        (float(reach.states[i][0]), float(reach.states[i][1]), int(reach.states[i][2]))
        for i in chain
    ]
    poses = [planner.center(s) for s in states]
    kinds = [planner.primitives[int(reach.primitives[i])].kind for i in chain[1:]]
    check_path_sweeps(planner, poses, kinds)
    x, y, k = states[-1]
    distance = zone.distance(SPoint(*poses[-1][:2]))
    collision_ahead = False
    collision = None
    for j, (dx, dy) in enumerate(planner.ends[k]):
        next_state = (
            x + dx,
            y + dy,
            (k + planner.primitives[j].turn) % planner.config.headings,
        )
        if zone.distance(SPoint(*planner.center(next_state)[:2])) < distance - 1e-5:
            swept = affinity.translate(planner.swept[k][j], x, y)
            if not planner.free.covers(swept):
                collision_ahead = True
                collision = dict(
                    motion=planner.primitives[j].kind.value,
                    region=mapping(swept.difference(planner.free)),
                    next_pose=list(planner.center(next_state)),
                )
                break
    stop_kind = (
        "obstacle" if status == "blocked" and collision_ahead else "search_limit"
    )
    return dict(
        poses=poses,
        stop_point=list(poses[-1][:2]),
        stop_kind=stop_kind,
        collision=collision if stop_kind == "obstacle" else None,
        reason="이 위치에서 목표 쪽 다음 동작이 벽·시설·가구와 겹칩니다. 빨간 겹침 영역을 확인하세요. 문 자체를 장애물로 표시한 것은 아닙니다."
        if stop_kind == "obstacle"
        else "확인된 이동 구간의 끝입니다. 이 지점이 통과 불가능하다고 확정한 것은 아닙니다.",
        search_status=reach.status.value,
        distance_cm=round(
            sum(math.dist(a[:2], b[:2]) for a, b in zip(poses, poses[1:])), 1
        ),
    )


def failure_diagnostic(planner, start, zone, face, code):
    """Explain existing verdicts only; never change search, geometry or status.

    The goal is a CENTER zone, unlike clearance.passage_width's footprint area.
    Disk clearance is a necessary condition, not a measured door width or a
    sufficient rectangular-chair/turning test. Bracket its threshold to 0.5cm.
    """
    body = planner.body
    required = min(body.length_cm, body.moving_width_cm)
    free = planner._raw_free

    def fits_disk(diameter, connected):
        core = free.buffer(-diameter / 2)
        if not connected:
            return core.intersects(zone)
        component = next(
            (
                p
                for p in getattr(core, "geoms", [core])
                if p.covers(SPoint(start.x, start.y))
            ),
            None,
        )
        return component is not None and component.intersects(zone)

    details = []
    diagnostic = dict(
        code=code,
        category="geometry" if code == "clearance" else "calculation",
        missing_fields=[],
        source="derived_from_plan",
        details=details,
    )
    if code == "clearance":
        local = not fits_disk(max(0, required - 1), False)
        connected = not local
        if not fits_disk(0, connected):
            diagnostic.update(
                code="approach_outside_free" if local else "disconnected_geometry",
                title="시설 앞 위치가 막힘" if local else "공간 연결 끊김",
            )
            details.append(
                "지정된 시설 앞 위치가 벽·시설과 겹치거나 빈 공간 밖에 있습니다."
                if local
                else "현재 도면·배치에서 출발점과 시설 앞 빈 공간이 서로 분리돼 있습니다."
            )
        else:
            low, high = 0.0, required
            while high - low > 0.5:
                mid = (low + high) / 2
                if fits_disk(mid, connected):
                    low = mid
                else:
                    high = mid
            diagnostic.update(
                code="approach_clearance" if local else "route_clearance",
                title="시설 앞 여유 공간 부족" if local else "통로 여유 폭 부족",
                required_min_diameter_cm=required,
                available_diameter_interval_cm=[round(low, 2), round(high, 2)],
            )
            details.append(
                f"{'시설 앞' if local else '출발점에서 시설 앞까지 연결되는'} 여유 지름 약 {low:.1f}~{high:.1f}cm / 필요 최소 {required:g}cm."
            )
        details.append(
            "도면의 원형 통과 여유 검사입니다. 특정 문의 실측 폭이나 회전반경을 뜻하지 않습니다."
        )
    else:
        timeout = code == "search_timeout"
        diagnostic["title"] = (
            "계산 시간·탐색량 한도 도달" if timeout else "경로 탐색 미해결"
        )
        details.append(
            f"이동 격자 {planner.config.grid_cm:g}cm·방향 간격 {360 / planner.config.headings:g}°로 전진·후진·회전을 계산했습니다."
        )
        details.append(
            "시간 또는 탐색량 한도에 도달했습니다."
            if timeout
            else "현재 격자·동작 후보에서 탐색을 마쳤지만 시설 앞까지 연결되는 경로를 찾지 못했습니다."
        )
        details.append(
            "입력 항목 누락으로 중단된 것은 아닙니다. 통과 불가나 회전반경 부족으로 확정한 결과도 아닙니다."
        )
        x1, y1, x2, y2 = zone.bounds
        nx = max(1, math.ceil((x2 - x1) / 5))
        ny = max(1, math.ceil((y2 - y1) / 5))
        candidates = [
            (
                x1 + (x2 - x1) * i / nx,
                y1 + (y2 - y1) * j / ny,
                round(face / (360 / planner.config.headings)) % planner.config.headings,
            )
            for i in range(nx + 1)
            for j in range(ny + 1)
        ]
        fitting = sum(planner.fits(p) for p in candidates)
        diagnostic["approach_samples"] = dict(tested=len(candidates), fitting=fitting)
        details.append(
            f"시설 앞 자세 표본 {len(candidates)}개 중 {fitting}개가 벽·시설과 겹치지 않습니다. "
            + (
                "자세가 들어가는 것과 그곳까지 회전하며 이동하는 것은 별도 검사입니다."
                if fitting
                else "접근 면·시설 위치를 원본과 대조할 필요가 있습니다. 표본 검사만으로 전체 불가를 단정하지 않습니다."
            )
        )
    return diagnostic


def bathroom_result(case, body, planner, width_fact=None):
    """Reach the OUTSIDE of the bathroom door; no door-width or indoor-use test."""
    row = dict(
        id="bathroom",
        label="화장실 문 앞",
        status="unknown",
        reason="화장실 문 위치가 확인되지 않았습니다.",
        goal=list(case["entry"][:2]),
        poses=[],
        distance_cm=0,
        heading_change_deg=0,
        evaluation_basis="bathroom_front_motion",
        route_scope="to_bathroom_door",
    )
    access = case.get("bathroom_access") or {}
    segment = access.get("segment_cm")
    side = access.get("approach_side")
    if not segment or side not in ("left", "right", "top", "bottom"):
        row["diagnostic"] = dict(
            code="bathroom_door_missing",
            category="information",
            title="화장실 출입문 위치 미확인",
            missing_fields=["bathroom_door_segment"],
            details=[
                "화장실 내부 시설이나 문 폭이 아닌, 출입문 위치와 바깥쪽 방향이 필요합니다."
            ],
        )
        return row
    if (
        case.get("entry_opening_width_cm", float("inf")) < body.moving_width_cm
        or not planner.fits_start()
    ):
        row.update(status="blocked", reason="현관 폭 또는 시작 자세 공간이 부족합니다.")
        row["diagnostic"] = dict(
            code="entry_blocked",
            category="geometry",
            title="현관 진입 공간 부족",
            missing_fields=[],
            details=[row["reason"]],
        )
        return row
    (x1, y1), (x2, y2) = segment
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    fx1, fy1, fx2, fy2 = planner._raw_free.bounds
    # Whole body stays outside. Heading is free: standing beside a door does
    # not require turning to face it or subsequently fitting through it.
    depth = max(body.length_cm, body.moving_width_cm) / 2 + 25
    if side == "left":
        zone = box(cx - depth, min(y1, y2), cx - 4, max(y1, y2))
        outside = box(fx1, fy1, cx - 4, fy2)
        face = 0
    elif side == "right":
        zone = box(cx + 4, min(y1, y2), cx + depth, max(y1, y2))
        outside = box(cx + 4, fy1, fx2, fy2)
        face = 180
    elif side == "top":
        zone = box(min(x1, x2), cy - depth, max(x1, x2), cy - 4)
        outside = box(fx1, fy1, fx2, cy - 4)
        face = 90
    else:
        zone = box(min(x1, x2), cy + 4, max(x1, x2), cy + depth)
        outside = box(fx1, cy + 4, fx2, fy2)
        face = 270
    landing = planner._raw_free.intersection(outside)
    row.update(goal=list(zone.centroid.coords[0]), door_segment=segment)
    outcome = planner.search(landing, goal_center=zone)
    row["door_route_status"] = outcome.status.value
    if outcome.poses:
        check_path_sweeps(planner, outcome.poses, outcome.kinds)
        row.update(
            status="reachable",
            reason="현관에서 화장실 문 바깥쪽까지 이동하는 경로를 확인했습니다.",
            goal=list(outcome.poses[-1][:2]),
            poses=outcome.poses,
            **motion_stats(outcome),
        )
        row["diagnostic"] = dict(
            code="bathroom_front_pass",
            category="geometry",
            title="화장실 문 앞 도달",
            missing_fields=[],
            details=[
                "이동 중 휠체어 크기와 회전 충돌을 검사했습니다.",
                "화장실 문 통과 폭·내부 진입·변기·세면대 사용은 평가하지 않습니다.",
            ],
        )
    else:
        start = SPoint(*planner.center(planner.start)[:2])
        core = planner._raw_free.buffer(
            -(min(body.length_cm, body.moving_width_cm) / 2 - 0.5)
        )
        component = next(
            (p for p in getattr(core, "geoms", [core]) if p.covers(start)), None
        )
        code = (
            "clearance"
            if component is None or not component.intersects(zone)
            else (
                "search_timeout"
                if outcome.status.value == "timeout"
                else "search_exhausted"
            )
        )
        row["diagnostic"] = failure_diagnostic(
            planner, Point(x=start.x, y=start.y), zone, face, code
        )
        row.update(
            status="blocked" if code == "clearance" else "unknown",
            reason="화장실 문 앞까지의 경로: " + row["diagnostic"]["title"],
        )
        row["diagnostic"]["details"].append(
            "화장실 문 폭이나 내부 활동성을 검사해서 나온 결과가 아닙니다."
        )
    return row


def facility_result(target, c, body, planner, start, component, free):
    zone, face = approach(target, body)
    row = dict(
        id=target["id"],
        label=target["label"],
        goal=list(zone.centroid.coords[0]),
        poses=[],
        distance_cm=0,
        heading_change_deg=0,
    )
    if c.get("entry_opening_width_cm", float("inf")) < body.moving_width_cm:
        row.update(
            status="blocked",
            reason="도면의 현관 통과 폭이 휠체어 폭과 좌우 여유의 합보다 좁습니다.",
        )
        row["diagnostic"] = dict(
            code="entry_width",
            category="geometry",
            title="현관 폭 부족",
            missing_fields=[],
            source="derived_from_plan",
            available_width_cm=c["entry_opening_width_cm"],
            required_width_cm=body.moving_width_cm,
            details=[
                f"도면상 현관 폭 {c['entry_opening_width_cm']:g}cm / 필요 폭 {body.moving_width_cm:g}cm (휠체어 {body.width_cm:g} + 좌우 여유 {2 * body.side_clearance_cm:g})."
            ],
        )
    elif not planner.fits(planner.start):
        row.update(
            status="blocked",
            reason="현재 현관 시작 위치에 휠체어가 들어갈 공간이 없습니다.",
        )
        row["diagnostic"] = dict(
            code="start_footprint",
            category="geometry",
            title="시작 자세 공간 부족",
            missing_fields=[],
            source="derived_from_plan",
            details=[
                f"현관 안쪽 시작 위치에서 길이 {body.length_cm:g}cm × 여유 포함 폭 {body.moving_width_cm:g}cm가 벽·시설·가구와 겹칩니다."
            ],
        )
    elif component is None or not component.intersects(zone):
        row.update(
            status="blocked",
            reason="현재 배치와 휠체어 폭에서 시설 앞까지 연결되는 통로가 없습니다.",
        )
        row["diagnostic"] = failure_diagnostic(planner, start, zone, face, "clearance")
        row["reason"] = (
            row["diagnostic"]["title"] + "으로 현재 조건에서 도달할 수 없습니다."
        )
    else:
        outcome = planner.search(
            free, goal_center=zone, goal_headings=frozenset({round(face / 22.5) % 16})
        )
        if outcome.poses:
            check_path_sweeps(planner, outcome.poses, outcome.kinds)
            row.update(
                status="reachable",
                reason="현재 도면과 배치에서 시설 앞까지 이동 경로를 찾았습니다.",
                poses=outcome.poses,
                **motion_stats(outcome),
            )
            row["goal"] = list(outcome.poses[-1][:2])
        else:
            row.update(
                status="unknown",
                reason="계산 제한 안에 경로를 찾지 못했습니다. 불가능으로 확정하지 않습니다."
                if outcome.status.value == "timeout"
                else "설정한 탐색 간격에서 경로를 찾지 못했습니다. 배치 조정 또는 재확인이 필요합니다.",
            )
            row["diagnostic"] = failure_diagnostic(
                planner,
                start,
                zone,
                face,
                "search_timeout"
                if outcome.status.value == "timeout"
                else "search_exhausted",
            )
            row["reason"] = (
                "필요 입력은 전달됐지만 경로 계산으로 통과 여부를 확정하지 못했습니다."
            )
        row.update(
            search_status=outcome.status.value, elapsed_s=round(outcome.elapsed_s, 3)
        )
    return row


def merge_furniture_approaches(candidates):
    # A timeout on one face cannot erase a proven route on the other; a
    # blocked face plus an unresolved face is still unresolved, not blocked.
    rank = {"reachable": 0, "unknown": 1, "blocked": 2}
    chosen = min(candidates, key=lambda row: (rank[row["status"]], row["distance_cm"]))
    result = dict(chosen)
    result["approaches"] = [
        {
            key: row[key]
            for key in (
                "approach_side",
                "local_approach_side",
                "status",
                "reason",
                "goal",
            )
        }
        for row in candidates
    ]
    if result["approach_policy"] == "either_bed_side":
        name = "옆면 A" if result["local_approach_side"] == "left" else "옆면 B"
        if result["status"] == "reachable":
            result["reason"] = (
                f"침대 양쪽 옆면 중 {name}까지 도달하는 경로를 확인했습니다. 머리·발끝 면은 도달 기준에 포함하지 않습니다."
            )
        else:
            result["reason"] = (
                "침대 양쪽 옆면 모두 현재 조건에서 접근할 수 없습니다."
                if result["status"] == "blocked"
                else "침대 옆면 경로를 아직 확정하지 못했습니다. 미해결 면이 있어 불가능으로 판정하지 않습니다."
            )
            result["diagnostic"] = dict(
                code="bed_sides_blocked"
                if result["status"] == "blocked"
                else "bed_sides_unresolved",
                category="geometry" if result["status"] == "blocked" else "calculation",
                missing_fields=[],
                title="침대 양옆 접근 불가"
                if result["status"] == "blocked"
                else "침대 옆면 경로 판정 보류",
                details=[
                    f"옆면 {'A' if row['local_approach_side'] == 'left' else 'B'}: {row['reason']}"
                    for row in candidates
                ],
            )
    elif result["approach_policy"] == "desk_front" and result["status"] == "reachable":
        result["reason"] = (
            "책상의 표시된 앞면을 향해 도달하는 경로를 확인했습니다. 회전한 앞면을 기준으로 계산합니다."
        )
    return result


def evaluate(request, *, case=None, bathroom_width_fact=None):
    if case is not None:
        c = case
    elif request.analysis_id:
        from .live_analysis import case_for

        c = case_for(request.analysis_id, request.plan_id)
    else:
        c = case if case is not None else get_case(request.plan_id)
    base = shape(c["free"])
    objects = {f["id"]: f for f in c["fixtures"]}
    movable = {f.id: f for f in request.furniture}
    ids = [f.id for f in request.furniture]
    if len(ids) != len(set(ids)) or set(ids) & objects.keys():
        raise HTTPException(422, "가구 ID가 중복됩니다.")
    polygons = []
    for f in request.furniture:
        p = furniture_shape(f)
        if not base.buffer(0.5).covers(p):
            raise HTTPException(422, f"{f.label}: 벽·시설과 겹치거나 집 밖에 있습니다.")
        if any(p.intersection(other).area > 0.5 for other in polygons):
            raise HTTPException(422, "가구끼리 겹칩니다.")
        polygons.append(p)
        objects[f.id] = target_for(f)
    if set(request.targets) - objects.keys() - {"bathroom"}:
        raise HTTPException(422, "선택한 시설이 현재 배치에 없습니다.")
    free = base.difference(unary_union(polygons)).buffer(0)
    body = Body(request.chair.length, request.chair.width, request.chair.clearance, 0)
    ex, ey, heading = c["entry"]
    a = math.radians(heading)
    start = Point(
        x=ex + math.cos(a) * (body.length_cm / 2 + 5),
        y=ey + math.sin(a) * (body.length_cm / 2 + 5),
    )
    config = MotionConfig(grid_cm=10, headings=16, time_limit_s=6, max_expansions=60000)
    planner = MotionPlanner(
        free, body, start, heading, Capabilities(True, True), config
    )
    radius = min(body.length_cm, body.moving_width_cm) / 2 - 0.5
    core = free.buffer(-radius)
    parts = getattr(core, "geoms", [core])
    component = next((p for p in parts if p.covers(SPoint(start.x, start.y))), None)
    rows = []
    for fid in request.targets:
        if fid == "bathroom":
            rows.append(bathroom_result(c, body, planner, bathroom_width_fact))
            continue
        target = objects[fid]
        if fid in movable:
            candidates = []
            for face_target in furniture_targets(movable[fid]):
                candidate = facility_result(
                    face_target, c, body, planner, start, component, free
                )
                candidate.update(
                    approach_side=face_target["side"],
                    local_approach_side=face_target["local_side"],
                    approach_policy=face_target["approach_policy"],
                )
                candidates.append(candidate)
            rows.append(merge_furniture_approaches(candidates))
        else:
            rows.append(
                facility_result(target, c, body, planner, start, component, free)
            )
    # Separate display evidence from successful route poses. Reuse one bounded
    # flood for all failed targets; no successful result is recomputed or replaced.
    pending = [r for r in rows if r["status"] != "reachable" and r["id"] != "bathroom"]
    if (
        pending
        and planner.fits_start()
        and c.get("entry_opening_width_cm", float("inf")) >= body.moving_width_cm
    ):
        preview_planner = MotionPlanner(
            free,
            body,
            start,
            heading,
            Capabilities(True, True),
            replace(config, time_limit_s=2, max_flood_states=18000),
            planner.clearance,
        )
        reach = preview_planner.flood()
        for row in pending:
            zone, _ = approach(
                dict(
                    objects[row["id"]],
                    side=row.get("approach_side", objects[row["id"]]["side"]),
                ),
                body,
            )
            row["preview"] = partial_route(preview_planner, reach, zone, row["status"])
    return dict(
        plan_id=c["id"],
        analysis_id=c.get("analysis_id"),
        spatial_hash=c.get("spatial_hash"),
        calculation_version="furniture-approaches-v2",
        input_hash=hashlib.sha256(request.model_dump_json().encode()).hexdigest(),
        start=[start.x, start.y, heading],
        results=rows,
        reachable=sum(r["status"] == "reachable" for r in rows),
        total=len(rows),
        scope="방문 전 후보 비교: 고정 배치 시설과 화장실 문 바깥쪽까지 이동",
        assumptions=[
            "전진·후진·제자리 회전 허용",
            "문 열린 상태, 문턱·시설 높이 제외",
            "현관 안쪽 시작",
            "화장실 문 폭·내부 진입·변기·세면대 사용은 제외",
            "도면 치수 기반 추정 공간; 현장 적합성 인증 아님",
        ],
    )


app = FastAPI(
    title="MoveHouse 정해진 도면 활동성 시연",
    description="로컬 전용 도면·배치 시연 API. 계정·실제 매물 저장과 분리하며 기존 고정 자료 계산과 실제 AI 도면 분석을 구분합니다. AI 시작 API는 로컬 전용이며 Gemini 사용량이 발생합니다.",
)


@app.get(
    "/activity-api/plans",
    summary="지원 도면 목록",
    description="인증 없이 사전 준비한 LH 도면과 초기 가구 배치를 반환합니다. 원본 출처와 추정 공간임을 함께 제공합니다.",
)
def plans(
    include_layout: bool = Query(
        True,
        description="가구 제안 포함 여부. 선택 목록에서는 false로 가구 탐색을 생략합니다.",
    ),
):
    return [
        dict(c, initial_furniture=initial_layout(c["id"]) if include_layout else [])
        for c in catalog().values()
        if c.get("active", True)
    ]


@app.get(
    "/activity-api/plans/{plan_id}/image",
    summary="등록 도면 이미지",
    description="저장된 중개인 업로드 이미지를 우선 제공하고, 업로드가 없으면 공개 원본 PDF 크롭을 제공합니다. 임의 파일 경로는 받지 않으며 미지원 ID는 404입니다.",
)
def plan_image(
    plan_id: str = Path(pattern=r"^[a-z0-9_-]{1,64}$", description="등록 도면 ID"),
):
    from .broker_store import listing, image_bytes
    from fastapi.responses import Response

    if plan_id not in catalog() and not listing(plan_id):
        raise HTTPException(404, "등록 도면이 없어요.")
    raw = image_bytes(plan_id)
    if not raw:
        raise HTTPException(404, "등록 이미지가 없어요.")
    return Response(raw, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post(
    "/activity-api/identify",
    summary="지원 파일 확인",
    description="브라우저에서 계산한 SHA-256으로 준비된 PDF 또는 PNG와 같은 파일인지 확인합니다. 이미지 추론이 아니며 미지원 파일에는 빈 목록을 반환합니다.",
)
def identify(request: Identify):
    return {
        "plan_ids": [
            c["id"]
            for c in catalog().values()
            if c.get("active", True)
            and request.sha256 in (c["source_sha256"], c["image_sha256"])
        ]
    }


@app.post(
    "/activity-api/evaluate",
    response_model=EvaluationResponse,
    response_model_exclude_unset=True,
    summary="확정 배치의 시설별 경로 계산",
    description="인증 없는 로컬 시연. 사용자 규격·가구 최대 12개·고정 침대와 책상을 포함한 대상 최대 16곳을 받아 현관 안쪽에서 각 시설 앞까지 회전·후진 포함 경로를 계산합니다. 책상은 회전한 앞면, 침대는 머리·발끝을 제외한 회전한 양옆 중 한 면 도달로 판정합니다. 가구 결과의 approach_policy는 판정 기준, approach_side/local_approach_side는 표시 경로의 도면/회전 전 접근 면, approaches는 각 면의 판정·이유·도착점입니다. calculation_version은 판정 규칙 버전입니다. 한 면이 미해결이고 다른 면도 도달하지 못했다면 확인 필요입니다. analysis_id가 있으면 이번 AI 추출 공간만 사용하고 AI를 다시 호출하지 않습니다. 만료된 분석은410, 미완료·다른 도면은409입니다. ID 생략은 기존 고정 자료 계산과 호환됩니다. 겹친 가구나 잘못된 시설은422, 미지원 도면은404입니다. 탐색 미발견은 확인 필요로 구분합니다.",
)
def calculate(request: Evaluate):
    return evaluate(request)
