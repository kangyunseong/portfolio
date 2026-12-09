from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from associate_ids import (
    Det,
    _bbox_iou_xyxy,
    _bbox_wh,
    _dist,
    _load_det,
    _load_sam_keyframes_from_meta,
    _meta_state,
    _parse_masks,
    _resolve_frame_path,
)

STABLE_VERSION = "v6"

INTERACTION_STATES = frozenset({"near_touch", "merged", "sustained_overlap", "ambiguous", "splitting"})
RECOVERY_STATES = frozenset({"splitting", "recovered", "separated"})
LOCKED_STATES = frozenset({"approaching", "near_touch", "sustained_overlap"})
SWAP_ALLOWED_STATES = frozenset({"recovered", "separated"})

RECOVERY_WINDOW = 5
RECOVERY_LOCK_FRAMES = 5
POST_HOLD_LOCK_FRAMES = 5
RECOVERY_MIN_STABLE = 3
SWAP_MARGIN = 30.0

MAX_PEN_AREA_RATIO = 0.12
MAX_GROUP_AREA_RATIO = 0.35
GROUP_BBOX_IOU = 0.70
GROUP_MASK_IOU = 0.60
GROUP_DIST_WIDTH_RATIO = 0.5
MIN_PEN_ASPECT = 1.35


@dataclass
class SegmentInfo:
    segment_id: int
    start_frame: int
    end_frame: int
    states: list[str] = field(default_factory=list)
    pre_id1_bbox: Optional[tuple[int, int, int, int]] = None
    pre_id2_bbox: Optional[tuple[int, int, int, int]] = None
    pre_v1: tuple[float, float] = (0.0, 0.0)
    pre_v2: tuple[float, float] = (0.0, 0.0)
    group_frames: int = 0
    recovery_start_frame: Optional[int] = None
    keep_path_cost: float = 0.0
    swap_path_cost: float = 0.0
    final_assignment: str = "keep"


@dataclass
class Ctx:
    last_id1: Optional[Det] = None
    last_id2: Optional[Det] = None
    last_group_bbox: Optional[tuple[int, int, int, int]] = None
    prev_disp_c1: Optional[tuple[float, float]] = None
    prev_disp_c2: Optional[tuple[float, float]] = None
    in_interaction: bool = False
    current_segment_id: int = 0
    current_segment: Optional[SegmentInfo] = None
    segments: list[SegmentInfo] = field(default_factory=list)
    recovery_lock_remaining: int = 0
    post_hold_lock_remaining: int = 0
    in_recovery_window: bool = False
    recovery_window_count: int = 0
    recovery_buffer: list[dict[str, Any]] = field(default_factory=list)
    recovery_anchor_bb1: Optional[tuple[int, int, int, int]] = None
    recovery_anchor_bb2: Optional[tuple[int, int, int, int]] = None
    recovery_anchor_v1: tuple[float, float] = (0.0, 0.0)
    recovery_anchor_v2: tuple[float, float] = (0.0, 0.0)
    swap_streak: int = 0


def _clamp_bbox(bb: tuple[int, int, int, int], fw: int, fh: int) -> tuple[tuple[int, int, int, int], bool]:
    x1, y1, x2, y2 = bb
    ox = (x1, y1, x2, y2)
    x1 = max(0, min(x1, fw - 1))
    y1 = max(0, min(y1, fh - 1))
    x2 = max(0, min(x2, fw - 1))
    y2 = max(0, min(y2, fh - 1))
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    return (x1, y1, x2, y2), (ox != (x1, y1, x2, y2))


def _bbox_center(bb: tuple[int, int, int, int]) -> tuple[float, float]:
    return (0.5 * (bb[0] + bb[2]), 0.5 * (bb[1] + bb[3]))


def _bbox_area_ratio(bb: tuple[int, int, int, int], frame_area: float) -> float:
    bw, bh = _bbox_wh(bb)
    return float(bw * bh) / max(frame_area, 1.0)


