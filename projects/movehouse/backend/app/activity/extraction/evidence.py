"""Fixed-LH evidence pipeline. No catalog geometry, provider calls or GT imports.

All intermediate geometry is in rendered-image pixels, x right/y down.
Model boxes are explicitly y1,x1,y2,x2 in 0..1000; only this adapter converts them.
Unknown scale/entrance/semantics never become a route-ready case.
"""

from dataclasses import dataclass
import hashlib
import json
import math
import re
from statistics import median
from typing import Literal
import cv2
import numpy as np
from pydantic import Field, model_validator
from shapely import Polygon, Point, LineString, box, unary_union, affinity
from shapely.geometry import mapping, shape
from ..calculator import Model
from .vision import analyze_floorplan, decode
from .walls import wall_obstacles
from .dimensions import read_dimensions, calibrate

VERSION = "lh-evidence-1"


class Located(Model):
    label: str = Field(max_length=80)
    box_yxyx: list[float] = Field(
        min_length=4,
        max_length=4,
        description="[ymin,xmin,ymax,xmax], original full image normalized 0..1000",
    )

    @model_validator(mode="after")
    def bounds(self):
        y1, x1, y2, x2 = self.box_yxyx
        if not (0 <= x1 < x2 <= 1000 and 0 <= y1 < y2 <= 1000):
            raise ValueError("invalid_yxyx_box")
        return self


class Facility(Located):
    kind: Literal["kitchen", "toilet", "sink", "bed", "desk", "cabinet", "other"]
    side: Literal["left", "right", "top", "bottom"] | None = None
    unit_scope: Literal["inside", "outside", "unknown"] = "unknown"


class LabelDimension(Located):
    unit: Literal["mm", "cm", "m"] | None = None


class OpeningLabel(Model):
    candidate_id: str = Field(max_length=40)
    kind: Literal[
        "entrance",
        "door",
        "passage",
        "window",
        "exterior_exit",
        "not_opening",
        "unknown",
    ]


class RoomLabel(Model):
    candidate_id: str = Field(max_length=40)
    kind: Literal[
        "living",
        "bedroom",
        "bathroom",
        "kitchen",
        "entry",
        "balcony",
        "storage",
        "outside",
        "unknown",
    ]


class Semantics(Model):
    facilities: list[Facility] = Field(default_factory=list, max_length=30)
    dimensions: list[LabelDimension] = Field(default_factory=list, max_length=40)
    openings: list[OpeningLabel] = Field(default_factory=list, max_length=60)
    rooms: list[RoomLabel] = Field(default_factory=list, max_length=50)
    limitations: list[str] = Field(default_factory=list, max_length=12)


class EvidenceCorrection(Model):
    collection: Literal["facilities", "dimensions", "openings", "rooms"]
    index: int = Field(
        ge=0, le=59, description="현재 추출 목록 인덱스. 길이와 같으면 누락 항목 추가"
    )
    value: dict = Field(
        description="해당 항목 전체 값. 같은 정규화 yxyx 규격; 계산된 공간 JSON 입력 금지"
    )
    evidence: str = Field(
        min_length=1, max_length=500, description="원본 대조·등록자 확인 근거"
    )

    @model_validator(mode="after")
    def validate_value(self):
        cls = {
            "facilities": Facility,
            "dimensions": LabelDimension,
            "openings": OpeningLabel,
            "rooms": RoomLabel,
        }[self.collection]
        self.value = cls.model_validate(self.value).model_dump()
        if not self.evidence.strip():
            raise ValueError("correction_evidence_required")
        return self


def correct_semantics(original, corrections, *, source="broker_reported"):
    from copy import deepcopy

    if source not in ("broker_reported", "agent_visual_review", "ai_visual_review"):
        raise ValueError("invalid_correction_source")
    changed = deepcopy(original)
    history = []
    for correction in corrections:
        c = EvidenceCorrection.model_validate(correction)
        rows = changed[c.collection]
        if c.index > len(rows):
            raise ValueError("correction_index_not_found")
        previous = rows[c.index] if c.index < len(rows) else None
        if (
            previous
            and c.collection in ("openings", "rooms")
            and previous["candidate_id"] != c.value["candidate_id"]
        ):
            raise ValueError("correction_candidate_id_changed")
        if previous is None:
            rows.append(c.value)
        else:
            rows[c.index] = c.value
        history.append(
            {
                "collection": c.collection,
                "index": c.index,
                "previous": previous,
                "value": c.value,
                "evidence": c.evidence,
                "source": source,
            }
        )
    return Semantics.model_validate(changed), history


@dataclass(frozen=True)
class Frame:
    width: int
    height: int
    origin_x: float = 0
    origin_y: float = 0
    pixels_per_unit: float = 1

    def point(self, x, y):
        return [
            (x - self.origin_x) * self.pixels_per_unit,
            (y - self.origin_y) * self.pixels_per_unit,
        ]

    def source_point(self, x, y):
        return [
            x / self.pixels_per_unit + self.origin_x,
            y / self.pixels_per_unit + self.origin_y,
        ]

    def box_yxyx(self, b):
        y1, x1, y2, x2 = b
        if not (0 <= x1 < x2 <= 1000 and 0 <= y1 < y2 <= 1000):
            raise ValueError("invalid_yxyx_box")
        return [
            x1 * self.width / 1000,
            y1 * self.height / 1000,
            x2 * self.width / 1000,
            y2 * self.height / 1000,
        ]