def _bbox_union(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _det_mask_iou(a: Det, b: Det) -> float:
    inter = float(np.logical_and(a.mask, b.mask).sum())
    if inter <= 0:
        return 0.0
    uni = float(np.logical_or(a.mask, b.mask).sum())
    return inter / max(1.0, uni)


def _det_aspect(bb: tuple[int, int, int, int]) -> float:
    bw, bh = _bbox_wh(bb)
    return max(bh / max(1.0, bw), bw / max(1.0, bh))


def _pen_like(d: Det, frame_area: float) -> bool:
    ar = _bbox_area_ratio(d.bbox_xyxy, frame_area)
    if ar > MAX_PEN_AREA_RATIO:
        return False
    if _det_aspect(d.bbox_xyxy) < MIN_PEN_ASPECT and ar > 0.02:
        return False
    return True


def _assign_keep(last1: Det, last2: Det, c0: Det, c1: Det) -> tuple[Det, Det, float, float]:
    keep = _dist(last1.centroid_xy, c0.centroid_xy) + _dist(last2.centroid_xy, c1.centroid_xy)
    swap = _dist(last1.centroid_xy, c1.centroid_xy) + _dist(last2.centroid_xy, c0.centroid_xy)
    if keep <= swap:
        return c0, c1, keep, swap
    return c1, c0, swap, keep


def _assign_by_refs(
    ref_bb1: tuple[int, int, int, int],
    ref_bb2: tuple[int, int, int, int],
    c0: Det,
    c1: Det,
) -> tuple[Det, Det, float, float]:
    r1 = _bbox_center(ref_bb1)
    r2 = _bbox_center(ref_bb2)
    keep = _dist(r1, c0.centroid_xy) + _dist(r2, c1.centroid_xy)
    swap = _dist(r1, c1.centroid_xy) + _dist(r2, c0.centroid_xy)
    if keep <= swap:
        return c0, c1, keep, swap
    return c1, c0, swap, keep


def _strict_group_condition(
    *,
    state: str,
    mask_count: int,
    num_objects_meta: int,
    pen_like: list[Det],
    raw_dets: list[Det],
    frame_diag: float,
) -> tuple[bool, str, dict[str, bool]]:
    by_mask_count_1 = bool(mask_count == 1 or num_objects_meta == 1)
    by_high_iou = False
    by_blob = False
    by_state_only = False  # must remain zero

    if by_mask_count_1:
        return True, "mask_count_1", {
            "by_mask_count_1": True,
            "by_high_iou": False,
            "by_state_only": False,
        }
    if len(pen_like) <= 1:
        return True, "pen_like_le1", {
            "by_mask_count_1": False,
            "by_high_iou": False,
            "by_state_only": False,
        }
    d0, d1 = pen_like[0], pen_like[1]
    bb_iou = _bbox_iou_xyxy(d0.bbox_xyxy, d1.bbox_xyxy)
    mk_iou = _det_mask_iou(d0, d1)
    cdist = _dist(d0.centroid_xy, d1.centroid_xy)
    w0, _ = _bbox_wh(d0.bbox_xyxy)
    w1, _ = _bbox_wh(d1.bbox_xyxy)
    avgw = 0.5 * (w0 + w1)
    if bb_iou >= GROUP_BBOX_IOU or mk_iou >= GROUP_MASK_IOU:
        by_high_iou = True
    if cdist <= avgw * GROUP_DIST_WIDTH_RATIO:
        by_blob = True
    if by_high_iou or by_blob:
        return True, "high_overlap_or_blob", {
            "by_mask_count_1": False,
            "by_high_iou": by_high_iou,
            "by_state_only": by_state_only,
        }

    # Explicitly reject state-only grouping.
    return False, "", {
        "by_mask_count_1": False,
        "by_high_iou": False,
        "by_state_only": False,
    }


def _select_group_bbox(
    raw_dets: list[Det],
    pen_like: list[Det],
    ctx: Ctx,
    frame_area: float,
    fw: int,
    fh: int,
) -> tuple[Optional[tuple[int, int, int, int]], str]:
    bb: Optional[tuple[int, int, int, int]] = None
    reason = "none"
    if len(raw_dets) == 1:
        bb = raw_dets[0].bbox_xyxy
        reason = "single_raw"
    elif len(pen_like) >= 2:
        bb = _bbox_union(pen_like[0].bbox_xyxy, pen_like[1].bbox_xyxy)
        reason = "union_pen_like"
    elif ctx.last_id1 is not None and ctx.last_id2 is not None:
        bb = _bbox_union(ctx.last_id1.bbox_xyxy, ctx.last_id2.bbox_xyxy)
        reason = "fallback_last_union"
    elif ctx.last_group_bbox is not None:
        bb = ctx.last_group_bbox
        reason = "fallback_last_group"
    if bb is None:
        return None, "none"
    bb, _ = _clamp_bbox(bb, fw, fh)
    if _bbox_area_ratio(bb, frame_area) > MAX_GROUP_AREA_RATIO:
        if ctx.last_group_bbox is not None:
            bb, _ = _clamp_bbox(ctx.last_group_bbox, fw, fh)
            return bb, "large_reject_last_group"
        if ctx.last_id1 is not None and ctx.last_id2 is not None:
            bb = _bbox_union(ctx.last_id1.bbox_xyxy, ctx.last_id2.bbox_xyxy)
            bb, _ = _clamp_bbox(bb, fw, fh)
            return bb, "large_reject_last_union"
    return bb, reason


def _trajectory_cost(
    pre_c: tuple[float, float],
    pre_v: tuple[float, float],
    cand_c: tuple[float, float],
) -> float:
    pred = (pre_c[0] + pre_v[0], pre_c[1] + pre_v[1])
    return _dist(pred, cand_c)


def _area_change_penalty(pre_bb: tuple[int, int, int, int], cur_bb: tuple[int, int, int, int]) -> float:
    p = max(1.0, _bbox_wh(pre_bb)[0] * _bbox_wh(pre_bb)[1])
    c = max(1.0, _bbox_wh(cur_bb)[0] * _bbox_wh(cur_bb)[1])
    r = c / p
    return abs(float(np.log(max(1e-4, min(1e4, r)))))


def _window_path_cost(
    pre_bb1: tuple[int, int, int, int],
    pre_bb2: tuple[int, int, int, int],
    pre_v1: tuple[float, float],
    pre_v2: tuple[float, float],
    samples: list[tuple[Det, Det]],
) -> tuple[float, float, int, int]:
    keep_cost = 0.0
    swap_cost = 0.0
    keep_votes = 0
    swap_votes = 0
    p1c = _bbox_center(pre_bb1)
    p2c = _bbox_center(pre_bb2)
    for a, b in samples:
        # keep path
        kk = (
            0.55 * _trajectory_cost(p1c, pre_v1, a.centroid_xy)
            + 0.55 * _trajectory_cost(p2c, pre_v2, b.centroid_xy)
            + 0.35 * (1.0 - _bbox_iou_xyxy(pre_bb1, a.bbox_xyxy))
            + 0.35 * (1.0 - _bbox_iou_xyxy(pre_bb2, b.bbox_xyxy))
            + 0.20 * _area_change_penalty(pre_bb1, a.bbox_xyxy)
            + 0.20 * _area_change_penalty(pre_bb2, b.bbox_xyxy)
        )
        ss = (
            0.55 * _trajectory_cost(p1c, pre_v1, b.centroid_xy)
            + 0.55 * _trajectory_cost(p2c, pre_v2, a.centroid_xy)
            + 0.35 * (1.0 - _bbox_iou_xyxy(pre_bb1, b.bbox_xyxy))
            + 0.35 * (1.0 - _bbox_iou_xyxy(pre_bb2, a.bbox_xyxy))
            + 0.20 * _area_change_penalty(pre_bb1, b.bbox_xyxy)
            + 0.20 * _area_change_penalty(pre_bb2, a.bbox_xyxy)
        )
        keep_cost += kk
        swap_cost += ss
        if ss + SWAP_MARGIN < kk:
            swap_votes += 1
        else:
            keep_votes += 1
    return keep_cost, swap_cost, keep_votes, swap_votes


def _draw_associated(
    frame: np.ndarray,
    *,
    mode: str,
    frame_idx: int,
    bb1: Optional[tuple[int, int, int, int]],
    bb2: Optional[tuple[int, int, int, int]],
    group_bb: Optional[tuple[int, int, int, int]],
) -> np.ndarray:
    vis = frame.copy()
    if group_bb is not None:
        cv2.rectangle(vis, (group_bb[0], group_bb[1]), (group_bb[2], group_bb[3]), (80, 220, 80), 2)
        cv2.putText(vis, "OCCLUDED GROUP", (group_bb[0], max(20, group_bb[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (80, 220, 80), 1, cv2.LINE_AA)
    else:
        if bb1 is not None:
            cv2.rectangle(vis, (bb1[0], bb1[1]), (bb1[2], bb1[3]), (0, 255, 255), 2)
            cv2.putText(vis, "ID1", (bb1[0], max(20, bb1[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 255, 255), 1, cv2.LINE_AA)
        if bb2 is not None:
            cv2.rectangle(vis, (bb2[0], bb2[1]), (bb2[2], bb2[3]), (255, 0, 255), 2)
            cv2.putText(vis, "ID2", (bb2[0], max(20, bb2[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (255, 0, 255), 1, cv2.LINE_AA)
    cv2.putText(vis, f"{mode} f={frame_idx}", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (220, 220, 220), 1, cv2.LINE_AA)
    return vis


def _draw_debug(
    frame: np.ndarray,
    *,
    raw_dets: list[Det],
    bb1: Optional[tuple[int, int, int, int]],
    bb2: Optional[tuple[int, int, int, int]],
    group_bb: Optional[tuple[int, int, int, int]],
    mode: str,
    frame_idx: int,
    segment_id: Optional[int],
    keep_path_cost: float,
    swap_path_cost: float,
    in_recovery_window: bool,
) -> np.ndarray:
    vis = frame.copy()
    for d in raw_dets[:2]:
        x1, y1, x2, y2 = d.bbox_xyxy
        cv2.rectangle(vis, (x1, y1), (x2, y2), (180, 180, 0), 1)
    if group_bb is not None:
        cv2.rectangle(vis, (group_bb[0], group_bb[1]), (group_bb[2], group_bb[3]), (80, 220, 80), 2)
    else:
        if bb1 is not None:
            cv2.rectangle(vis, (bb1[0], bb1[1]), (bb1[2], bb1[3]), (0, 255, 255), 2)
        if bb2 is not None:
            cv2.rectangle(vis, (bb2[0], bb2[1]), (bb2[2], bb2[3]), (255, 0, 255), 2)
    cv2.putText(vis, f"DEBUG {mode} f={frame_idx}", (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (200, 200, 200), 1, cv2.LINE_AA)
    cv2.putText(vis, f"seg={segment_id} keep={keep_path_cost:.2f} swap={swap_path_cost:.2f}", (8, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (180, 180, 255), 1, cv2.LINE_AA)
    cv2.putText(vis, f"recovery={int(in_recovery_window)}", (8, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (180, 220, 180), 1, cv2.LINE_AA)
    return vis


def _contact_sheet(failure_rows: list[dict[str, Any]], assoc_dir: Path, out_path: Path) -> None:
    picks = [r for r in failure_rows if bool(r.get("visual_failure_candidate"))][:24]
    w, h = 320, 240
    thumbs: list[np.ndarray] = []
    for r in picks:
        p = assoc_dir / f"kf_{int(r['keyframe_index']):06d}.png"
        if not p.is_file():
            continue
        img = cv2.imread(str(p))
        if img is None:
            continue
        img = cv2.resize(img, (w, h))
        cv2.putText(img, f"f={r['frame_idx']} {r.get('failure_tags','')[:28]}", (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (255, 255, 255), 1, cv2.LINE_AA)
        thumbs.append(img)
    if not thumbs:
        cv2.imwrite(str(out_path), np.zeros((h, w, 3), dtype=np.uint8))
        return
    cols = min(6, len(thumbs))
    rows_n = (len(thumbs) + cols - 1) // cols
    canvas = np.zeros((rows_n * h, cols * w, 3), dtype=np.uint8)
    for i, t in enumerate(thumbs):
        rr, cc = divmod(i, cols)
        canvas[rr * h : (rr + 1) * h, cc * w : (cc + 1) * w] = t
    cv2.imwrite(str(out_path), canvas)


def run_association_stable(
    frames_dir: Path,
    masks_dir: Path,
    out_dir: Path,
    *,
    keyframes_meta: Optional[Path] = None,
    topk: int = 2,
    alpha: float = 0.35,
    export_overlays: bool = True,
    overlay_fps: float = 30.0,
) -> Path:
    del alpha
    if keyframes_meta is None:
        cand = frames_dir.parent / "keyframes_meta.json"
        if cand.is_file():
            keyframes_meta = cand
    if keyframes_meta is None or not keyframes_meta.is_file():
        raise SystemExit("keyframes_meta.json required")

    meta_path = Path(keyframes_meta)
    rows = _load_sam_keyframes_from_meta(meta_path)
    stem_to_frame_idx = {
        Path(str(r.get("filename") or "")).stem: int(r.get("frame_idx", 0))
        for r in rows
        if str(r.get("filename") or "").strip()
    }
    masks = _parse_masks(masks_dir, stem_to_frame_idx=stem_to_frame_idx)

    out_dir.mkdir(parents=True, exist_ok=True)
    assoc_dir = out_dir / "associated_overlay_frames"
    debug_dir = out_dir / "debug_overlay_frames"
    for d in (assoc_dir, debug_dir):
        d.mkdir(parents=True, exist_ok=True)
        for p in d.glob("*.png"):
            try:
                p.unlink()
            except OSError:
                pass

    ctx = Ctx()
    frame_logs: list[dict[str, Any]] = []
    tracks_frames: list[dict[str, Any]] = []

    # metrics
    n_normal = n_locked = n_group_track = n_group_hold = n_recovery_locked = n_hold = 0
    n_long_hold_static = n_indiv_visible = n_group_visible = 0
    n_actual_swap = n_post_overlap_suspect = n_oob = 0
    n_group_by_mask1 = n_group_by_high_iou = n_group_by_state_only = 0
    n_swap_block_recovery = n_swap_block_uncertainty = 0
    n_interaction_segments = n_recovery_windows = 0

    for row in rows:
        kidx = int(row.get("keyframe_index", 0))
        frame_idx = int(row.get("frame_idx", 0))
        fname = str(row.get("filename") or "")
        state = _meta_state(row)
        num_objects_meta = int(row.get("num_objects") or 0)

        frame_path = _resolve_frame_path(frames_dir, fname) if fname else None
        frame = cv2.imread(str(frame_path)) if frame_path else None
        if frame is None:
            continue
        fh, fw = frame.shape[:2]
        frame_area = float(fw * fh)
        frame_diag = float((fw * fw + fh * fh) ** 0.5)

        scored = masks.get(frame_idx, [])
        raw_dets: list[Det] = []
        for rank, score, mpath in scored[:topk]:
            d = _load_det(frame_idx, rank, score, mpath, frame)
            if d is not None:
                raw_dets.append(d)
        pen_like = [d for d in raw_dets if _pen_like(d, frame_area)]
        pen_like.sort(key=lambda x: x.det_rank)

        strict_group, group_reason, group_stats = _strict_group_condition(
            state=state,
            mask_count=len(raw_dets),
            num_objects_meta=num_objects_meta,
            pen_like=pen_like,
            raw_dets=raw_dets,
            frame_diag=frame_diag,
        )
        if strict_group:
            if group_stats["by_mask_count_1"]:
                n_group_by_mask1 += 1
            if group_stats["by_high_iou"]:
                n_group_by_high_iou += 1
            if group_stats["by_state_only"]:
                n_group_by_state_only += 1

        in_interaction = bool(state in INTERACTION_STATES)
        if in_interaction and not ctx.in_interaction:
            ctx.current_segment_id += 1
            pre_bb1 = ctx.last_id1.bbox_xyxy if ctx.last_id1 is not None else None
            pre_bb2 = ctx.last_id2.bbox_xyxy if ctx.last_id2 is not None else None
            pre_v1 = (0.0, 0.0)
            pre_v2 = (0.0, 0.0)
            if ctx.prev_disp_c1 is not None and pre_bb1 is not None:
                cur_c = _bbox_center(pre_bb1)
                pre_v1 = (cur_c[0] - ctx.prev_disp_c1[0], cur_c[1] - ctx.prev_disp_c1[1])
            if ctx.prev_disp_c2 is not None and pre_bb2 is not None:
                cur_c = _bbox_center(pre_bb2)
                pre_v2 = (cur_c[0] - ctx.prev_disp_c2[0], cur_c[1] - ctx.prev_disp_c2[1])
            ctx.current_segment = SegmentInfo(
                segment_id=ctx.current_segment_id,
                start_frame=frame_idx,
                end_frame=frame_idx,
                pre_id1_bbox=pre_bb1,
                pre_id2_bbox=pre_bb2,
                pre_v1=pre_v1,
                pre_v2=pre_v2,
            )
            ctx.in_interaction = True
            n_interaction_segments += 1
        elif in_interaction and ctx.current_segment is not None:
            ctx.current_segment.end_frame = frame_idx
            ctx.current_segment.states.append(state)
        elif (not in_interaction) and ctx.in_interaction:
            if ctx.current_segment is not None:
                ctx.current_segment.end_frame = frame_idx
                ctx.current_segment.recovery_start_frame = frame_idx
                ctx.segments.append(ctx.current_segment)
                ctx.recovery_anchor_bb1 = ctx.current_segment.pre_id1_bbox
                ctx.recovery_anchor_bb2 = ctx.current_segment.pre_id2_bbox
                ctx.recovery_anchor_v1 = ctx.current_segment.pre_v1
                ctx.recovery_anchor_v2 = ctx.current_segment.pre_v2
            ctx.current_segment = None
            ctx.in_interaction = False
            ctx.in_recovery_window = True
            ctx.recovery_window_count = 0
            ctx.recovery_buffer.clear()
            ctx.recovery_lock_remaining = RECOVERY_LOCK_FRAMES
            ctx.post_hold_lock_remaining = POST_HOLD_LOCK_FRAMES
            n_recovery_windows += 1

        mode = "HOLD_LAST_RELIABLE"
        group_bbox: Optional[tuple[int, int, int, int]] = None
        bb1: Optional[tuple[int, int, int, int]] = None
        bb2: Optional[tuple[int, int, int, int]] = None
        chosen_assignment = "keep"
        chosen_id1_candidate: Optional[int] = None
        chosen_id2_candidate: Optional[int] = None
        keep_path_cost = 0.0
        swap_path_cost = 0.0
        swap_allowed = False
        swap_block_reason: Optional[str] = None
        assignment_confidence = 0.0

        # Interaction segment policy
        if ctx.in_interaction:
            if strict_group:
                mode = "GROUP_TRACK"
                group_bbox, gb_reason = _select_group_bbox(
                    raw_dets, pen_like, ctx, frame_area, fw, fh
                )
                group_reason = f"{group_reason}|{gb_reason}".strip("|")
                if group_bbox is None:
                    mode = "GROUP_HOLD"
                    n_group_hold += 1
                else:
                    n_group_track += 1
                    n_group_visible += 1
                    ctx.last_group_bbox = group_bbox
                    if ctx.current_segment is not None:
                        ctx.current_segment.group_frames += 1
            elif len(pen_like) >= 2:
                # close but separable: LOCKED_SAM_UPDATE, no swap
                if (
                    ctx.current_segment is not None
                    and ctx.current_segment.pre_id1_bbox is not None
                    and ctx.current_segment.pre_id2_bbox is not None
                ):
                    a1, a2, keep_path_cost, swap_path_cost = _assign_by_refs(
                        ctx.current_segment.pre_id1_bbox,
                        ctx.current_segment.pre_id2_bbox,
                        pen_like[0],
                        pen_like[1],
                    )
                elif ctx.last_id1 is None or ctx.last_id2 is None:
                    a1, a2 = pen_like[0], pen_like[1]
                else:
                    a1, a2, keep_path_cost, swap_path_cost = _assign_keep(
                        ctx.last_id1, ctx.last_id2, pen_like[0], pen_like[1]
                    )
                ctx.last_id1, ctx.last_id2 = a1, a2
                chosen_id1_candidate = int(a1.det_rank)
                chosen_id2_candidate = int(a2.det_rank)
                bb1, _ = _clamp_bbox(a1.bbox_xyxy, fw, fh)
                bb2, _ = _clamp_bbox(a2.bbox_xyxy, fw, fh)
                mode = "LOCKED_SAM_UPDATE"
                n_locked += 1
                n_indiv_visible += 1
                assignment_confidence = max(0.0, min(1.0, (swap_path_cost - keep_path_cost) / 60.0)) if swap_path_cost > 0 else 0.5
                swap_allowed = False
                swap_block_reason = "interaction_segment_lock"
                if ctx.current_segment is not None:
                    ctx.current_segment.keep_path_cost += keep_path_cost
                    ctx.current_segment.swap_path_cost += swap_path_cost
            else:
                mode = "HOLD_LAST_RELIABLE"
                n_hold += 1
                if ctx.last_id1 is not None:
                    bb1, _ = _clamp_bbox(ctx.last_id1.bbox_xyxy, fw, fh)
                if ctx.last_id2 is not None:
                    bb2, _ = _clamp_bbox(ctx.last_id2.bbox_xyxy, fw, fh)
                if bb1 is not None and bb2 is not None:
                    n_indiv_visible += 1
        else:
            # non interaction policy
            if len(pen_like) >= 2:
                if ctx.last_id1 is None or ctx.last_id2 is None:
                    a1, a2 = pen_like[0], pen_like[1]
                    keep_path_cost = 0.0
                    swap_path_cost = 0.0
                else:
                    a1, a2, keep_path_cost, swap_path_cost = _assign_keep(
                        ctx.last_id1, ctx.last_id2, pen_like[0], pen_like[1]
                    )

                # recovery window matching
                if ctx.in_recovery_window:
                    if ctx.recovery_anchor_bb1 is not None and ctx.recovery_anchor_bb2 is not None:
                        a1, a2, keep_path_cost, swap_path_cost = _assign_by_refs(
                            ctx.recovery_anchor_bb1,
                            ctx.recovery_anchor_bb2,
                            pen_like[0],
                            pen_like[1],
                        )
                    if state in RECOVERY_STATES:
                        ctx.recovery_window_count += 1
                        ctx.recovery_buffer.append((a1, a2))
                    if len(ctx.recovery_buffer) > RECOVERY_WINDOW:
                        ctx.recovery_buffer = ctx.recovery_buffer[-RECOVERY_WINDOW:]

                    mode = "RECOVERY_LOCKED_UPDATE"
                    n_recovery_locked += 1
                    swap_allowed = False
                    if ctx.recovery_lock_remaining > 0 or ctx.post_hold_lock_remaining > 0:
                        swap_block_reason = "recovery_lock_5frames"
                        n_swap_block_recovery += 1
                    else:
                        swap_block_reason = "recovery_window_uncertain"
                        n_swap_block_uncertainty += 1

                    # evaluate window only when enough stable samples
                    if (
                        len(ctx.recovery_buffer) >= RECOVERY_WINDOW
                        and ctx.recovery_window_count >= RECOVERY_MIN_STABLE
                        and ctx.recovery_anchor_bb1 is not None
                        and ctx.recovery_anchor_bb2 is not None
                    ):
                        pre1 = ctx.recovery_anchor_bb1
                        pre2 = ctx.recovery_anchor_bb2
                        pre_v1 = ctx.recovery_anchor_v1
                        pre_v2 = ctx.recovery_anchor_v2
                        keep_sum, swap_sum, keep_votes, swap_votes = _window_path_cost(
                            pre1, pre2, pre_v1, pre_v2, list(ctx.recovery_buffer)
                        )
                        keep_path_cost = keep_sum
                        swap_path_cost = swap_sum
                        sep_ok = _dist(a1.centroid_xy, a2.centroid_xy) > 0.04 * frame_diag
                        if (
                            state in SWAP_ALLOWED_STATES
                            and sep_ok
                            and swap_votes >= 3
                            and (swap_sum + SWAP_MARGIN) < keep_sum
                            and keep_votes <= 1
                        ):
                            swap_allowed = True
                        else:
                            swap_allowed = False
                            n_swap_block_uncertainty += 1
                        if swap_allowed:
                            chosen_assignment = "swap"
                            # keep conservative: only swap if all criteria pass
                            a1, a2 = a2, a1
                            n_actual_swap += 1
                        else:
                            chosen_assignment = "keep"
                        ctx.in_recovery_window = False
                else:
                    # normal/locked outside recovery
                    if state in LOCKED_STATES:
                        mode = "LOCKED_SAM_UPDATE"
                        n_locked += 1
                    else:
                        mode = "NORMAL_SAM_UPDATE"
                        n_normal += 1
                    swap_allowed = False
                    swap_block_reason = "default_keep_black_pens"

                ctx.last_id1, ctx.last_id2 = a1, a2
                chosen_id1_candidate = int(a1.det_rank)
                chosen_id2_candidate = int(a2.det_rank)
                bb1, _ = _clamp_bbox(a1.bbox_xyxy, fw, fh)
                bb2, _ = _clamp_bbox(a2.bbox_xyxy, fw, fh)
                n_indiv_visible += 1
                assignment_confidence = max(0.0, min(1.0, (swap_path_cost - keep_path_cost) / 60.0)) if swap_path_cost > 0 else 0.5
            else:
                # fallback group if possible, avoid long static hold
                strict_group2, reason2, stats2 = _strict_group_condition(
                    state=state,
                    mask_count=len(raw_dets),
                    num_objects_meta=num_objects_meta,
                    pen_like=pen_like,
                    raw_dets=raw_dets,
                    frame_diag=frame_diag,
                )
                if strict_group2:
                    mode = "GROUP_TRACK"
                    group_bbox, _ = _select_group_bbox(raw_dets, pen_like, ctx, frame_area, fw, fh)
                    if group_bbox is not None:
                        n_group_track += 1
                        n_group_visible += 1
                        ctx.last_group_bbox = group_bbox
                    else:
                        mode = "GROUP_HOLD"
                        n_group_hold += 1
                else:
                    mode = "HOLD_LAST_RELIABLE"
                    n_hold += 1
                    if ctx.last_id1 is not None:
                        bb1, _ = _clamp_bbox(ctx.last_id1.bbox_xyxy, fw, fh)
                    if ctx.last_id2 is not None:
                        bb2, _ = _clamp_bbox(ctx.last_id2.bbox_xyxy, fw, fh)
                    if bb1 is not None and bb2 is not None:
                        n_indiv_visible += 1

        if ctx.recovery_lock_remaining > 0:
            ctx.recovery_lock_remaining -= 1
        if ctx.post_hold_lock_remaining > 0:
            ctx.post_hold_lock_remaining -= 1

        c1 = _bbox_center(bb1) if bb1 is not None else None
        c2 = _bbox_center(bb2) if bb2 is not None else None
        d1 = _dist(c1, ctx.prev_disp_c1) if c1 is not None and ctx.prev_disp_c1 is not None else 0.0
        d2 = _dist(c2, ctx.prev_disp_c2) if c2 is not None and ctx.prev_disp_c2 is not None else 0.0
        raw_motion = _dist(raw_dets[0].centroid_xy, raw_dets[1].centroid_xy) if len(raw_dets) >= 2 else 0.0
        long_hold_static = bool(mode == "HOLD_LAST_RELIABLE" and max(d1, d2) < 1.2 and raw_motion > 14.0)
        if long_hold_static:
            n_long_hold_static += 1

        if bb1 is not None and (bb1[0] < 0 or bb1[1] < 0 or bb1[2] >= fw or bb1[3] >= fh):
            n_oob += 1
        if bb2 is not None and (bb2[0] < 0 or bb2[1] < 0 or bb2[2] >= fw or bb2[3] >= fh):
            n_oob += 1
        if group_bbox is not None and (group_bbox[0] < 0 or group_bbox[1] < 0 or group_bbox[2] >= fw or group_bbox[3] >= fh):
            n_oob += 1

        assoc = _draw_associated(
            frame,
            mode=mode,
            frame_idx=frame_idx,
            bb1=bb1 if group_bbox is None else None,
            bb2=bb2 if group_bbox is None else None,
            group_bb=group_bbox,
        )
        dbg = _draw_debug(
            frame,
            raw_dets=raw_dets,
            bb1=bb1 if group_bbox is None else None,
            bb2=bb2 if group_bbox is None else None,
            group_bb=group_bbox,
            mode=mode,
            frame_idx=frame_idx,
            segment_id=ctx.current_segment_id if ctx.in_interaction else None,
            keep_path_cost=keep_path_cost,
            swap_path_cost=swap_path_cost,
            in_recovery_window=ctx.in_recovery_window,
        )
        cv2.imwrite(str(assoc_dir / f"kf_{kidx:06d}.png"), assoc)
        cv2.imwrite(str(debug_dir / f"kf_{kidx:06d}.png"), dbg)

        pre_bb1 = ctx.current_segment.pre_id1_bbox if ctx.current_segment is not None else None
        pre_bb2 = ctx.current_segment.pre_id2_bbox if ctx.current_segment is not None else None
        cand0_bbox = list(pen_like[0].bbox_xyxy) if len(pen_like) >= 1 else None
        cand1_bbox = list(pen_like[1].bbox_xyxy) if len(pen_like) >= 2 else None
        post_overlap_suspect = bool(
            mode in ("RECOVERY_LOCKED_UPDATE", "LOCKED_SAM_UPDATE")
            and swap_path_cost + 8.0 < keep_path_cost
            and not swap_allowed
        )
        if post_overlap_suspect:
            n_post_overlap_suspect += 1

        frame_log = {
            "frame_idx": frame_idx,
            "keyframe_index": kidx,
            "keyframe_name": fname,
            "state": state,
            "mode": mode,
            "segment_id": ctx.current_segment_id if (ctx.in_interaction or ctx.in_recovery_window) else None,
            "in_interaction_segment": bool(ctx.in_interaction),
            "in_recovery_window": bool(ctx.in_recovery_window),
            "pre_id1_bbox": list(pre_bb1) if pre_bb1 is not None else None,
            "pre_id2_bbox": list(pre_bb2) if pre_bb2 is not None else None,
            "candidate_0_bbox": cand0_bbox,
            "candidate_1_bbox": cand1_bbox,
            "keep_path_cost": float(keep_path_cost),
            "swap_path_cost": float(swap_path_cost),
            "chosen_assignment": chosen_assignment,
            "swap_allowed": bool(swap_allowed),
            "swap_block_reason": swap_block_reason,
            "recovery_window_count": int(ctx.recovery_window_count),
            "assignment_confidence": float(assignment_confidence),
            "is_group_track": bool(mode == "GROUP_TRACK"),
            "group_bbox": list(group_bbox) if group_bbox is not None else None,
            "individual_id_visible": bool(group_bbox is None),
            "id_mapping_locked": True,
            "group_start_frame": ctx.current_segment.start_frame if ctx.current_segment is not None else None,
            "group_end_frame": ctx.current_segment.end_frame if ctx.current_segment is not None else None,
            "group_reason": group_reason if strict_group else None,
            "resume_individual_reason": "recovery_window_done" if (mode in ("NORMAL_SAM_UPDATE", "LOCKED_SAM_UPDATE") and not ctx.in_recovery_window) else None,
            "chosen_id1_candidate": chosen_id1_candidate,
            "chosen_id2_candidate": chosen_id2_candidate,
            "long_hold_static": bool(long_hold_static),
            "bbox_static_while_object_moving": bool(long_hold_static),
            "post_overlap_id_switch_suspect": bool(post_overlap_suspect),
            "visible_id_boxes": bool(group_bbox is None),
            "internal_id_mapping_locked": True,
            "occlusion_state": "group" if group_bbox is not None else "individual",
        }
        frame_logs.append(frame_log)

        tracks_frames.append(
            {
                "keyframe_index": kidx,
                "frame_idx": frame_idx,
                "update_mode": mode,
                "visible_id_boxes": bool(group_bbox is None),
                "group_bbox": list(group_bbox) if group_bbox is not None else None,
                "internal_id_mapping_locked": True,
                "occlusion_state": "group" if group_bbox is not None else "individual",
                "tracks": [
                    {
                        "track_id": 1,
                        "bbox_xyxy": list(bb1) if (bb1 is not None and group_bbox is None) else [0, 0, 0, 0],
                        "source": "sam_mask" if chosen_id1_candidate is not None else "hidden_in_group",
                    },
                    {
                        "track_id": 2,
                        "bbox_xyxy": list(bb2) if (bb2 is not None and group_bbox is None) else [0, 0, 0, 0],
                        "source": "sam_mask" if chosen_id2_candidate is not None else "hidden_in_group",
                    },
                ],
            }
        )

        ctx.prev_disp_c1 = c1
        ctx.prev_disp_c2 = c2

    if ctx.current_segment is not None:
        ctx.segments.append(ctx.current_segment)

    # csv reports
    inter_csv = out_dir / "interaction_segments_report.csv"
    with inter_csv.open("w", encoding="utf-8-sig", newline="") as cf:
        writer = csv.DictWriter(
            cf,
            fieldnames=[
                "segment_id",
                "segment_start_frame",
                "segment_end_frame",
                "pre_segment_reliable_id1_bbox",
                "pre_segment_reliable_id2_bbox",
                "pre_velocity_id1",
                "pre_velocity_id2",
                "group_frames",
                "recovery_start_frame",
                "post_segment_candidate_sequence",
                "keep_path_cost",
                "swap_path_cost",
                "final_assignment",
            ],
        )
        writer.writeheader()
        for s in ctx.segments:
            writer.writerow(
                {
                    "segment_id": s.segment_id,
                    "segment_start_frame": s.start_frame,
                    "segment_end_frame": s.end_frame,
                    "pre_segment_reliable_id1_bbox": list(s.pre_id1_bbox) if s.pre_id1_bbox else None,
                    "pre_segment_reliable_id2_bbox": list(s.pre_id2_bbox) if s.pre_id2_bbox else None,
                    "pre_velocity_id1": list(s.pre_v1),
                    "pre_velocity_id2": list(s.pre_v2),
                    "group_frames": s.group_frames,
                    "recovery_start_frame": s.recovery_start_frame,
                    "post_segment_candidate_sequence": "",
                    "keep_path_cost": s.keep_path_cost,
                    "swap_path_cost": s.swap_path_cost,
                    "final_assignment": s.final_assignment,
                }
            )

    # failure report
    failure_rows = []
    for fr in frame_logs:
        tags = []
        if fr.get("bbox_static_while_object_moving"):
            tags.append("bbox_static_while_object_moving")
        if fr.get("post_overlap_id_switch_suspect"):
            tags.append("post_overlap_id_switch_suspect")
        fr2 = dict(fr)
        fr2["failure_tags"] = "|".join(tags)
        fr2["visual_failure_candidate"] = bool(tags)
        failure_rows.append(fr2)
    fcsv = out_dir / "failure_frames_report.csv"
    if failure_rows:
        fns = sorted({k for r in failure_rows for k in r.keys()})
        with fcsv.open("w", encoding="utf-8-sig", newline="") as cf:
            writer = csv.DictWriter(cf, fieldnames=fns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(failure_rows)
    _contact_sheet(failure_rows, assoc_dir, out_dir / "failure_contact_sheet.jpg")

    n_total = len(frame_logs)
    val = {
        "stable_version": STABLE_VERSION,
        "input_keyframes": n_total,
        "group_track_frames": n_group_track,
        "group_track_by_mask_count_1": n_group_by_mask1,
        "group_track_by_high_iou": n_group_by_high_iou,
        "group_track_by_state_only": n_group_by_state_only,
        "locked_sam_update_frames": n_locked,
        "normal_update_frames": n_normal,
        "recovery_locked_update_frames": n_recovery_locked,
        "hold_last_reliable_frames": n_hold,
        "group_hold_frames": n_group_hold,
        "interaction_segments_count": n_interaction_segments,
        "recovery_windows_count": n_recovery_windows,
        "actual_swap_frames": n_actual_swap,
        "swap_blocked_by_recovery_window": n_swap_block_recovery,
        "swap_blocked_by_uncertainty": n_swap_block_uncertainty,
        "post_overlap_id_switch_suspect_frames": n_post_overlap_suspect,
        "long_hold_static_frames": n_long_hold_static,
        "individual_visible_frames": n_indiv_visible,
        "group_visible_frames": n_group_visible,
        "bbox_out_of_frame_frames": n_oob,
        "associated_overlay_frames": len(list(assoc_dir.glob("kf_*.png"))),
    }
    print(f"[associate_ids_stable {STABLE_VERSION} 검증]")
    for k, v in val.items():
        print(f"  {k}: {v}")

    out_json = out_dir / "tracks.json"
    result = {
        "mode": f"stable_{STABLE_VERSION}",
        "keyframes_meta": str(meta_path.resolve()),
        "frames_dir": str(frames_dir.resolve()),
        "masks_dir": str(masks_dir.resolve()),
        "frames": tracks_frames,
        "validation": val,
    }
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    log_path = out_dir / "frame_decision_log.jsonl"
    with log_path.open("w", encoding="utf-8") as lf:
        for r in frame_logs:
            lf.write(json.dumps(r, ensure_ascii=False) + "\n")

    if export_overlays:
        export_stable_videos(frames_dir, masks_dir, meta_path, out_dir, fps=overlay_fps)

    write_stable_report(out_dir, result)
    return out_json


def export_stable_videos(
    frames_dir: Path,
    masks_dir: Path,
    meta_path: Path,
    out_dir: Path,
    *,
    fps: float = 30.0,
) -> dict[str, str]:
    from association_overlay_export import export_associated_overlay, export_raw_sam_overlay

    raw_dir = out_dir / "raw_sam_overlay_frames"
    raw_mp4 = export_raw_sam_overlay(frames_dir, masks_dir, meta_path, raw_dir, fps=fps)
    assoc_mp4 = out_dir / "associated_overlay.mp4"
    debug_mp4 = out_dir / "debug_overlay.mp4"
    export_associated_overlay(out_dir / "associated_overlay_frames", assoc_mp4, fps=fps)
    export_associated_overlay(out_dir / "debug_overlay_frames", debug_mp4, fps=fps)
    return {
        "raw_sam_overlay": str(raw_mp4),
        "associated_overlay": str(assoc_mp4),
        "debug_overlay": str(debug_mp4),
    }


def write_stable_report(out_dir: Path, result: dict[str, Any]) -> Path:
    val = result.get("validation") or {}
    report = out_dir / "association_report.md"
    lines = [
        f"# Stable association report ({val.get('stable_version', STABLE_VERSION)})",
        "",
        "## Summary",
        f"- group_track_frames: {val.get('group_track_frames')}",
        f"- group_track_by_mask_count_1: {val.get('group_track_by_mask_count_1')}",
        f"- group_track_by_high_iou: {val.get('group_track_by_high_iou')}",
        f"- group_track_by_state_only: {val.get('group_track_by_state_only')}",
        f"- locked_sam_update_frames: {val.get('locked_sam_update_frames')}",
        f"- recovery_locked_update_frames: {val.get('recovery_locked_update_frames')}",
        f"- interaction_segments_count: {val.get('interaction_segments_count')}",
        f"- recovery_windows_count: {val.get('recovery_windows_count')}",
        f"- actual_swap_frames: {val.get('actual_swap_frames')}",
        f"- swap_blocked_by_recovery_window: {val.get('swap_blocked_by_recovery_window')}",
        f"- swap_blocked_by_uncertainty: {val.get('swap_blocked_by_uncertainty')}",
        f"- post_overlap_id_switch_suspect_frames: {val.get('post_overlap_id_switch_suspect_frames')}",
        f"- long_hold_static_frames: {val.get('long_hold_static_frames')}",
        f"- associated_overlay_frames: {val.get('associated_overlay_frames')}",
        "",
        "## Artifacts",
        "- `associated_overlay.mp4`",
        "- `raw_sam_overlay.mp4`",
        "- `debug_overlay.mp4`",
        "- `tracks.json`",
        "- `frame_decision_log.jsonl`",
        "- `interaction_segments_report.csv`",
        "",
    ]
    report.write_text("\n".join(lines), encoding="utf-8")
    return report


def _build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Stable ID association v6")
    p.add_argument("--frames-dir", required=True)
    p.add_argument("--masks-dir", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--keyframes-meta", type=Path, default=None)
    p.add_argument("--topk", type=int, default=2)
    p.add_argument("--alpha", type=float, default=0.35)
    p.add_argument("--no-export-overlays", action="store_true")
    p.add_argument("--overlay-fps", type=float, default=30.0)
    return p


if __name__ == "__main__":
    args = _build_argparser().parse_args()
    tracks = run_association_stable(
        Path(args.frames_dir),
        Path(args.masks_dir),
        Path(args.out_dir),
        keyframes_meta=args.keyframes_meta,
        topk=int(args.topk),
        alpha=float(args.alpha),
        export_overlays=not bool(args.no_export_overlays),
        overlay_fps=float(args.overlay_fps),
    )
    print(f"Saved: {tracks}")