def _polygon_mask(mask):
    contours, h = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    polygons = []
    if h is None:
        return Polygon()
    for i, c in enumerate(contours):
        if h[0, i, 3] != -1 or len(c) < 3:
            continue
        holes = []
        child = h[0, i, 2]
        while child != -1:
            if len(contours[child]) >= 3:
                holes.append(contours[child].reshape(-1, 2))
            child = h[0, child, 0]
        p = Polygon(c.reshape(-1, 2), holes)
        if p.is_valid and p.area > 4:
            polygons.append(p)
    return unary_union(polygons)


def structure(raw):
    """Reuse existing LH dark-wall and opening utilities, keep their uncertainties."""
    image = decode(raw, colour=True)
    h, w = image.shape[:2]
    v = analyze_floorplan(raw)
    t = v.wall_px
    resolution_factor = max(0.4, min(1.5, max(w, h) / 1640))
    kernel = max(3, round(7 * resolution_factor))
    kernel += 1 - kernel % 2
    wall_settings = {
        "kernel_px": kernel,
        "min_span_px": round(70 * resolution_factor),
        "min_area_px": round(400 * resolution_factor**2),
    }
    walls, mask = wall_obstacles(image, box(0, 0, w, h), 1, **wall_settings)
    # LH brochure orange dashed annotations can occlude a few wall pixels. Close
    # only short axial breaks, far below detected doorway length. Record this
    # derived operation; never call those filled pixels measured wall evidence.
    close_size = max(3, min(15, round(0.8 * t)))
    horizontal = cv2.morphologyEx(
        mask, cv2.MORPH_CLOSE, np.ones((1, close_size), np.uint8)
    )
    vertical = cv2.morphologyEx(
        mask, cv2.MORPH_CLOSE, np.ones((close_size, 1), np.uint8)
    )
    closed_breaks = cv2.bitwise_or(horizontal, vertical)
    wall_settings["short_break_close_px"] = close_size
    wall_settings["derived_filled_pixels"] = int(
        np.count_nonzero(closed_breaks) - np.count_nonzero(mask)
    )
    mask = closed_breaks
    walls = _polygon_mask(mask)
    openings = []
    for n, d in enumerate([*v.doors, *v.windows]):
        segment = LineString([d.start, d.end])
        region = segment.buffer(max(2, t / 2), cap_style=2)
        openings.append(
            {
                "id": "opening_" + str(n + 1),
                "start": list(d.start),
                "end": list(d.end),
                "axis": d.axis,
                "room_ids": ["room_" + str(r) if r else "outside" for r in d.rooms],
                "symbol": d.symbol,
                "detector_kind": "window" if n >= len(v.doors) else "door",
                "polygon": mapping(region),
                "provenance": "image_processing",
                "status": "candidate",
            }
        )
    # Existing vision merges a plain gap into one room; in LH26A this hides the
    # bathroom opening. Recover short gaps from actual stroke ends to the next
    # dark stroke (including a perpendicular wall), not from semantic guesses.
    for axis in ("h", "v"):
        k = max(7, round(3 * t))
        kernel = np.ones((1, k) if axis == "h" else (k, 1), np.uint8)
        line_mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        _, _, stats, _ = cv2.connectedComponentsWithStats(line_mask)
        for x, y, ww, hh, area in stats[1:]:
            ends = (
                [(x, y + hh / 2, -1), (x + ww - 1, y + hh / 2, 1)]
                if axis == "h"
                else [(x + ww / 2, y, -1), (x + ww / 2, y + hh - 1, 1)]
            )
            for sx, sy, direction in ends:
                entered = False
                begin = None
                finish = None
                for distance in range(1, round(min(8 * t, 0.25 * min(w, h)))):
                    px = round(sx + direction * distance) if axis == "h" else round(sx)
                    py = round(sy) if axis == "h" else round(sy + direction * distance)
                    if not (0 <= px < w and 0 <= py < h):
                        break
                    if not mask[py, px]:
                        if not entered:
                            begin = (px, py)
                            entered = True
                    elif entered:
                        finish = (px, py)
                        break
                if finish is None or math.dist(begin, finish) < 1.5 * t:
                    continue
                a, b = sorted(
                    [begin, finish], key=lambda p: p[0] if axis == "h" else p[1]
                )
                segment = LineString([a, b])
                mid = segment.interpolate(0.5, normalized=True)
                if any(
                    segment.buffer(t / 2).intersection(shape(o["polygon"])).area
                    > 0.45 * segment.buffer(t / 2).area
                    for o in openings
                ):
                    continue
                if len(openings) >= 55:
                    break
                openings.append(
                    {
                        "id": "opening_" + str(len(openings) + 1),
                        "start": list(a),
                        "end": list(b),
                        "axis": axis,
                        "room_ids": ["unknown", "unknown"],
                        "symbol": "unresolved",
                        "detector_kind": "gap",
                        "polygon": mapping(segment.buffer(t / 2, cap_style=2)),
                        "provenance": "image_processing_stroke_end_gap",
                        "status": "candidate",
                    }
                )
    # Seal *detected* gaps only to trace closed building boundaries. This mask is
    # never used as wall occupancy: door gaps remain free in the actual wall mask.
    closed = mask.copy()
    for o in openings:
        cv2.line(
            closed,
            tuple(map(round, o["start"])),
            tuple(map(round, o["end"])),
            255,
            max(3, round(t)),
        )
    # Candidate strokes can miss a wall endpoint by a few pixels, especially
    # under brochure annotations. Close short seams AFTER drawing candidates as
    # well. This is only the contour mask, never actual wall occupancy.
    face_closed = closed.copy()
    closed = cv2.bitwise_or(
        cv2.morphologyEx(closed, cv2.MORPH_CLOSE, np.ones((1, close_size), np.uint8)),
        cv2.morphologyEx(closed, cv2.MORPH_CLOSE, np.ones((close_size, 1), np.uint8)),
    )
    wall_settings["contour_seam_close_px"] = close_size
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    valid = [c for c in contours if cv2.contourArea(c) > 0.04 * w * h]
    floor = Polygon()
    if valid:
        # The selected single-dwelling image is a documented fixed-set input.
        contour = max(valid, key=cv2.contourArea)
        candidate = Polygon(contour.reshape(-1, 2))
        if candidate.is_valid:
            floor = candidate
    # Recompute faces after sealing candidate gaps, retaining actual wall faces.
    # These are room candidates until semantic labels distinguish closets etc.
    available = (face_closed == 0).astype(np.uint8)
    count, face_labels, stats, _ = cv2.connectedComponentsWithStats(
        available, connectivity=4
    )
    rooms = []
    face_ids = {}
    for label, (x, y, ww, hh, area) in enumerate(stats[1:], 1):
        if x == 0 or y == 0 or x + ww == w or y + hh == h or area < max(100, 4 * t * t):
            continue
        p = _polygon_mask((face_labels == label).astype(np.uint8) * 255)
        if p.is_empty or p.geom_type != "Polygon":
            continue
        rid = "room_" + str(len(rooms) + 1)
        face_ids[label] = rid
        rooms.append(
            {
                "id": rid,
                "polygon": mapping(p),
                "kind": "unknown",
                "provenance": "image_processing",
                "status": "candidate",
            }
        )
    # Keep existing IDs/regions stable for saved semantic evidence; append only
    # newly enclosed faces. No existing response is relabelled to another room.
    count, repaired_labels, stats, _ = cv2.connectedComponentsWithStats(
        (closed == 0).astype(np.uint8), connectivity=4
    )
    added_rooms = []
    for label, (x, y, ww, hh, area) in enumerate(stats[1:], 1):
        if x == 0 or y == 0 or x + ww == w or y + hh == h or area < max(100, 4 * t * t):
            continue
        p = _polygon_mask((repaired_labels == label).astype(np.uint8) * 255)
        if (
            p.is_empty
            or p.geom_type != "Polygon"
            or any(
                p.intersection(shape(r["polygon"])).area > 0.5 * p.area for r in rooms
            )
        ):
            continue
        row = {
            "id": "room_" + str(len(rooms) + 1),
            "polygon": mapping(p),
            "kind": "unknown",
            "provenance": "image_processing_contour_seam_closure",
            "status": "candidate",
        }
        rooms.append(row)
        added_rooms.append(row)
    for o in openings:
        mid = LineString([o["start"], o["end"]]).interpolate(0.5, normalized=True)
        directions = [(0, -1), (0, 1)] if o["axis"] == "h" else [(-1, 0), (1, 0)]
        sides = []
        for dx, dy in directions:
            hits = []
            for depth in (t, 1.5 * t, 2 * t):
                px, py = round(mid.x + dx * depth), round(mid.y + dy * depth)
                if 0 <= px < w and 0 <= py < h:
                    if int(face_labels[py, px]) in face_ids:
                        hits.append(face_ids[int(face_labels[py, px])])
                    else:
                        hits.extend(
                            r["id"]
                            for r in added_rooms
                            if shape(r["polygon"]).covers(Point(px, py))
                        )
            sides.append(hits[0] if hits else "outside")
        o["room_ids"] = sides
    issues = []
    fraction = walls.intersection(floor).area / floor.area if floor.area else None
    if floor.is_empty:
        issues.append(
            {
                "code": "floor_unresolved",
                "message": "세대 외곽이 닫히지 않았습니다. 외곽/개구부를 확인해주세요.",
            }
        )
    elif fraction > 0.55:
        issues.append(
            {
                "code": "wall_dominates_floor",
                "message": "벽 후보가 바닥 대부분을 덮습니다. 벽/바닥 구분을 확인해주세요.",
            }
        )
    return {
        "width": w,
        "height": h,
        "wall_thickness_px": t,
        "floor": mapping(floor),
        "walls": mapping(walls.intersection(floor) if floor.area else walls),
        "rooms": rooms,
        "openings": openings,
        "wall_fraction": fraction,
        "issues": issues,
        "notes": v.notes,
        "wall_settings": wall_settings,
        "provenance": {
            "floor": "image_processing_closed_contours",
            "walls": "image_processing_dark_thick_strokes",
            "wall_thickness": "estimated_from_image",
            "room_connectivity": "candidate_not_confirmed",
        },
    }


def tick_segments(image):
    """Short perpendicular raster ticks. No dimension numbers/GT supplied."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    ink = (gray < 135).astype(np.uint8) * 255
    h, w = gray.shape
    unit = max(h, w) / 500
    segments = []
    for vertical in (True, False):
        k = max(5, round(unit * 3))
        mask = cv2.morphologyEx(
            ink, cv2.MORPH_OPEN, np.ones((k, 1) if vertical else (1, k), np.uint8)
        )
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        for x, y, ww, hh, area in stats[1:]:
            length, thick = (hh, ww) if vertical else (ww, hh)
            # Brochure end ticks can have bold arrow-head-like caps; do not
            # discard their wider connected component as if it were text.
            if (
                2 * unit <= length <= 18 * unit
                and thick <= max(3, math.ceil(unit * 3) + 1)
                and length >= 2 * thick
                and area / (ww * hh) > 0.35
            ):
                segments.append(
                    (
                        [(x + ww / 2) / unit, y / unit],
                        [(x + ww / 2) / unit, (y + hh) / unit],
                    )
                    if vertical
                    else (
                        [x / unit, (y + hh / 2) / unit],
                        [(x + ww) / unit, (y + hh / 2) / unit],
                    )
                )
    return segments, unit


def dimensions(
    raw, frame, semantic, *, pdf_words=(), pdf_segments=(), document_unit=None
):
    """Associate located numbers with observed ticks, then require 2-axis agreement.

    An AI label is still an inference. Geometric validation is not an OCR truth claim.
    read_dimensions works in its own roughly PDF-point-sized frame, hence adapter.
    """
    image = decode(raw, colour=True)
    segments, unit = tick_segments(image)
    words = []
    origins = {}
    if document_unit == "mm":
        for word in pdf_words:
            words.append([*(float(p) / unit for p in word[:4]), word[4]])
            origins[(word[4], tuple(round(p, 3) for p in word[:4]))] = "pdf_text"
    for d in semantic.dimensions:
        if (
            d.unit != "mm" and not (d.unit is None and document_unit == "mm")
        ) or not re.fullmatch(r"\d{3,5}", d.label.replace(",", "")):
            continue
        bounds = frame.box_yxyx(d.box_yxyx)
        # Prefer PDF text in the same region rather than duplicate its evidence.
        if any(box(*bounds).intersects(box(*word[:4])) for word in pdf_words):
            continue
        words.append([*(p / unit for p in bounds), d.label.replace(",", "")])
    segments += [
        ([p / unit for p in a], [p / unit for p in b]) for a, b in pdf_segments
    ]
    # Stroke detection also finds the straight stems of digits. Suppress ticks
    # overlapping ANY recognized number, not only the number being associated.
    # This fixes 16A where stems from neighboring labels were selected as ticks.
    text_regions = [
        box(*word[:4]).buffer(
            max(1.5, min(word[2] - word[0], word[3] - word[1]) * 0.5), join_style=2
        )
        for word in words
    ]
    segments = [
        (a, b)
        for a, b in segments
        if not any(region.intersects(LineString([a, b])) for region in text_regions)
    ]
    found = read_dimensions(words, segments, unit="mm")
    chain = []
    for d in found:
        bounds = [v * unit for v in d.text_box_pt]
        origin = origins.get(
            (d.text, tuple(round(p, 3) for p in bounds)), "ai_inference"
        )
        chain.append(
            {
                "text": d.text,
                "unit": "mm",
                "value": int(d.text),
                "label_box": bounds,
                "start": [p * unit for p in d.start_pt],
                "end": [p * unit for p in d.end_pt],
                "axis": d.axis,
                "pixel_length": math.dist(d.start_pt, d.end_pt) * unit,
                "cm_per_px": d.cm_per_pt / unit,
                "text_provenance": origin,
                "endpoints_provenance": "image_or_pdf_ticks",
                "status": "candidate",
            }
        )
    scale = None
    issue = None
    try:
        result = calibrate(found, max_deviation=0.04, min_count=3)
        scale = result["cm_per_pt"] / unit
        for row in chain:
            row["status"] = (
                "accepted"
                if abs(row["cm_per_px"] / scale - 1) <= 0.04
                else "rejected_scale_outlier"
            )
    except ValueError as error:
        issue = str(error)
    output = {
        "cm_per_px": scale,
        "provenance": "estimated" if scale else "unknown",
        "associations": chain,
        "recognized_labels": len(words),
        "issue": issue,
        "accuracy_verified": False,
    }
    if document_unit == "mm" and any(d.unit is None for d in semantic.dimensions):
        output["unit_assumption"] = "declared_LH_document_mm; not_model_recognized_unit"
    return output


def semantic_context(s):
    return {
        "image_size": [s["width"], s["height"]],
        "openings": [{k: o[k] for k in ("id", "start", "end")} for o in s["openings"]],
        "rooms": [
            {"id": r["id"], "bounds": list(shape(r["polygon"]).bounds)}
            for r in s["rooms"]
        ],
    }


def candidate_guide(raw, s):
    """Rendered detector IDs, never reference coordinates; same pixel frame."""
    image = decode(raw, colour=True)
    for room in s["rooms"]:
        g = shape(room["polygon"])
        point = g.representative_point()
        cv2.polylines(
            image, [np.asarray(g.exterior.coords, np.int32)], True, (180, 120, 0), 1
        )
        x, y = round(point.x), round(point.y)
        tag = "R" + room["id"].split("_")[-1]
        cv2.putText(
            image, tag, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 3
        )
        cv2.putText(image, tag, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (160, 50, 0), 1)
    for o in s["openings"]:
        a = tuple(map(round, o["start"]))
        b = tuple(map(round, o["end"]))
        x, y = round((a[0] + b[0]) / 2), round((a[1] + b[1]) / 2)
        cv2.line(image, a, b, (0, 0, 230), 2)
        cv2.circle(image, (x, y), 4, (0, 0, 230), -1)
        tag = "O" + o["id"].split("_")[-1]
        cv2.putText(
            image,
            tag,
            (x + 5, y - 5),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            3,
        )
        cv2.putText(
            image, tag, (x + 5, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 230), 1
        )
    return cv2.imencode(".png", image)[1].tobytes()


def opening_details(raw, s):
    """Deterministic original-image crops around detected gaps, with stable IDs.

    This is a classification aid only. No coordinates are read back from the
    contact sheet; all geometry stays in the original image frame.
    """
    image = decode(raw, colour=True)
    h, w = image.shape[:2]
    count = len(s["openings"])
    cols = 4
    cw, ch = 280, 250
    sheet = np.full((max(1, math.ceil(count / cols)) * ch, cols * cw, 3), 255, np.uint8)
    for i, o in enumerate(s["openings"]):
        a, b = np.asarray(o["start"]), np.asarray(o["end"])
        mid = (a + b) / 2
        radius = max(55, s["wall_thickness_px"] * 5, math.dist(a, b) * 0.7)
        x1, y1 = max(0, int(mid[0] - radius)), max(0, int(mid[1] - radius))
        x2, y2 = min(w, math.ceil(mid[0] + radius)), min(h, math.ceil(mid[1] + radius))
        crop = image[y1:y2, x1:x2].copy()
        # Mark endpoints rather than cover the small swing/rail symbol.
        for point in (a, b):
            cv2.circle(
                crop, tuple(np.rint(point - [x1, y1]).astype(int)), 3, (0, 0, 255), 1
            )
        factor = min((cw - 12) / crop.shape[1], (ch - 35) / crop.shape[0])
        crop = cv2.resize(
            crop, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC
        )
        x, y = (i % cols) * cw + 6, (i // cols) * ch + 30
        sheet[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
        cv2.putText(
            sheet,
            "O" + o["id"].split("_")[-1],
            (x, y - 9),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (0, 0, 180),
            2,
        )
    return cv2.imencode(".png", sheet)[1].tobytes()


def extract(
    raw,
    semantic=None,
    *,
    source=None,
    pdf_words=(),
    pdf_segments=(),
    document_unit=None,
    semantic_provenance="ai_inference",
    correction_history=(),
    evaluation_scope="full",
):
    """Pure extraction: only pixels, located semantics and document metadata enter.

    Partial output is deliberately retained for corrections. No catalog fallback.
    """
    if evaluation_scope not in ("full", "previsit_non_bathroom"):
        raise ValueError("invalid_evaluation_scope")
    semantic = Semantics.model_validate(semantic or {})
    s = structure(raw)
    frame = Frame(s["width"], s["height"])
    scale = dimensions(
        raw,
        frame,
        semantic,
        pdf_words=pdf_words,
        pdf_segments=pdf_segments,
        document_unit=document_unit,
    )
    issues = list(s["issues"])
    floor = shape(s["floor"])
    walls = shape(s["walls"])
    if scale["cm_per_px"] is None:
        issues.append(
            {
                "code": "scale_unknown",
                "message": "숫자와 치수선 양 끝을 확인해주세요. 서로 일치하는 가로·세로 치수 근거가 필요합니다.",
            }
        )
    labels = {o.candidate_id: o.kind for o in semantic.openings}
    room_labels = {r.candidate_id: r.kind for r in semantic.rooms}
    if len(labels) != len(semantic.openings) or len(room_labels) != len(semantic.rooms):
        issues.append(
            {
                "code": "duplicate_semantic_id",
                "message": "동일 대상에 서로 다른 분류가 있습니다.",
            }
        )
    known = {o["id"] for o in s["openings"]} | {r["id"] for r in s["rooms"]}
    if (set(labels) | set(room_labels)) - known:
        issues.append(
            {
                "code": "unknown_candidate_id",
                "message": "영상에서 검출하지 않은 후보 ID가 반환됐습니다.",
            }
        )
    for room in s["rooms"]:
        room["kind"] = room_labels.get(room["id"], "unknown")
    # The first contour closes ALL proposals to make IDs. Rebuild its boundary
    # using classified openings only: a false gap across exterior air must not
    # become an invented room (observed on the selected 74B source).
    if labels and all(
        o["id"] in labels and labels[o["id"]] != "unknown" for o in s["openings"]
    ):
        mask = np.zeros((frame.height, frame.width), np.uint8)
        for poly in getattr(walls, "geoms", [walls]):
            if poly.geom_type != "Polygon":
                continue
            cv2.fillPoly(mask, [np.asarray(poly.exterior.coords, np.int32)], 255)
            for hole in poly.interiors:
                cv2.fillPoly(mask, [np.asarray(hole.coords, np.int32)], 0)
        for o in s["openings"]:
            if labels[o["id"]] == "not_opening":
                continue
            cv2.line(
                mask,
                tuple(map(round, o["start"])),
                tuple(map(round, o["end"])),
                255,
                max(3, round(s["wall_thickness_px"])),
            )
        seam = s["wall_settings"]["contour_seam_close_px"]
        mask = cv2.bitwise_or(
            cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, seam), np.uint8)),
            cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((seam, 1), np.uint8)),
        )
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if contours:
            boundary = Polygon(max(contours, key=cv2.contourArea).reshape(-1, 2))
            if boundary.is_valid and boundary.area > 0.04 * frame.width * frame.height:
                floor = boundary
                s["floor"] = mapping(floor)
                s["provenance"]["floor"] = "image_contours_with_classified_openings"
                s["wall_fraction"] = walls.intersection(floor).area / floor.area
                for room in s["rooms"]:
                    if not floor.buffer(2).covers(shape(room["polygon"])):
                        room["outside_final_boundary"] = True
                for o in s["openings"]:
                    o["room_ids"] = [
                        "outside"
                        if any(
                            r["id"] == rid and r.get("outside_final_boundary")
                            for r in s["rooms"]
                        )
                        else rid
                        for rid in o["room_ids"]
                    ]
    actual = []
    windows = []
    entry = None
    entry_width = None
    for o in s["openings"]:
        o["kind"] = labels.get(o["id"], "unknown")
        o["classification_provenance"] = (
            semantic_provenance if o["id"] in labels else "unknown"
        )
        if (
            evaluation_scope == "previsit_non_bathroom"
            and o["kind"] in ("door", "passage")
            and "outside" in o["room_ids"]
        ):
            # A thin detector-created face can be omitted from room candidates.
            # Extend the probe only through observed free pixels INSIDE the floor;
            # never reinterpret a ray crossing a real wall as a room connection.
            mid = LineString([o["start"], o["end"]]).interpolate(0.5, normalized=True)
            directions = [(0, -1), (0, 1)] if o["axis"] == "h" else [(-1, 0), (1, 0)]
            for index, (dx, dy) in enumerate(directions):
                if o["room_ids"][index] != "outside":
                    continue
                for multiple in (2.5, 3, 3.5, 4):
                    point = Point(
                        mid.x + dx * s["wall_thickness_px"] * multiple,
                        mid.y + dy * s["wall_thickness_px"] * multiple,
                    )
                    ray = LineString([mid, point]).difference(shape(o["polygon"]))
                    if not floor.covers(point) or ray.intersection(walls).length > 1:
                        break
                    hits = [
                        r["id"]
                        for r in s["rooms"]
                        if not r.get("outside_final_boundary")
                        and shape(r["polygon"]).covers(point)
                    ]
                    if len(hits) == 1:
                        o.setdefault("previous_room_ids", list(o["room_ids"]))
                        o["room_ids"][index] = hits[0]
                        o["connection_provenance"] = "image_free_ray_extended_probe"
                        break
        for c in correction_history:
            if (
                c["collection"] == "openings"
                and c["value"].get("candidate_id") == o["id"]
            ):
                o["classification_provenance"] = c["source"]
        if o["kind"] in ("window", "exterior_exit"):
            windows.append(o)
        if o["kind"] not in ("entrance", "door", "passage"):
            continue
        p = shape(o["polygon"])
        mid = LineString([o["start"], o["end"]]).interpolate(0.5, normalized=True)
        if not floor.buffer(s["wall_thickness_px"]).covers(mid):
            issues.append(
                {
                    "code": "opening_outside_floor",
                    "target_id": o["id"],
                    "message": "문 후보가 세대 외곽과 연결되지 않습니다.",
                }
            )
            continue
        if o["kind"] == "entrance":
            if entry is not None:
                issues.append(
                    {
                        "code": "multiple_entrances",
                        "message": "현관 후보를 하나로 확인해주세요.",
                    }
                )
                continue
            if room_labels and not any(
                room_labels.get(rid) == "entry" for rid in o["room_ids"]
            ):
                issues.append(
                    {
                        "code": "entrance_room_conflict",
                        "target_id": o["id"],
                        "message": "현관 후보가 현관으로 분류된 공간과 연결되지 않습니다.",
                    }
                )
                continue
            sides = [90, 270] if o["axis"] == "h" else [0, 180]
            depth = s["wall_thickness_px"] * 2
            inward = [
                a
                for a in sides
                if floor.contains(
                    Point(
                        mid.x + math.cos(math.radians(a)) * depth,
                        mid.y + math.sin(math.radians(a)) * depth,
                    )
                )
            ]
            if len(inward) != 1:
                issues.append(
                    {
                        "code": "entrance_direction_unknown",
                        "target_id": o["id"],
                        "message": "현관 안쪽 방향을 확인해주세요.",
                    }
                )
                continue
            entry = [mid.x, mid.y, inward[0]]
            entry_width = math.dist(o["start"], o["end"])
        elif "outside" in o["room_ids"] or o["room_ids"][0] == o["room_ids"][1]:
            issues.append(
                {
                    "code": "door_connectivity_unresolved",
                    "target_id": o["id"],
                    "message": "실내 문 양쪽의 방 연결을 확인해주세요.",
                }
            )
        o["status"] = "associated"
        actual.append(o)
    if entry is None:
        issues.append(
            {
                "code": "entrance_unknown",
                "message": "검출한 문 후보 중 실제 현관을 선택해주세요.",
            }
        )
    fixtures = []
    counts = {}
    excluded = []
    for index, f in enumerate(semantic.facilities):
        counts[f.kind] = counts.get(f.kind, 0) + 1
        fid = f.kind if counts[f.kind] == 1 else f.kind + "_" + str(counts[f.kind])
        bounds = frame.box_yxyx(f.box_yxyx)
        region = box(*bounds)
        origin = next(
            (
                c["source"]
                for c in reversed(correction_history)
                if c["collection"] == "facilities" and c["index"] == index
            ),
            semantic_provenance,
        )
        row = {
            "id": fid,
            "label": f.label,
            "kind": f.kind,
            "bounds_px": bounds,
            "side": f.side,
            "polygon": mapping(region),
            "provenance": origin,
            "status": "candidate",
        }
        if f.kind == "sink" and any(
            k.kind == "kitchen" and box(*frame.box_yxyx(k.box_yxyx)).covers(region)
            for k in semantic.facilities
        ):
            excluded.append(
                dict(row, reason="contained_kitchen_basin_already_in_counter")
            )
            continue
        # A detector box may touch the exterior wall band without occupying the
        # home's interior (e.g. an outdoor boiler). Both semantic and image
        # evidence are required; an outside label alone cannot remove obstacles.
        if (
            f.unit_scope == "outside"
            and region.intersection(floor.difference(walls)).area == 0
        ):
            excluded.append(
                dict(row, reason="semantic_outside_unit_and_disjoint_image_interior")
            )
            continue
        if f.unit_scope == "outside":
            issues.append(
                {
                    "code": "fixture_scope_conflict",
                    "target_id": fid,
                    "message": f.label + ": 세대 외부 분류와 위치가 충돌합니다.",
                }
            )
        rooms = [
            r["id"]
            for r in s["rooms"]
            if shape(r["polygon"]).intersection(region).area > 0.7 * region.area
        ]
        row["room_id"] = rooms[0] if len(rooms) == 1 else None
        if not floor.buffer(2).covers(region):
            issues.append(
                {
                    "code": "fixture_outside_floor",
                    "target_id": fid,
                    "message": f.label + ": 위치가 세대 밖입니다.",
                }
            )
        if walls.intersection(region).area > 0.2 * region.area:
            issues.append(
                {
                    "code": "fixture_overlaps_wall",
                    "target_id": fid,
                    "message": f.label + ": 시설 좌표가 벽과 겹칩니다.",
                }
            )
        if evaluation_scope == "previsit_non_bathroom" and f.kind in ("toilet", "sink"):
            row["role"] = "obstacle_only"
            row["scope_note"] = (
                "bathroom_excluded_from_activity_targets; physical_obstacle_retained"
            )
        elif f.side is None:
            if f.kind in ("cabinet", "other"):
                row["role"] = "obstacle_only"
            else:
                issues.append(
                    {
                        "code": "fixture_side_unknown",
                        "target_id": fid,
                        "message": f.label + ": 접근할 면을 확인해주세요.",
                    }
                )
        if any(
            region.intersection(shape(other["polygon"])).area > 1 for other in fixtures
        ):
            issues.append(
                {
                    "code": "fixture_overlap",
                    "target_id": fid,
                    "message": "시설끼리 겹칩니다.",
                }
            )
        fixtures.append(row)
    if not fixtures:
        issues.append(
            {
                "code": "facilities_unknown",
                "message": "평가할 주방·시설 위치를 확인해주세요.",
            }
        )
    # Unclassified image gaps may be windows rather than doors; do not turn them
    # into safe passage without semantic evidence. Keep the entire model partial.
    unresolved = [o["id"] for o in s["openings"] if o["kind"] == "unknown"]
    if unresolved:
        issues.append(
            {
                "code": "opening_classification_unknown",
                "target_ids": unresolved,
                "message": "문/창문/열린 통로 후보의 종류를 확인해주세요.",
            }
        )
    for d in scale["associations"]:
        for c in correction_history:
            if (
                c["collection"] == "dimensions"
                and c["value"]["label"].replace(",", "") == d["text"]
                and box(*frame.box_yxyx(c["value"]["box_yxyx"])).intersects(
                    box(*d["label_box"])
                )
            ):
                d["text_provenance"] = c["source"]
    graph = [
        {
            "opening_id": o["id"],
            "rooms": o["room_ids"],
            "kind": o["kind"],
            "status": "candidate"
            if "outside" in o["room_ids"] and o["kind"] != "entrance"
            else "associated",
        }
        for o in actual
    ]
    for o in s["openings"]:
        if (
            o["kind"] == "not_opening"
            and "outside" not in o["room_ids"]
            and len(set(o["room_ids"])) == 2
        ):
            # Region splitting was only an extraction aid: do not invent a door
            # when two image faces are actually the same open space.
            graph.append(
                {
                    "opening_id": o["id"],
                    "rooms": o["room_ids"],
                    "kind": "subregion_link",
                    "status": "candidate",
                }
            )
    candidate = None
    if not issues:
        factor = scale["cm_per_px"]
        # Only confirmed door candidates are removed from the actual wall mask;
        # window strips stay obstacles even when their ink is very thin.
        wall_final = (
            walls.union(unary_union([shape(o["polygon"]) for o in windows]))
            .difference(unary_union([shape(o["polygon"]) for o in actual]))
            .intersection(floor)
        )
        free = floor.difference(
            unary_union([wall_final, *[shape(f["polygon"]) for f in fixtures]])
        )
        if free.is_empty or not free.is_valid:
            issues.append(
                {
                    "code": "free_space_invalid",
                    "message": "이동 바닥이 비어 있거나 경계가 잘못됐습니다.",
                }
            )
        else:

            def cm(g):
                return mapping(
                    affinity.scale(g, xfact=factor, yfact=factor, origin=(0, 0))
                )

            metadata = {
                k: v
                for k, v in (source or {}).items()
                if k
                in ("id", "label", "image_url", "source_url", "page", "source_sha256")
            }
            candidate = {
                **metadata,
                "id": metadata.get("id", "extracted"),
                "image_sha256": hashlib.sha256(raw).hexdigest(),
                "width_cm": frame.width * factor,
                "height_cm": frame.height * factor,
                "cm_per_px": factor,
                "floor": cm(floor),
                "walls": cm(wall_final),
                "free": cm(free),
                "entry": [entry[0] * factor, entry[1] * factor, entry[2]],
                "entry_opening_width_cm": entry_width * factor,
                "fixtures": [
                    {
                        "id": f["id"],
                        "label": f["label"],
                        "bounds": [p * factor for p in f["bounds_px"]],
                        "side": f["side"],
                        "provenance": f["provenance"],
                    }
                    for f in fixtures
                    if f.get("role") != "obstacle_only"
                ],
                "obstacles": [
                    {
                        "id": f["id"],
                        "label": f["label"],
                        "bounds": [p * factor for p in f["bounds_px"]],
                        "provenance": f["provenance"],
                        "reason": "approach_side_unknown_not_a_route_target",
                    }
                    for f in fixtures
                    if f.get("role") == "obstacle_only"
                ],
                "rooms": [
                    dict(r, polygon=cm(shape(r["polygon"])))
                    for r in s["rooms"]
                    if not r.get("outside_final_boundary")
                ],
                "opening_regions": [
                    {
                        "id": o["id"],
                        "kind": "entrance" if o["kind"] == "entrance" else "interior",
                        "polygon": cm(shape(o["polygon"])),
                    }
                    for o in actual
                ],
                "preferred": [list(free.representative_point().coords[0])] * 2,
                "calibration": scale,
                "geometry_method": VERSION,
                "provenance": "image_processing_and_" + semantic_provenance,
                "assumptions": [
                    "도면 기반 추정; 실측 아님",
                    "문 열린 상태의 2D 이동",
                    "원본 겹쳐보기 확인 필요",
                ],
            }
            candidate["preferred"] = [
                [p * factor for p in point] for point in candidate["preferred"]
            ]
            if evaluation_scope == "previsit_non_bathroom":
                candidate["evaluation_scope"] = evaluation_scope
                bath_ids = {
                    r["id"]
                    for r in s["rooms"]
                    if r.get("kind") == "bathroom"
                    and not r.get("outside_final_boundary")
                }
                # A long false stroke-end proposal may split a single bathroom
                # into several faces. Merge semantics only across AI-rejected
                # GAP proposals, never across a detected door/window symbol.
                changed = True
                while changed:
                    changed = False
                    for gap in s["openings"]:
                        pair = set(gap["room_ids"])
                        if (
                            gap["kind"] == "not_opening"
                            and gap["detector_kind"] == "gap"
                            and "outside" not in pair
                            and pair & bath_ids
                            and pair - bath_ids
                        ):
                            ray = LineString([gap["start"], gap["end"]])
                            if ray.intersection(walls).length <= 1:
                                bath_ids.update(pair)
                                changed = True
                bath_doors = [
                    o
                    for o in actual
                    if o["kind"] in ("door", "passage")
                    and sum(r in bath_ids for r in o["room_ids"]) == 1
                    and "outside" not in o["room_ids"]
                ]
                if len(bath_doors) == 1:
                    door = bath_doors[0]
                    outside_index = 0 if door["room_ids"][0] not in bath_ids else 1
                    candidate["bathroom_access"] = {
                        "segment_cm": [
                            [p * factor for p in door[k]] for k in ("start", "end")
                        ],
                        "approach_side": (
                            ("top", "bottom")
                            if door["axis"] == "h"
                            else ("left", "right")
                        )[outside_index],
                        "source": "image_processing_and_ai_room_door_classification",
                        "opening_id": door["id"],
                        "image_sha256": hashlib.sha256(raw).hexdigest(),
                        "evidence": "영상 문 후보와 AI 욕실/인접 공간 분류에서 문 바깥쪽을 유도. 문 폭·내부 사용 평가 제외.",
                    }
            if correction_history:
                candidate["provenance"] = "image_processing_ai_and_reviewed_corrections"
            from .validation import validate_spatial_case

            try:
                validate_spatial_case(candidate)
            except ValueError as error:
                issues.append(
                    {"code": "spatial_validation_failed", "message": str(error)}
                )
                candidate = None
    signature = hashlib.sha256(
        (
            hashlib.sha256(raw).hexdigest()
            + VERSION
            + json.dumps(semantic.model_dump(), sort_keys=True)
            + json.dumps(list(correction_history), sort_keys=True)
            + json.dumps(scale, sort_keys=True)
            + json.dumps(s, sort_keys=True)
            + ("" if evaluation_scope == "full" else evaluation_scope)
        ).encode()
    ).hexdigest()
    return {
        "version": VERSION,
        "signature": signature,
        "image_sha256": hashlib.sha256(raw).hexdigest(),
        "coordinate_system": {
            "unit": "px",
            "origin": "top-left",
            "x": "right",
            "y": "down",
        },
        "structure": s,
        "semantics": semantic.model_dump(),
        "calibration": scale,
        "fixtures": fixtures,
        "excluded_objects": excluded,
        "entry": entry,
        "graph": graph,
        "issues": issues,
        "status": "valid" if candidate else ("invalid" if s["issues"] else "partial"),
        "candidate_case": candidate,
        "requires_review": True,
        "semantic_provenance": semantic_provenance,
        "correction_history": list(correction_history),
        "fully_automatic": not bool(correction_history),
        "evaluation_scope": evaluation_scope,
    }
