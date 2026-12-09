from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union

import cv2
import numpy as np


# Legacy 균등 추출: frame_000001.jpg
FRAME_RE_LEGACY = re.compile(r"^frame_(\d{6})\.(jpg|jpeg|png)$", re.IGNORECASE)
# keyframe_extractor: 000001_f000123_pre.jpg 또는 000001_f000000_merged_A.png 등
# (이유 문자열에 숫자·밑줄·접미 _A/_T 등이 붙어도 f000123만 프레임 인덱스로 사용)
FRAME_RE_KEY = re.compile(r"^(\d{6})_f(\d{6})_(.+)\.(jpg|jpeg|png)$", re.IGNORECASE)

MASK_RE_LEGACY = re.compile(r"^frame_(\d{6})_mask(\d{2})_s([0-9.]+)\.png$", re.IGNORECASE)
MASK_RE_KEY = re.compile(
    r"^(\d{6})_f(\d{6})_(.+)_mask(\d{2})_s([0-9.]+)\.png$",
    re.IGNORECASE,
)
# keyframe_extractor simple: keyframe_7_mask01_s0.85.png
MASK_RE_KEYFRAME_SIMPLE = re.compile(
    r"^(keyframe_\d+)_mask(\d{2})_s([0-9.]+)\.png$",
    re.IGNORECASE,
)

# recovery / cautious ID 합의용 최근 프레임 수 (deque maxlen)
RECOVERY_CANDIDATE_WINDOW = 3
# RECOVERY 직후 ID가 다음 키프레임 normal 매칭에 뒤집히는 것을 막기 위한 락·안정화
POST_RECOVERY_LOCK_KEYFRAMES = 5
RECOVERY_LOCK_SWITCH_MULT = 4.5
RECOVERY_LOCK_STRONG_SWAP_RATIO = 0.7
RECOVERY_LOCK_EXTRA_PEN = 0.85
RECOVERY_LOCK_STABLE_FRAMES_TO_RELEASE = 3
RECOVERY_LOCK_EXTEND_ON_BLOCK = 2
RECOVERY_LOCK_MAX_REMAINING = 14
PRE_OVERLAP_LOCK_FRAMES = 14
PRE_OVERLAP_DIST_RATIO = 0.16
PRE_OVERLAP_IOU_GROWTH = 0.012
SWAP_MARGIN = 20.0
MIN_CONSECUTIVE_SWAP = 3
STRONG_SWAP_MARGIN = 70.0
CONSERVATIVE_ASSOC_STATES = frozenset(
    {"near_touch", "merged", "sustained_overlap", "ambiguous"}
)
SAM_FRIENDLY_STATES = frozenset({"separated", "recovered", "approaching", "splitting"})
SWAP_ALLOWED_STATES = frozenset({"separated", "recovered", "splitting"})
RECOVERY_MATCH_STATES = frozenset({"splitting", "recovered", "separated"})
OVERLAP_EXIT_PREV_STATES = frozenset(
    {"near_touch", "sustained_overlap", "ambiguous", "merged", "approaching", "splitting"}
)
SWAP_BLOCK_STATES = frozenset(
    {"approaching", "near_touch", "merged", "sustained_overlap", "ambiguous", "splitting"}
)


def _meta_state(row: dict[str, Any]) -> str:
    return str(row.get("state") or "").strip().lower()


def _meta_reliability(row: dict[str, Any]) -> str:
    return str(row.get("reliability") or "").strip().upper()


def _is_conservative_association_state(row: dict[str, Any]) -> bool:
    return _meta_state(row) in CONSERVATIVE_ASSOC_STATES


def _is_thin_pen_det(d: Det) -> bool:
    return _det_aspect(d) >= 2.0


@dataclass
class Det:
    frame_idx: int
    det_rank: int  # 1..topk from SAM3 script (mask01, mask02)
    score: float
    mask: np.ndarray  # bool HxW
    bbox_xyxy: tuple[int, int, int, int]
    centroid_xy: tuple[float, float]
    area: int
    app_feat: np.ndarray  # normalized HSV histogram feature
    yellow_ratio: float
    magenta_ratio: float


def _bbox_from_mask(mask: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return (0, 0, 0, 0)
    x1, x2 = int(xs.min()), int(xs.max())
    y1, y2 = int(ys.min()), int(ys.max())
    return (x1, y1, x2, y2)


def _centroid_from_mask(mask: np.ndarray) -> tuple[float, float]:
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return (0.0, 0.0)
    return (float(xs.mean()), float(ys.mean()))


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    inter = float(np.logical_and(a, b).sum())
    if inter <= 0:
        return 0.0
    union = float(np.logical_or(a, b).sum())
    return inter / max(union, 1.0)


def _dist(c1: tuple[float, float], c2: tuple[float, float]) -> float:
    dx = c1[0] - c2[0]
    dy = c1[1] - c2[1]
    return float((dx * dx + dy * dy) ** 0.5)


def _appearance_feature(frame_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """HSV + masked RGB histogram (black vs beige pen discrimination)."""
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    m = mask.astype(bool)
    if m.sum() == 0:
        return np.zeros(48, dtype=np.float32)
    h = hsv[:, :, 0][m]
    s = hsv[:, :, 1][m]
    b_ch = frame_bgr[:, :, 0][m]
    g_ch = frame_bgr[:, :, 1][m]
    r_ch = frame_bgr[:, :, 2][m]
    h_hist, _ = np.histogram(h, bins=18, range=(0, 180))
    s_hist, _ = np.histogram(s, bins=6, range=(0, 256))
    r_hist, _ = np.histogram(r_ch, bins=8, range=(0, 256))
    g_hist, _ = np.histogram(g_ch, bins=8, range=(0, 256))
    b_hist, _ = np.histogram(b_ch, bins=8, range=(0, 256))
    feat = np.concatenate([h_hist, s_hist, r_hist, g_hist, b_hist]).astype(np.float32)
    norm = float(np.linalg.norm(feat))
    if norm > 1e-6:
        feat = feat / norm
    return feat


def _color_ratios(frame_bgr: np.ndarray, mask: np.ndarray) -> tuple[float, float]:
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    h = hsv[:, :, 0][mask]
    s = hsv[:, :, 1][mask]
    v = hsv[:, :, 2][mask]
    if h.size == 0:
        return (0.0, 0.0)
    sat_ok = s > 55
    val_ok = v > 40
    valid = sat_ok & val_ok
    if valid.sum() <= 0:
        return (0.0, 0.0)
    hv = h[valid]
    yellow = ((hv >= 18) & (hv <= 42)).sum()
    # pink/magenta 계열은 OpenCV HSV에서 대략 140~179 + 0~8 근처를 포함
    magenta = (((hv >= 140) & (hv <= 179)) | ((hv >= 0) & (hv <= 8))).sum()
    denom = float(max(1, hv.size))
    return (float(yellow) / denom, float(magenta) / denom)


def _appearance_cost(track_feat: Optional[np.ndarray], det_feat: np.ndarray) -> float:
    if track_feat is None or det_feat.size == 0:
        return 0.5
    sim = float(np.dot(track_feat, det_feat))
    sim = max(0.0, min(1.0, sim))
    return 1.0 - sim


def _parse_frames(frames_dir: Path) -> dict[int, Path]:
    out: dict[int, Path] = {}
    for name in os.listdir(frames_dir):
        m = FRAME_RE_LEGACY.match(name)
        if m:
            idx = int(m.group(1))
        else:
            m = FRAME_RE_KEY.match(name)
            if not m:
                continue
            # keyframe_extractor 형식에서 idx는 원본 영상 프레임 번호(fXXXXXX)로 써야 함
            idx = int(m.group(2))
        out[idx] = frames_dir / name
    return dict(sorted(out.items()))


def _mask_rank_score_from_filename(name: str) -> Optional[tuple[int, float]]:
    m = MASK_RE_LEGACY.match(name)
    if m:
        return int(m.group(2)), float(m.group(3))
    m = MASK_RE_KEY.match(name)
    if m:
        return int(m.group(4)), float(m.group(5))
    m = MASK_RE_KEYFRAME_SIMPLE.match(name)
    if m:
        return int(m.group(2)), float(m.group(3))
    return None


def _parse_masks(
    masks_dir: Path,
    stem_to_frame_idx: Optional[dict[str, int]] = None,
) -> dict[int, list[tuple[int, float, Path]]]:
    """
    Returns {frame_idx: [(rank, score, path), ...]} sorted by rank.
    """
    out: dict[int, list[tuple[int, float, Path]]] = {}
    for name in os.listdir(masks_dir):
        m = MASK_RE_LEGACY.match(name)
        if m:
            idx = int(m.group(1))
            rank = int(m.group(2))
            score = float(m.group(3))
        else:
            m = MASK_RE_KEY.match(name)
            if m:
                idx = int(m.group(2))
                rank = int(m.group(4))
                score = float(m.group(5))
            else:
                ms = MASK_RE_KEYFRAME_SIMPLE.match(name)
                if not ms or not stem_to_frame_idx:
                    continue
                stem = str(ms.group(1))
                if stem not in stem_to_frame_idx:
                    continue
                idx = int(stem_to_frame_idx[stem])
                rank = int(ms.group(2))
                score = float(ms.group(3))
        out.setdefault(idx, []).append((rank, score, masks_dir / name))
    for idx in list(out.keys()):
        out[idx].sort(key=lambda t: t[0])
    return out


def _load_det(frame_idx: int, rank: int, score: float, path: Path, frame_bgr: np.ndarray) -> Optional[Det]:
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None
    mask = img > 127
    if mask.sum() == 0:
        return None
    bbox = _bbox_from_mask(mask)
    cen = _centroid_from_mask(mask)
    app_feat = _appearance_feature(frame_bgr, mask)
    yellow_ratio, magenta_ratio = _color_ratios(frame_bgr, mask)
    return Det(
        frame_idx=frame_idx,
        det_rank=rank,
        score=score,
        mask=mask,
        bbox_xyxy=bbox,
        centroid_xy=cen,
        area=int(mask.sum()),
        app_feat=app_feat,
        yellow_ratio=yellow_ratio,
        magenta_ratio=magenta_ratio,
    )


def _det_aspect(d: Det) -> float:
    x1, y1, x2, y2 = d.bbox_xyxy
    bw = max(1.0, float(x2 - x1 + 1))
    bh = max(1.0, float(y2 - y1 + 1))
    return max(bh / bw, bw / bh)


class KalmanCV2D:
    """상수 속도 모델: 상태 [cx, cy, vx, vy]. centroid 측정만 사용."""

    def __init__(self) -> None:
        self.x = np.zeros(4, dtype=np.float64)
        self.P = np.eye(4, dtype=np.float64) * 500.0
        self.ready = False

    def init(self, cx: float, cy: float) -> None:
        self.x = np.array([cx, cy, 0.0, 0.0], dtype=np.float64)
        self.P = np.eye(4, dtype=np.float64) * 400.0
        self.ready = True

    def copy_state(self) -> KalmanCV2D:
        o = KalmanCV2D()
        o.x = self.x.copy()
        o.P = self.P.copy()
        o.ready = self.ready
        return o

    def predict(self, dt: float, *, q_scale: float = 1.0, p_inflate: float = 1.0) -> None:
        if not self.ready:
            return
        dt_f = float(max(dt, 1e-6))
        F = np.array(
            [[1.0, 0.0, dt_f, 0.0], [0.0, 1.0, 0.0, dt_f], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]],
            dtype=np.float64,
        )
        qs = float(max(0.28, min(float(q_scale), 6.0)))
        q_pos = ((0.08 * dt_f) * qs) ** 2
        q_vel = ((0.06 * dt_f) * qs) ** 2
        Q = np.diag([q_pos, q_pos, q_vel, q_vel]).astype(np.float64)
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + Q
        pi = float(max(1.0, min(float(p_inflate), 2.05)))
        if pi > 1.0005:
            self.P *= pi

    def state_xy(self) -> tuple[float, float]:
        return float(self.x[0]), float(self.x[1])

    def velocity_xy(self) -> tuple[float, float]:
        return float(self.x[2]), float(self.x[3])

    def update(self, cx: float, cy: float, *, r_meas: float = 9.0) -> None:
        if not self.ready:
            self.init(cx, cy)
            return
        z = np.array([cx, cy], dtype=np.float64)
        H = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]], dtype=np.float64)
        r = float(max(2.5, min(float(r_meas), 120.0)))
        R = np.eye(2, dtype=np.float64) * r
        y = z - H @ self.x
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.inv(S)
        self.x = self.x + K @ y
        I = np.eye(4, dtype=np.float64)
        self.P = (I - K @ H) @ self.P

    def weak_update(self, cx: float, cy: float, *, r_scale: float = 48.0) -> None:
        """OpenCV 등 약한 관측: 큰 R으로 Kalman drift만 완만히 줄임(ID 확정용 아님)."""
        if not self.ready:
            self.init(cx, cy)
            return
        z = np.array([cx, cy], dtype=np.float64)
        H = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]], dtype=np.float64)
        R = np.eye(2, dtype=np.float64) * (9.0 * float(r_scale))
        y = z - H @ self.x
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.inv(S)
        self.x = self.x + K @ y
        I = np.eye(4, dtype=np.float64)
        self.P = (I - K @ H) @ self.P


def _kalman_adaptive_params(
    row: dict[str, Any],
    *,
    lc1: Optional[tuple[float, float]],
    lc2: Optional[tuple[float, float]],
    kf_preds: tuple[tuple[float, float], tuple[float, float]],
    fragile_streak: int,
    frame_diag: float,
) -> tuple[float, float, float, bool]:
    """
    (q_scale, p_inflate, r_meas_strong, high_motion).
    motion_score·direction_change·최근 중심-예측 차·fragile 구간 길이로 Q·P·강관측 R을 조절.
    """
    ms = float(row.get("motion_score") or 0.0)
    dc = float(row.get("direction_change") or 0.0)
    shift_n = 0.0
    for lc, pr in ((lc1, kf_preds[0]), (lc2, kf_preds[1])):
        if lc is not None:
            shift_n = max(shift_n, _dist(lc, pr) / max(frame_diag, 1e-6))
    fs = int(max(0, min(int(fragile_streak), 24)))
    q = 1.0
    if ms < 2.5:
        q *= 0.55
    elif ms < 9.0:
        q *= 1.0
    else:
        q *= 1.78
    if dc > 28.0:
        q *= 1.52
    elif dc > 14.0:
        q *= 1.2
    if shift_n > 0.045:
        q *= 1.0 + 5.5 * min(shift_n, 0.14)
    q *= 1.0 + 0.1 * fs
    q = float(min(max(q, 0.32), 5.2))
    p_inflate = 1.0 + 0.038 * fs
    if fs >= 4:
        p_inflate += 0.055 * min(fs - 3, 10)
    p_inflate = float(min(p_inflate, 1.82))
    high_motion = bool(ms >= 10.0 or shift_n >= 0.085 or dc >= 22.0)
    if high_motion:
        r_meas = 26.0 if ms < 14.0 else 32.0
    else:
        r_meas = 9.0
    return q, p_inflate, r_meas, high_motion


def _match_two_tracks_to_two_dets(
    kf_xy: tuple[tuple[float, float], tuple[float, float]],
    feats: tuple[Optional[np.ndarray], Optional[np.ndarray]],
    last_masks: tuple[Optional[np.ndarray], Optional[np.ndarray]],
    left_det: Det,
    right_det: Det,
    frame_diag: float,
    *,
    w_dist: float = 1.0,
    w_iou: float = 0.28,
    w_app: float = 0.18,
    switch_penalty: float = 0.22,
    swap_margin: float = 0.035,
    crossed_bonus: float = -0.04,
) -> tuple[Det, Det, float, float]:
    """
    두 트랙을 현재 좌/우 검출 두 개와 매칭.
    매칭 1: (ID1=left_det, ID2=right_det), 매칭 2: 스왑(+ switch_penalty).
    crossed: 이전에 ID1이 ID2보다 왼쪽이었는데 지금 centroid 순서가 뒤집힌 경우 스왑 쪽 비용 소폭 감소(실제 교차).
    """
    (cx1_pred, cy1_pred), (cx2_pred, cy2_pred) = kf_xy
    f1, f2 = feats
    m1, m2 = last_masks

    def slice_cost(px: float, py: float, prev_mask: Optional[np.ndarray], ft: Optional[np.ndarray], det: Det) -> float:
        d = _dist((px, py), det.centroid_xy) / max(frame_diag, 1e-6)
        iou_term = (1.0 - _iou(prev_mask, det.mask)) if prev_mask is not None else 0.35
        return w_dist * d + w_iou * iou_term + w_app * _appearance_cost(ft, det.app_feat)

    c_aligned = slice_cost(cx1_pred, cy1_pred, m1, f1, left_det) + slice_cost(cx2_pred, cy2_pred, m2, f2, right_det)
    c_swapped = slice_cost(cx1_pred, cy1_pred, m1, f1, right_det) + slice_cost(cx2_pred, cy2_pred, m2, f2, left_det)
    c_swapped += switch_penalty
    # 초기값은 보통 왼쪽=ID1, 오른쪽=ID2 예측. 예측 x가 뒤집히면 교차 가능성 높음 → 스왑 가중 소폭 완화
    if cx1_pred > cx2_pred:
        c_swapped += crossed_bonus
    if (c_swapped + swap_margin) < c_aligned:
        return right_det, left_det, c_aligned, c_swapped
    return left_det, right_det, c_aligned, c_swapped


def _ema_feat(prev: Optional[np.ndarray], obs: np.ndarray, alpha: float = 0.15) -> np.ndarray:
    if prev is None:
        out = obs.astype(np.float32).copy()
    else:
        out = (1.0 - alpha) * prev.astype(np.float32) + alpha * obs.astype(np.float32)
    n = float(np.linalg.norm(out))
    if n > 1e-6:
        out = out / n
    return out


def _assign_two_by_prediction(
    pred1: tuple[float, float],
    pred2: tuple[float, float],
    det_a: Det,
    det_b: Det,
    *,
    feat1: Optional[np.ndarray] = None,
    feat2: Optional[np.ndarray] = None,
    w_dist: float = 1.0,
    w_app: float = 0.20,
) -> tuple[Det, Det]:
    """좌/우 정렬에 의존하지 않는 2x2 예측기반 할당."""
    c11 = w_dist * _dist(pred1, det_a.centroid_xy) + w_dist * _dist(pred2, det_b.centroid_xy)
    c11 += w_app * (_appearance_cost(feat1, det_a.app_feat) + _appearance_cost(feat2, det_b.app_feat))
    c12 = w_dist * _dist(pred1, det_b.centroid_xy) + w_dist * _dist(pred2, det_a.centroid_xy)
    c12 += w_app * (_appearance_cost(feat1, det_b.app_feat) + _appearance_cost(feat2, det_a.app_feat))
    if c11 <= c12:
        return det_a, det_b
    return det_b, det_a


def _assignment_margin(
    pred1: tuple[float, float],
    pred2: tuple[float, float],
    det_a: Det,
    det_b: Det,
    *,
    feat1: Optional[np.ndarray] = None,
    feat2: Optional[np.ndarray] = None,
    w_dist: float = 1.0,
    w_app: float = 0.20,
) -> tuple[Det, Det, float]:
    """예측기반 2x2 할당과 두 해의 비용 차이(margin)를 함께 반환."""
    c11 = w_dist * _dist(pred1, det_a.centroid_xy) + w_dist * _dist(pred2, det_b.centroid_xy)
    c11 += w_app * (_appearance_cost(feat1, det_a.app_feat) + _appearance_cost(feat2, det_b.app_feat))
    c12 = w_dist * _dist(pred1, det_b.centroid_xy) + w_dist * _dist(pred2, det_a.centroid_xy)
    c12 += w_app * (_appearance_cost(feat1, det_b.app_feat) + _appearance_cost(feat2, det_a.app_feat))
    if c11 <= c12:
        return det_a, det_b, (c12 - c11)
    return det_b, det_a, (c11 - c12)


def _bbox_iou_xyxy(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inter = float(iw * ih)
    if inter <= 0:
        return 0.0
    ua = float((ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter)
    return inter / max(ua, 1.0)


def _area_change_cost(prev_area: Optional[int], cur_area: int) -> float:
    if prev_area is None or prev_area <= 0 or cur_area <= 0:
        return 0.5
    r = float(cur_area) / float(prev_area)
    r = max(1e-4, min(r, 1e4))
    return float(abs(np.log(r)))


def _pair_cost_matrix(
    ctx: _LegacyCtx,
    cand0: Det,
    cand1: Det,
    frame_diag: float,
    *,
    frame_gap: int,
) -> tuple[float, float, float]:
    """
    Return (keep_cost, swap_cost, cost_margin=swap-keep).
    keep: ID1<-cand0, ID2<-cand1
    swap: ID1<-cand1, ID2<-cand0
    No appearance/color terms (black pen case).
    """
    p1 = ctx.kf1.state_xy() if ctx.kf1.ready else cand0.centroid_xy
    p2 = ctx.kf2.state_xy() if ctx.kf2.ready else cand1.centroid_xy
    v1x, v1y = ctx.kf1.velocity_xy() if ctx.kf1.ready else (0.0, 0.0)
    v2x, v2y = ctx.kf2.velocity_xy() if ctx.kf2.ready else (0.0, 0.0)
    dt = float(max(1, int(frame_gap)))
    pred1 = (p1[0] + v1x * dt, p1[1] + v1y * dt)
    pred2 = (p2[0] + v2x * dt, p2[1] + v2y * dt)

    prev1 = ctx.last_det1.centroid_xy if ctx.last_det1 is not None else p1
    prev2 = ctx.last_det2.centroid_xy if ctx.last_det2 is not None else p2
    prev_area1 = int(ctx.last_det1.area) if ctx.last_det1 is not None else None
    prev_area2 = int(ctx.last_det2.area) if ctx.last_det2 is not None else None
    prev_bb1 = ctx.last_det1.bbox_xyxy if ctx.last_det1 is not None else (0, 0, 0, 0)
    prev_bb2 = ctx.last_det2.bbox_xyxy if ctx.last_det2 is not None else (0, 0, 0, 0)

    def one_cost(prev_c, pred_c, prev_bb, prev_area, det: Det) -> float:
        d_prev = _dist(prev_c, det.centroid_xy) / max(frame_diag, 1e-6)
        d_pred = _dist(pred_c, det.centroid_xy) / max(frame_diag, 1e-6)
        iou = _bbox_iou_xyxy(prev_bb, det.bbox_xyxy)
        area_c = _area_change_cost(prev_area, det.area)
        # gap: if sparse, trust pred more
        gap_w = min(3.0, 1.0 + 0.15 * max(0, int(frame_gap) - 1))
        return (0.55 * d_prev) + (0.75 * gap_w * d_pred) + (0.45 * (1.0 - iou)) + (0.18 * area_c)

    keep = one_cost(prev1, pred1, prev_bb1, prev_area1, cand0) + one_cost(prev2, pred2, prev_bb2, prev_area2, cand1)
    swap = one_cost(prev1, pred1, prev_bb1, prev_area1, cand1) + one_cost(prev2, pred2, prev_bb2, prev_area2, cand0)
    return float(keep), float(swap), float(swap - keep)


def _dets_for_locked_ranks(
    det_a: Det,
    det_b: Det,
    locked_id1_rank: int,
    locked_id2_rank: int,
) -> tuple[Optional[Det], Optional[Det]]:
    by_r = {int(d.det_rank): d for d in (det_a, det_b)}
    d1 = by_r.get(int(locked_id1_rank))
    d2 = by_r.get(int(locked_id2_rank))
    if d1 is None or d2 is None:
        return None, None
    return d1, d2


def _recovery_lock_assignment_costs(
    pred1: tuple[float, float],
    pred2: tuple[float, float],
    lock_d1: Det,
    lock_d2: Det,
    feat1: Optional[np.ndarray],
    feat2: Optional[np.ndarray],
    *,
    switch_penalty: float,
) -> tuple[float, float]:
    """(keep_cost, swap_cost) — keep: ID1<-lock_d1, ID2<-lock_d2 / swap: 반대 + switch_penalty."""
    w_dist, w_app = 1.0, 0.2
    c_keep = w_dist * _dist(pred1, lock_d1.centroid_xy) + w_dist * _dist(pred2, lock_d2.centroid_xy)
    c_keep += w_app * (_appearance_cost(feat1, lock_d1.app_feat) + _appearance_cost(feat2, lock_d2.app_feat))
    c_swap = w_dist * _dist(pred1, lock_d2.centroid_xy) + w_dist * _dist(pred2, lock_d1.centroid_xy)
    c_swap += w_app * (_appearance_cost(feat1, lock_d2.app_feat) + _appearance_cost(feat2, lock_d1.app_feat))
    c_swap += float(switch_penalty)
    return float(c_keep), float(c_swap)


def _apply_post_recovery_rank_lock(
    ctx: _LegacyCtx,
    det_a: Det,
    det_b: Det,
    assigned1: Optional[Det],
    assigned2: Optional[Det],
    preds: tuple[tuple[float, float], tuple[float, float]],
    frame_diag: float,
    *,
    frames_since_recovery_start: int,
    frame_idx: int,
) -> tuple[Optional[Det], Optional[Det], bool, float, float, bool]:
    """
    post_recovery_lock 동안 det_rank 기준 locked assignment 유지.
    반환: (a1, a2, swap_candidate_blocked, keep_cost, swap_cost, id_switch_allowed)
    """
    if (
        ctx.post_recovery_lock_remaining <= 0
        or ctx.locked_id1_det_rank is None
        or ctx.locked_id2_det_rank is None
        or assigned1 is None
        or assigned2 is None
    ):
        return assigned1, assigned2, False, 0.0, 0.0, True
    ld1, ld2 = _dets_for_locked_ranks(det_a, det_b, ctx.locked_id1_det_rank, ctx.locked_id2_det_rank)
    if ld1 is None or ld2 is None:
        return assigned1, assigned2, False, 0.0, 0.0, True
    base_pen = 0.22 * float(RECOVERY_LOCK_SWITCH_MULT)
    c_keep, c_swap = _recovery_lock_assignment_costs(
        preds[0], preds[1], ld1, ld2, ctx.track_feat1, ctx.track_feat2, switch_penalty=base_pen
    )
    match_lock = int(assigned1.det_rank) == int(ld1.det_rank) and int(assigned2.det_rank) == int(ld2.det_rank)
    if match_lock:
        return assigned1, assigned2, False, c_keep, c_swap, True
    strong_allow = (c_swap + float(RECOVERY_LOCK_EXTRA_PEN)) < (c_keep * float(RECOVERY_LOCK_STRONG_SWAP_RATIO))
    if strong_allow:
        return assigned1, assigned2, False, c_keep, c_swap, True
    if 0 < frames_since_recovery_start <= 3:
        print(
            f"[recovery_lock] frame={frame_idx} swap_candidate_blocked "
            f"keep_cost={c_keep:.4f} swap_cost={c_swap:.4f} (lock ranks {ctx.locked_id1_det_rank},{ctx.locked_id2_det_rank})"
        )
    return ld1, ld2, True, c_keep, c_swap, False


def _overlay(frame_bgr: np.ndarray, mask: np.ndarray, color_bgr: tuple[int, int, int], alpha: float) -> np.ndarray:
    overlay = frame_bgr.copy()
    layer = np.zeros_like(frame_bgr, dtype=np.uint8)
    layer[mask] = color_bgr
    return cv2.addWeighted(overlay, 1.0, layer, alpha, 0)


def _draw_label(img: np.ndarray, text: str, xy: tuple[int, int], color_bgr: tuple[int, int, int]) -> None:
    x, y = xy
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color_bgr, 1, cv2.LINE_AA)


def _resolve_frame_path(frames_dir: Path, filename: str) -> Optional[Path]:
    p = frames_dir / filename
    if p.is_file():
        return p
    stem = Path(filename).stem
    for ext in (".png", ".jpg", ".jpeg", ".PNG", ".JPG", ".JPEG"):
        q = frames_dir / f"{stem}{ext}"
        if q.is_file():
            return q
    return None


def _count_masks_on_disk(masks_dir: Path, stem: str) -> int:
    return len(list(masks_dir.glob(f"{stem}_mask*_s*.png")))


def _load_sam_keyframes_from_meta(meta_path: Path) -> list[dict[str, Any]]:
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    rows = data.get("sam_keyframes")
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"sam_keyframes 목록이 없습니다: {meta_path}")
    # CRITICAL: order by original frame_idx (not filename / keyframe_index string order)
    rows_sorted = sorted(rows, key=lambda r: (int(r.get("frame_idx", 0)), int(r.get("keyframe_index", 0))))
    return rows_sorted


def _meta_id_update_allowed(row: dict[str, Any]) -> Union[bool, str]:
    v = row.get("id_update_allowed", True)
    if isinstance(v, bool):
        return v
    if v is True or v is False:
        return bool(v)
    s = str(v).lower()
    if s == "true":
        return True
    if s == "false":
        return False
    if s == "cautious":
        return "cautious"
    return v


def _meta_allows_sam_update(row: dict[str, Any]) -> bool:
    ia = _meta_id_update_allowed(row)
    if ia is False:
        return False
    if ia == "cautious":
        return _meta_state(row) not in CONSERVATIVE_ASSOC_STATES
    return True


def _meta_object_bboxes(row: dict[str, Any]) -> list[tuple[int, int, int, int]]:
    out: list[tuple[int, int, int, int]] = []
    objs = row.get("objects")
    if not isinstance(objs, list):
        return out
    for o in objs:
        if not isinstance(o, dict):
            continue
        bb = o.get("bbox")
        if isinstance(bb, (list, tuple)) and len(bb) >= 4:
            x, y, bw, bh = int(bb[0]), int(bb[1]), int(bb[2]), int(bb[3])
            out.append((x, y, x + max(0, bw), y + max(0, bh)))
    return out


def _centroid_from_box(box: tuple[int, int, int, int]) -> tuple[float, float]:
    x1, y1, x2, y2 = box
    return (0.5 * (x1 + x2), 0.5 * (y1 + y2))


def _meta_centroids_from_row(row: dict[str, Any], max_n: int = 2) -> list[tuple[float, float]]:
    """objects[].center 우선, 없으면 bbox 중심."""
    out: list[tuple[float, float]] = []
    objs = row.get("objects")
    if not isinstance(objs, list):
        return out
    for o in objs[:max_n]:
        if not isinstance(o, dict):
            continue
        c = o.get("center")
        if isinstance(c, (list, tuple)) and len(c) >= 2:
            out.append((float(c[0]), float(c[1])))
            continue
        bb = o.get("bbox")
        if isinstance(bb, (list, tuple)) and len(bb) >= 4:
            x, y, bw, bh = int(bb[0]), int(bb[1]), int(bb[2]), int(bb[3])
            out.append(_centroid_from_box((x, y, x + max(0, bw), y + max(0, bh))))
    return out


def _match_two_obs_to_preds(
    p1: tuple[float, float],
    p2: tuple[float, float],
    oa: tuple[float, float],
    ob: tuple[float, float],
) -> tuple[tuple[float, float], tuple[float, float]]:
    """예측 위치에 가깝게 obs를 ID1/ID2 순으로 배치(ID 스왑 방지)."""
    if _dist(p1, oa) + _dist(p2, ob) <= _dist(p1, ob) + _dist(p2, oa):
        return oa, ob
    return ob, oa


def _rel_anchor_term(
    rel_c: Optional[tuple[float, float]],
    rel_v: Optional[tuple[float, float]],
    det: Det,
    frame_diag: float,
) -> float:
    """겹치기 전 신뢰 프레임 앵커·속도와의 연속성 비용."""
    if rel_c is None:
        return 0.0
    d = _dist(rel_c, det.centroid_xy) / max(frame_diag, 1e-6)
    vm = np.array(
        [det.centroid_xy[0] - rel_c[0], det.centroid_xy[1] - rel_c[1]],
        dtype=np.float64,
    )
    if rel_v is None or (abs(rel_v[0]) < 1e-9 and abs(rel_v[1]) < 1e-9):
        return 0.14 * d
    vv = np.array([rel_v[0], rel_v[1]], dtype=np.float64)
    nv, nm = float(np.linalg.norm(vv)), float(np.linalg.norm(vm))
    if nv < 1e-6 or nm < 1e-6:
        turn = 0.0
    else:
        turn = 1.0 - float(np.clip(np.dot(vv, vm) / (nv * nm), -1.0, 1.0))
    return 0.14 * d + 0.11 * turn


def _recovery_pair_assign(
    kf1: KalmanCV2D,
    kf2: KalmanCV2D,
    last_d1: Optional[Det],
    last_d2: Optional[Det],
    det_a: Det,
    det_b: Det,
    preds: tuple[tuple[float, float], tuple[float, float]],
    feat1: Optional[np.ndarray],
    feat2: Optional[np.ndarray],
    frame_diag: float,
    *,
    rel_c1: Optional[tuple[float, float]] = None,
    rel_c2: Optional[tuple[float, float]] = None,
    rel_v1: Optional[tuple[float, float]] = None,
    rel_v2: Optional[tuple[float, float]] = None,
    appearance_weight: float = 0.04,
    swap_penalty: float = 0.34,
    dt: float = 1.0,
    meta_cts: Optional[list[tuple[float, float]]] = None,
    w_ocv: float = 0.11,
) -> tuple[Det, Det, float, float]:
    """복구·신중 매칭: motion·앵커·연속성 우선, appearance는 보조. (det_a,det_b 순), (c11,c12) 비용 반환."""
    p1, p2 = preds
    v1x, v1y = kf1.velocity_xy()
    v2x, v2y = kf2.velocity_xy()
    dt_f = float(max(dt, 1e-6))

    def ocv_term(det: Det) -> float:
        if not meta_cts or len(meta_cts) < 1:
            return 0.0
        cx, cy = det.centroid_xy
        dmin = min(_dist((cx, cy), ct) for ct in meta_cts[:2]) / max(frame_diag, 1e-6)
        return dmin

    def cont_cost(
        pred: tuple[float, float],
        vx: float,
        vy: float,
        last_c: Optional[tuple[float, float]],
        det: Det,
    ) -> float:
        lc = last_c if last_c is not None else pred
        move = np.array([det.centroid_xy[0] - lc[0], det.centroid_xy[1] - lc[1]], dtype=np.float64)
        vel = np.array([vx, vy], dtype=np.float64)
        nv = float(np.linalg.norm(vel))
        nm = float(np.linalg.norm(move))
        if nv < 1e-3 or nm < 1e-3:
            turn = 0.0
        else:
            turn = 1.0 - float(np.clip(np.dot(vel, move) / (nv * nm), -1.0, 1.0))
        dist = _dist(pred, det.centroid_xy) / max(frame_diag, 1e-6)
        ideal = np.array([vx * dt_f, vy * dt_f], dtype=np.float64)
        acc = float(np.linalg.norm(move - ideal)) / max(frame_diag * 0.06, 1e-6)
        acc = min(acc, 4.0)
        return dist + 0.26 * turn + 0.09 * acc

    lc1 = last_d1.centroid_xy if last_d1 is not None else None
    lc2 = last_d2.centroid_xy if last_d2 is not None else None
    w_app = float(appearance_weight)
    swap_pen = float(swap_penalty)
    c11 = cont_cost(p1, v1x, v1y, lc1, det_a) + cont_cost(p2, v2x, v2y, lc2, det_b)
    c11 += w_app * (_appearance_cost(feat1, det_a.app_feat) + _appearance_cost(feat2, det_b.app_feat))
    c11 += _rel_anchor_term(rel_c1, rel_v1, det_a, frame_diag) + _rel_anchor_term(rel_c2, rel_v2, det_b, frame_diag)
    c11 += w_ocv * (ocv_term(det_a) + ocv_term(det_b))
    c12 = cont_cost(p1, v1x, v1y, lc1, det_b) + cont_cost(p2, v2x, v2y, lc2, det_a)
    c12 += swap_pen + w_app * (_appearance_cost(feat1, det_b.app_feat) + _appearance_cost(feat2, det_a.app_feat))
    c12 += _rel_anchor_term(rel_c1, rel_v1, det_b, frame_diag) + _rel_anchor_term(rel_c2, rel_v2, det_a, frame_diag)
    c12 += w_ocv * (ocv_term(det_b) + ocv_term(det_a))
    if c11 <= c12:
        return det_a, det_b, c11, c12
    return det_b, det_a, c11, c12


def _sam_retry_by_frame_idx(rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        fi = int(r.get("frame_idx", -1))
        if fi < 0:
            continue
        mi = int(r.get("mask_count_initial", 0) or 0)
        mf = int(r.get("mask_count_after_retry", mi) or 0)
        out[fi] = {
            "initial_mask_count": mi,
            "final_mask_count": mf,
            "retry_used": bool(r.get("retry_used")),
            "retry_type": str(r.get("retry_type") or "none"),
        }
    return out


def _nearest_meta_dist(
    cx: float,
    cy: float,
    meta_boxes: list[tuple[int, int, int, int]],
    meta_cts: list[tuple[float, float]],
) -> float:
    if meta_cts:
        return min(_dist((cx, cy), ct) for ct in meta_cts)
    if meta_boxes:
        best = 1e18
        for x1, y1, x2, y2 in meta_boxes:
            mx = 0.5 * (x1 + x2)
            my = 0.5 * (y1 + y2)
            best = min(best, _dist((cx, cy), (mx, my)))
        return best
    return 0.0


def _mask_quality_for_det(
    d: Det,
    *,
    frame_diag: float,
    frame_area: float,
    meta_boxes: list[tuple[int, int, int, int]],
    meta_cts: list[tuple[float, float]],
    kf_preds: tuple[tuple[float, float], tuple[float, float]],
    last_c1: Optional[tuple[float, float]],
    last_c2: Optional[tuple[float, float]],
    high_motion: bool = False,
) -> tuple[str, dict[str, Any]]:
    """
    valid | low_confidence | rejected.
    far_from_kalman / far_from_opencv are NEVER hard-reject alone (cost penalty only).
  Pen-like thin masks stay usable even when Kalman prediction is far.
    """
    area_ratio = float(d.area) / max(frame_area, 1.0)
    aspect = _det_aspect(d)
    cx, cy = d.centroid_xy
    x1, y1, x2, y2 = d.bbox_xyxy
    bw = max(1, x2 - x1 + 1)
    bh = max(1, y2 - y1 + 1)
    bbox_aspect = max(bh / float(bw), bw / float(bh))

    dk = min(_dist((cx, cy), kf_preds[0]), _dist((cx, cy), kf_preds[1])) / max(frame_diag, 1e-6)
    dmeta = _nearest_meta_dist(cx, cy, meta_boxes, meta_cts) / max(frame_diag, 1e-6) if (meta_boxes or meta_cts) else 0.0

    cont = 1e18
    if last_c1 is not None:
        cont = min(cont, _dist((cx, cy), last_c1) / max(frame_diag, 1e-6))
    if last_c2 is not None:
        cont = min(cont, _dist((cx, cy), last_c2) / max(frame_diag, 1e-6))

    thin_pen = aspect >= 1.8 or bbox_aspect >= 1.8
    reasons: list[str] = []
    hard = False
    min_area = 0.00006 if thin_pen else 0.0004
    max_area = 0.55 if thin_pen else 0.40

    # Hard reject: obvious non-pen blobs only (hand/arm/background)
    if not thin_pen and bbox_aspect < 1.12 and area_ratio > 0.12:
        reasons.append("blobby_bbox")
        hard = True
    if area_ratio > max_area:
        reasons.append("area_ratio_huge")
        hard = True
    if not thin_pen and area_ratio < min_area:
        reasons.append("area_ratio_tiny")
        hard = True

    far_from_kalman = dk > (0.55 if high_motion else (0.42 if thin_pen else 0.32))
    far_from_opencv = bool((meta_boxes or meta_cts) and dmeta > 0.35)

    if far_from_kalman:
        reasons.append("far_from_kalman_penalty")
    if far_from_opencv:
        reasons.append("far_from_opencv_penalty")
    if last_c1 is not None and last_c2 is not None and cont > 0.55:
        reasons.append("jump_continuity_penalty")

    diag = {
        "area_ratio": float(area_ratio),
        "mask_aspect": float(aspect),
        "bbox_aspect": float(bbox_aspect),
        "thin_pen": bool(thin_pen),
        "dist_kalman_norm": float(dk),
        "dist_opencv_norm": float(dmeta),
        "continuity_norm": float(cont) if cont < 1e17 else None,
        "far_from_kalman": bool(far_from_kalman),
        "far_from_opencv": bool(far_from_opencv),
        "reasons": reasons,
    }
    if hard:
        return "rejected", diag
    if reasons:
        return "low_confidence", diag
    return "valid", diag


def _assoc_mode_for_counts(
    initial_m: int,
    final_m: int,
    prev_mode: Optional[str],
) -> tuple[str, str]:
    """
    (association_mode, retry_result 문자열).
    OpenCV fallback는 호출부에서 최우선 처리.
    """
    rr = f"{int(initial_m)}->{int(final_m)}"
    fm = int(final_m)
    if fm == 0:
        return "predict_only", rr
    if fm == 1:
        return "group_occlusion", rr
    fragile = prev_mode in (
        "predict_only",
        "group_occlusion",
        "opencv_fallback",
        "cautious_update",
        "recovery_stabilizing",
    )
    came_up = int(initial_m) < 2
    if came_up and fragile:
        return "recovery_matching", rr
    if came_up:
        return "cautious_update", rr
    if fragile:
        return "recovery_matching", rr
    return "normal_update", rr


@dataclass
class _LegacyCtx:
    kf1: KalmanCV2D = field(default_factory=KalmanCV2D)
    kf2: KalmanCV2D = field(default_factory=KalmanCV2D)
    track_feat1: Optional[np.ndarray] = None
    track_feat2: Optional[np.ndarray] = None
    last_mask1: Optional[np.ndarray] = None
    last_mask2: Optional[np.ndarray] = None
    last_det1: Optional[Det] = None
    last_det2: Optional[Det] = None
    prev_processed_idx: Optional[int] = None
    single_det_gate_ratio: float = 0.86
    swap_vote_streak: int = 0
    min_swap_commit: int = 5
    occlusion_hold_frames: int = 0
    min_area_balance: float = 0.22
    close_pair_iou_thr: float = 0.02
    close_pair_dist_ratio_thr: float = 0.14
    cooldown_after_close: int = 8
    close_cooldown: int = 0
    recovery_lock_frames: int = 10
    recovery_lock: int = 0
    recovery_anchor1: Optional[tuple[float, float]] = None
    recovery_anchor2: Optional[tuple[float, float]] = None
    fragile_streak: int = 0
    recovery_delta_ring: deque = field(default_factory=lambda: deque(maxlen=RECOVERY_CANDIDATE_WINDOW))
    post_recovery_lock_remaining: int = 0
    locked_id1_det_rank: Optional[int] = None
    locked_id2_det_rank: Optional[int] = None
    recovery_lock_start_frame_idx: Optional[int] = None
    recovery_lock_confidence: float = 0.0
    post_recovery_stable_streak: int = 0
    recovery_matching_cost_buffer: deque = field(default_factory=lambda: deque(maxlen=RECOVERY_CANDIDATE_WINDOW))
    last_recovery_lock_swap_blocked: bool = False
    last_recovery_lock_keep_cost: float = 0.0
    last_recovery_lock_swap_cost: float = 0.0
    last_recovery_lock_id_switch_allowed: bool = True
    last_recovery_lock_crossed: bool = False
    pre_overlap_lock_remaining: int = 0
    pre_lock_id1_det_rank: Optional[int] = None
    pre_lock_id2_det_rank: Optional[int] = None
    prev_pair_dist_ratio: Optional[float] = None
    prev_pair_iou: Optional[float] = None
    sam2_stable_streak: int = 0
    swap_streak: int = 0
    last_assignment: str = "keep"  # keep | swap
    prev_meta_state: Optional[str] = None


def _collect_usable_dets(
    scored: list[tuple[Det, str, dict[str, Any]]],
    row: dict[str, Any],
) -> list[Det]:
    """valid + (separated/recovered thin-pen low_confidence)."""
    conservative = _is_conservative_association_state(row)
    state = _meta_state(row)
    out: list[Det] = []
    for d, lab, _info in scored:
        if lab == "valid":
            out.append(d)
        elif (
            not conservative
            and state in SAM_FRIENDLY_STATES
            and lab == "low_confidence"
            and _is_thin_pen_det(d)
        ):
            out.append(d)
    out.sort(key=lambda z: (-float(z.score), -z.area))
    return out[:2]


def _soft_penalty_only_reasons(info: dict[str, Any]) -> bool:
    reasons = set(info.get("reasons") or [])
    if not reasons:
        return True
    allowed = {
        "far_from_kalman_penalty",
        "far_from_opencv_penalty",
        "jump_continuity_penalty",
    }
    return reasons <= allowed


def _ensure_two_usable_candidates(
    scored: list[tuple[Det, str, dict[str, Any]]],
    dets_pre: list[Det],
    mask_count: int,
) -> tuple[list[Det], dict[str, int]]:
    """mc>=2이면 Kalman gate만으로 valid=0이 되지 않도록 최소 2개 후보 유지."""
    stats = {
        "valid_masks_before_kalman_gate": 0,
        "valid_masks_after_kalman_gate": 0,
        "far_kalman_penalty_only": 0,
        "forced_from_raw": 0,
    }
    out: list[Det] = []
    seen: set[int] = set()
    for d, lab, info in scored:
        if lab in ("valid", "low_confidence"):
            stats["valid_masks_before_kalman_gate"] += 1
            if int(d.det_rank) not in seen:
                out.append(d)
                seen.add(int(d.det_rank))
        elif lab == "rejected" and _soft_penalty_only_reasons(info):
            stats["far_kalman_penalty_only"] += 1
            if int(d.det_rank) not in seen:
                out.append(d)
                seen.add(int(d.det_rank))
    stats["valid_masks_after_kalman_gate"] = len(out)
    if mask_count >= 2 and len(out) < 2 and len(dets_pre) >= 2:
        for d in sorted(dets_pre, key=lambda z: (-float(z.score), -z.area)):
            if int(d.det_rank) not in seen:
                out.append(d)
                seen.add(int(d.det_rank))
            if len(out) >= 2:
                stats["forced_from_raw"] = 1
                break
    out.sort(key=lambda z: (-float(z.score), -z.area))
    return out[:2], stats


def _assign_by_id_continuity(
    ctx: _LegacyCtx,
    cand0: Det,
    cand1: Det,
) -> tuple[Det, Det]:
    """이전 ID1/ID2 위치에 가까운 후보를 ID1/ID2에 매핑 (mask_rank 무관)."""
    ld1, ld2 = ctx.last_det1, ctx.last_det2
    if ld1 is None or ld2 is None:
        return cand0, cand1
    keep_sum = _dist(ld1.centroid_xy, cand0.centroid_xy) + _dist(ld2.centroid_xy, cand1.centroid_xy)
    swap_sum = _dist(ld1.centroid_xy, cand1.centroid_xy) + _dist(ld2.centroid_xy, cand0.centroid_xy)
    if keep_sum <= swap_sum:
        return cand0, cand1
    return cand1, cand0


def _stationary_swap_guard(
    ctx: _LegacyCtx,
    cand0: Det,
    cand1: Det,
    *,
    frame_diag: float,
    state_now: str,
) -> bool:
    """
    거의 정지 상태(이전 중심과 현재 후보가 매우 근접)에서는 swap을 금지.
    separated / approaching 초반에서의 프레임-투-프레임 흔들림 방지용.
    """
    if ctx.last_det1 is None or ctx.last_det2 is None:
        return False
    if state_now not in ("separated", "approaching"):
        return False
    d11 = _dist(ctx.last_det1.centroid_xy, cand0.centroid_xy)
    d12 = _dist(ctx.last_det1.centroid_xy, cand1.centroid_xy)
    d21 = _dist(ctx.last_det2.centroid_xy, cand0.centroid_xy)
    d22 = _dist(ctx.last_det2.centroid_xy, cand1.centroid_xy)
    move_thr = 0.02 * max(frame_diag, 1.0)
    near_prev = (min(d11, d12) <= move_thr) and (min(d21, d22) <= move_thr)
    keep_stable = d11 <= move_thr and d22 <= move_thr
    return bool(near_prev and keep_stable)


def _bbox_wh(b: tuple[int, int, int, int]) -> tuple[float, float]:
    x1, y1, x2, y2 = b
    return float(max(1, x2 - x1 + 1)), float(max(1, y2 - y1 + 1))


def _pen_like_candidate_check(
    d: Det,
    *,
    frame_area: float,
    prev_dets: list[Det],
    frame_diag: float,
) -> tuple[bool, list[str], dict[str, Any]]:
    """
    Kalman 거리와 무관한 pen-like 품질 필터.
    너무 큰 손/배경 마스크, 급격한 크기 팽창, 비-pen 형상을 걸러낸다.
    """
    x1, y1, x2, y2 = d.bbox_xyxy
    bw, bh = _bbox_wh(d.bbox_xyxy)
    bbox_area = bw * bh
    bbox_area_ratio = bbox_area / max(frame_area, 1.0)
    ar = max(bh / max(bw, 1.0), bw / max(bh, 1.0))
    reasons: list[str] = []

    max_pen_area_ratio = 0.075
    if bbox_area_ratio > max_pen_area_ratio:
        reasons.append("large_mask_bbox_ratio")
    if ar < 1.6 and bbox_area_ratio > 0.02:
        reasons.append("shape_mismatch_blob")
    if prev_dets:
        dmin = min(_dist(d.centroid_xy, pd.centroid_xy) for pd in prev_dets) / max(frame_diag, 1e-6)
        if dmin > 0.22 and bbox_area_ratio > 0.03:
            reasons.append("far_and_large_nonpen")

    if prev_dets:
        prev_bw = min(_bbox_wh(pd.bbox_xyxy)[0] for pd in prev_dets)
        prev_bh = min(_bbox_wh(pd.bbox_xyxy)[1] for pd in prev_dets)
        prev_area = min(float(pd.area) for pd in prev_dets)
        if bbox_area > (prev_bw * prev_bh) * 1.8:
            reasons.append("large_mask_bbox_growth")
        if bw > prev_bw * 1.9:
            reasons.append("large_mask_width_growth")
        if bh > prev_bh * 1.6:
            reasons.append("large_mask_height_growth")
        if float(d.area) > prev_area * 1.9:
            reasons.append("large_mask_area_growth")

    # 작은 객체는 허용: tiny는 reject하지 않음
    ok = len(reasons) == 0
    diag = {
        "bbox_xyxy": [int(x1), int(y1), int(x2), int(y2)],
        "bbox_area_ratio": float(bbox_area_ratio),
        "bbox_aspect": float(ar),
        "pen_like": bool(ok),
        "pen_reasons": reasons,
    }
    return ok, reasons, diag


def _invalid_candidate_pair(d1: Det, d2: Det, *, frame_area: float) -> bool:
    """둘이 거의 같은 큰 영역을 덮는 경우(손/배경 동시 검출) 업데이트 금지."""
    iou = _bbox_iou_xyxy(d1.bbox_xyxy, d2.bbox_xyxy)
    a1 = (max(1, d1.bbox_xyxy[2] - d1.bbox_xyxy[0] + 1) * max(1, d1.bbox_xyxy[3] - d1.bbox_xyxy[1] + 1)) / max(frame_area, 1.0)
    a2 = (max(1, d2.bbox_xyxy[2] - d2.bbox_xyxy[0] + 1) * max(1, d2.bbox_xyxy[3] - d2.bbox_xyxy[1] + 1)) / max(frame_area, 1.0)
    return bool(iou >= 0.42 and min(a1, a2) >= 0.018)


def _should_recovery_match(
    row: dict[str, Any],
    *,
    final_mask_count: int,
    valid_count: int,
    prev_mode: Optional[str],
    prev_meta_state: Optional[str],
) -> bool:
    if int(final_mask_count) < 2 or int(valid_count) < 2:
        return False
    st = _meta_state(row)
    if st not in RECOVERY_MATCH_STATES:
        return False
    if prev_mode in ("predict_only", "group_occlusion", "opencv_fallback", "recovery_stabilizing"):
        return True
    ps = str(prev_meta_state or "").strip().lower()
    if ps in OVERLAP_EXIT_PREV_STATES or ps in CONSERVATIVE_ASSOC_STATES:
        return ps != st
    return False


def _run_sam_two_mask_association(
    ctx: _LegacyCtx,
    cand0: Det,
    cand1: Det,
    row: dict[str, Any],
    *,
    frame_idx: int,
    frame_gap: int,
    frame_diag: float,
    dt: float,
    r_strong: float,
    q_scale: float,
    p_inflate: float,
    prev_mode: Optional[str],
    metrics: dict[str, Any],
) -> dict[str, Any]:
    """SAM3 2-mask → global ID1/ID2 (2x2 motion cost + swap hysteresis)."""
    state_now = _meta_state(row)
    rel_now = _meta_reliability(row)
    id_locked = int(ctx.pre_overlap_lock_remaining) > 0
    conservative_state = _is_conservative_association_state(row) or state_now in SWAP_BLOCK_STATES

    keep_cost, swap_cost, _ = _pair_cost_matrix(
        ctx, cand0, cand1, frame_diag, frame_gap=int(frame_gap)
    )
    swap_allowed = (
        state_now in SWAP_ALLOWED_STATES
        and rel_now in ("A", "O", "R")
        and not id_locked
        and ctx.pre_overlap_lock_remaining <= 0
    )
    stationary_guard = _stationary_swap_guard(
        ctx,
        cand0,
        cand1,
        frame_diag=frame_diag,
        state_now=state_now,
    )
    swap_block_reason = ""
    if state_now in SWAP_BLOCK_STATES or _is_conservative_association_state(row):
        swap_allowed = False
        if state_now in SWAP_BLOCK_STATES:
            swap_block_reason = f"state_block:{state_now}"
    if stationary_guard:
        swap_allowed = False
        swap_block_reason = "stationary_guard"

    swap_preferred = (swap_cost + float(SWAP_MARGIN)) < keep_cost
    strong_swap = (swap_cost + float(STRONG_SWAP_MARGIN)) < keep_cost
    if swap_preferred:
        ctx.swap_streak += 1
    else:
        ctx.swap_streak = 0

    chosen = "keep"
    if swap_allowed and (strong_swap or ctx.swap_streak >= int(MIN_CONSECUTIVE_SWAP)):
        chosen = "swap"
    elif swap_preferred and not swap_allowed:
        if id_locked:
            swap_block_reason = "pre_overlap_lock"
        elif swap_block_reason == "":
            swap_block_reason = f"state_lock:{state_now}"
    elif swap_preferred and swap_allowed:
        swap_block_reason = "hysteresis"

    recovery = _should_recovery_match(
        row,
        final_mask_count=2,
        valid_count=2,
        prev_mode=prev_mode,
        prev_meta_state=ctx.prev_meta_state,
    )
    if id_locked or (conservative_state and not recovery):
        association_mode = "locked_sam_update"
        assigned1, assigned2 = _assign_by_id_continuity(ctx, cand0, cand1)
        chosen = "keep"
        if id_locked:
            swap_block_reason = swap_block_reason or "pre_overlap_lock"
        else:
            swap_block_reason = swap_block_reason or f"state_lock:{state_now}"
    elif recovery:
        association_mode = "recovery_matching"
        if swap_allowed and (strong_swap or ctx.swap_streak >= int(MIN_CONSECUTIVE_SWAP)):
            chosen = "swap"
        if chosen == "keep":
            assigned1, assigned2 = cand0, cand1
        else:
            assigned1, assigned2 = cand1, cand0
    else:
        association_mode = "normal_update"
        if chosen == "keep":
            assigned1, assigned2 = cand0, cand1
        else:
            assigned1, assigned2 = cand1, cand0

    ctx.kf1.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
    ctx.kf2.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
    ctx.kf1.update(assigned1.centroid_xy[0], assigned1.centroid_xy[1], r_meas=r_strong)
    ctx.kf2.update(assigned2.centroid_xy[0], assigned2.centroid_xy[1], r_meas=r_strong)
    ctx.last_mask1 = assigned1.mask.copy()
    ctx.last_mask2 = assigned2.mask.copy()
    ctx.last_det1 = assigned1
    ctx.last_det2 = assigned2
    ctx.prev_processed_idx = frame_idx
    ctx.last_assignment = chosen
    ctx.last_recovery_lock_keep_cost = float(keep_cost)
    ctx.last_recovery_lock_swap_cost = float(swap_cost)

    if chosen == "swap" and swap_allowed:
        metrics["swap_commits"] = int(metrics.get("swap_commits", 0)) + 1
    recovery_swap_allowed = bool(recovery and chosen == "swap" and swap_allowed)
    recovery_swap_blocked = bool(recovery and swap_preferred and not recovery_swap_allowed)

    return {
        "assigned1": assigned1,
        "assigned2": assigned2,
        "association_mode": association_mode,
        "hold1": False,
        "hold2": False,
        "keep_cost": float(keep_cost),
        "swap_cost": float(swap_cost),
        "chosen_assignment": chosen,
        "swap_allowed": bool(swap_allowed),
        "swap_block_reason": swap_block_reason,
        "swap_preferred": bool(swap_preferred),
        "id_locked": bool(id_locked),
        "sam_update_used": True,
        "bbox_source": "sam_mask",
        "predict_only_reason": "",
        "stationary_guard_applied": bool(stationary_guard),
        "pre_overlap_lock_applied": bool(id_locked),
        "recovery_swap_allowed": recovery_swap_allowed,
        "recovery_swap_blocked": recovery_swap_blocked,
    }


def _update_pre_overlap_lock(
    ctx: _LegacyCtx,
    row: dict[str, Any],
    dets: list[Det],
    meta_cts: list[tuple[float, float]],
    frame_diag: float,
) -> None:
    state = _meta_state(row)
    if len(dets) < 2 and len(meta_cts) < 2:
        if ctx.pre_overlap_lock_remaining > 0:
            ctx.pre_overlap_lock_remaining = max(0, ctx.pre_overlap_lock_remaining - 1)
        return
    if len(dets) >= 2:
        c1, c2 = dets[0].centroid_xy, dets[1].centroid_xy
        bb1, bb2 = dets[0].bbox_xyxy, dets[1].bbox_xyxy
    else:
        c1, c2 = meta_cts[0], meta_cts[1]
        bb1 = bb2 = (0, 0, 0, 0)
    dist_ratio = _dist(c1, c2) / max(frame_diag, 1.0)
    iou = _bbox_iou_xyxy(bb1, bb2) if len(dets) >= 2 else 0.0
    approaching_close = (
        ctx.prev_pair_dist_ratio is not None
        and dist_ratio < ctx.prev_pair_dist_ratio - 0.008
    )
    trigger = (
        state in ("near_touch", "approaching")
        or dist_ratio <= PRE_OVERLAP_DIST_RATIO
        or (ctx.prev_pair_iou is not None and iou >= ctx.prev_pair_iou + PRE_OVERLAP_IOU_GROWTH)
        or (state == "approaching" and approaching_close)
    )
    ctx.prev_pair_dist_ratio = dist_ratio
    ctx.prev_pair_iou = iou
    if trigger and ctx.last_det1 is not None and ctx.last_det2 is not None:
        ctx.pre_overlap_lock_remaining = max(
            int(ctx.pre_overlap_lock_remaining),
            int(PRE_OVERLAP_LOCK_FRAMES),
        )
        ctx.pre_lock_id1_det_rank = int(ctx.last_det1.det_rank)
        ctx.pre_lock_id2_det_rank = int(ctx.last_det2.det_rank)
    elif ctx.pre_overlap_lock_remaining > 0:
        ctx.pre_overlap_lock_remaining = max(0, int(ctx.pre_overlap_lock_remaining) - 1)


def _should_force_normal_sam_update(
    row: dict[str, Any],
    valid_dets: list[Det],
    *,
    post_recovery_lock: bool,
) -> bool:
    if post_recovery_lock or len(valid_dets) < 2:
        return False
    if _is_conservative_association_state(row):
        return False
    if not _meta_allows_sam_update(row):
        return False
    rel = _meta_reliability(row)
    if rel not in ("A", "O", "R") and _meta_state(row) not in SAM_FRIENDLY_STATES:
        return False
    return _meta_state(row) in SAM_FRIENDLY_STATES or rel in ("A", "O", "R")


def _frame_decision_log_entry(
    *,
    frame_idx: int,
    kidx: int,
    row: dict[str, Any],
    mask_count: int,
    valid_dets: list[Det],
    mask_quality_notes: list[dict[str, Any]],
    association_mode: str,
    assigned1: Optional[Det],
    assigned2: Optional[Det],
    hold1: bool,
    hold2: bool,
    gate_stats: Optional[dict[str, int]] = None,
    decision_extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    state = _meta_state(row)
    rel = _meta_reliability(row)
    kf_name = str(row.get("filename") or row.get("keyframe_name") or "")
    sel_ids: list[Optional[int]] = []
    areas: list[int] = []
    for d in valid_dets[:2]:
        sel_ids.append(int(d.det_rank))
        areas.append(int(d.area))
    fail_reasons: list[str] = []
    mq_pass = True
    far_k = False
    far_o = False
    for n in mask_quality_notes:
        q = str(n.get("quality", ""))
        if q == "rejected":
            mq_pass = False
            fail_reasons.extend(n.get("reasons") or [])
        if n.get("far_from_kalman"):
            far_k = True
        if n.get("far_from_opencv"):
            far_o = True
    extra = decision_extra or {}
    if association_mode == "predict_only":
        update_mode = "PREDICT_ONLY"
    elif association_mode == "hold_last_reliable":
        update_mode = "HOLD_LAST_RELIABLE"
    elif association_mode == "group_hold":
        update_mode = "GROUP_HOLD"
    elif association_mode == "weak_hold":
        update_mode = "WEAK_HOLD"
    elif association_mode == "locked_sam_update":
        update_mode = "LOCKED_SAM_UPDATE"
    elif association_mode == "recovery_matching":
        update_mode = "RECOVERY_MATCHING"
    elif association_mode == "recovery_stabilizing":
        update_mode = "RECOVERY_LOCK"
    elif association_mode == "cautious_update":
        update_mode = "CAUTIOUS_UPDATE"
    elif association_mode == "normal_update":
        update_mode = "NORMAL_UPDATE"
    elif hold1 or hold2:
        update_mode = "PREDICT_ONLY"
    else:
        update_mode = str(association_mode).upper()

    def _src(ad: Optional[Det], held: bool) -> str:
        if ad is not None:
            return "sam_mask"
        if held:
            return "kalman_prediction"
        return "none"

    gs = gate_stats or {}
    return {
        "frame_idx": frame_idx,
        "keyframe_index": kidx,
        "keyframe_name": kf_name,
        "state": state,
        "reliability": rel,
        "group_occlusion": bool(state in ("group_occlusion", "merged", "sustained_overlap", "ambiguous")),
        "weak_opencv_aux": bool(extra.get("weak_opencv_aux", False)),
        "mask_count": mask_count,
        "raw_candidate_count": int(extra.get("raw_candidate_count", 0)),
        "pen_like_candidate_count": int(extra.get("pen_like_candidate_count", 0)),
        "rejected_by_pen_shape_count": int(extra.get("rejected_by_pen_shape_count", 0)),
        "rejected_by_large_mask_count": int(extra.get("rejected_by_large_mask_count", 0)),
        "candidate_0_bbox": extra.get("candidate_0_bbox"),
        "candidate_1_bbox": extra.get("candidate_1_bbox"),
        "candidate_0_area_ratio": extra.get("candidate_0_area_ratio"),
        "candidate_1_area_ratio": extra.get("candidate_1_area_ratio"),
        "previous_id1_bbox": extra.get("previous_id1_bbox"),
        "previous_id2_bbox": extra.get("previous_id2_bbox"),
        "chosen_id1_candidate": extra.get("chosen_id1_candidate"),
        "chosen_id2_candidate": extra.get("chosen_id2_candidate"),
        "selected_mask_id": sel_ids,
        "mask_area": areas,
        "mask_quality_pass": mq_pass,
        "fail_reason": sorted(set(fail_reasons)),
        "valid_masks_before_kalman_gate": int(gs.get("valid_masks_before_kalman_gate", len(valid_dets))),
        "valid_masks_after_kalman_gate": int(gs.get("valid_masks_after_kalman_gate", len(valid_dets))),
        "valid_masks_before_filter": int(gs.get("valid_masks_before_kalman_gate", len(valid_dets))),
        "valid_masks_after_filter": int(gs.get("valid_masks_after_kalman_gate", len(valid_dets))),
        "rejected_reason": sorted(set(fail_reasons)),
        "far_from_kalman": bool(far_k or extra.get("far_from_kalman")),
        "far_from_opencv": bool(far_o or extra.get("far_from_opencv")),
        "keep_cost": extra.get("keep_cost"),
        "swap_cost": extra.get("swap_cost"),
        "chosen_assignment": extra.get("chosen_assignment"),
        "update_mode": update_mode,
        "association_mode": association_mode,
        "bbox_source": extra.get("bbox_source", _src(assigned1, hold1)),
        "id_locked": bool(extra.get("id_locked", False)),
        "sam_update_used": bool(extra.get("sam_update_used", assigned1 is not None and assigned2 is not None)),
        "predict_only_reason": str(extra.get("predict_only_reason") or ""),
        "hold_reason": str(extra.get("hold_reason") or ""),
        "stationary_guard_applied": bool(extra.get("stationary_guard_applied", False)),
        "pre_overlap_lock_applied": bool(extra.get("pre_overlap_lock_applied", False)),
        "track1_source": _src(assigned1, hold1),
        "track2_source": _src(assigned2, hold2),
        "swap_block_reason": extra.get("swap_block_reason"),
        "swap_blocked_reason": extra.get("swap_block_reason"),
    }


def _legacy_two_plus_dets(
    ctx: _LegacyCtx,
    frame_idx: int,
    dt: float,
    frame_diag: float,
    dets: list[Det],
    metrics: dict[str, Any],
    *,
    r_meas: float = 9.0,
    high_motion: bool = False,
    rank_det_a: Optional[Det] = None,
    rank_det_b: Optional[Det] = None,
    post_recovery_lock: bool = False,
    row: Optional[dict[str, Any]] = None,
) -> tuple[Optional[Det], Optional[Det], bool, bool]:
    ctx.last_recovery_lock_swap_blocked = False
    ctx.last_recovery_lock_keep_cost = 0.0
    ctx.last_recovery_lock_swap_cost = 0.0
    ctx.last_recovery_lock_id_switch_allowed = True
    ctx.last_recovery_lock_crossed = False
    assigned1: Optional[Det] = None
    assigned2: Optional[Det] = None
    hold1 = False
    hold2 = False
    metrics["frames_with_2dets"] += 1
    det_a, det_b = (dets[0], dets[1]) if len(dets) >= 2 else (None, None)
    if det_a is None or det_b is None:
        return None, None, True, True
    if (
        ctx.pre_overlap_lock_remaining > 0
        and ctx.pre_lock_id1_det_rank is not None
        and ctx.pre_lock_id2_det_rank is not None
    ):
        ld1, ld2 = _dets_for_locked_ranks(
            det_a, det_b, ctx.pre_lock_id1_det_rank, ctx.pre_lock_id2_det_rank
        )
        if ld1 is not None and ld2 is not None:
            ctx.kf1.update(ld1.centroid_xy[0], ld1.centroid_xy[1], r_meas=r_meas)
            ctx.kf2.update(ld2.centroid_xy[0], ld2.centroid_xy[1], r_meas=r_meas)
            ctx.track_feat1 = _ema_feat(ctx.track_feat1, ld1.app_feat)
            ctx.track_feat2 = _ema_feat(ctx.track_feat2, ld2.app_feat)
            ctx.last_mask1 = ld1.mask.copy()
            ctx.last_mask2 = ld2.mask.copy()
            ctx.last_det1 = ld1
            ctx.last_det2 = ld2
            ctx.prev_processed_idx = frame_idx
            return ld1, ld2, False, False
    lr = sorted([det_a, det_b], key=lambda z: z.centroid_xy[0])
    area_small = float(min(lr[0].area, lr[1].area))
    area_large = float(max(lr[0].area, lr[1].area))
    area_balance = area_small / max(area_large, 1.0)
    if area_balance < ctx.min_area_balance:
        det_one = lr[0] if lr[0].area >= lr[1].area else lr[1]
        p1_xy, p2_xy = ctx.kf1.state_xy(), ctx.kf2.state_xy()
        da = _dist(p1_xy, det_one.centroid_xy)
        db = _dist(p2_xy, det_one.centroid_xy)
        gate_px = 0.35 * frame_diag
        if da < db * ctx.single_det_gate_ratio and da < gate_px:
            assigned1, assigned2 = det_one, None
            ctx.kf1.update(det_one.centroid_xy[0], det_one.centroid_xy[1], r_meas=r_meas)
            ctx.track_feat1 = _ema_feat(ctx.track_feat1, det_one.app_feat)
            ctx.last_mask1 = det_one.mask.copy()
        elif db < da * ctx.single_det_gate_ratio and db < gate_px:
            assigned1, assigned2 = None, det_one
            ctx.kf2.update(det_one.centroid_xy[0], det_one.centroid_xy[1], r_meas=r_meas)
            ctx.track_feat2 = _ema_feat(ctx.track_feat2, det_one.app_feat)
            ctx.last_mask2 = det_one.mask.copy()
        else:
            assigned1, assigned2 = None, None
        hold1 = assigned1 is None and ctx.last_det1 is not None
        hold2 = assigned2 is None and ctx.last_det2 is not None
        ctx.prev_processed_idx = frame_idx
        ctx.occlusion_hold_frames = min(ctx.occlusion_hold_frames + 1, 6)
        ctx.swap_vote_streak = 0
    else:
        left_det, right_det = lr[0], lr[1]
        preds = (ctx.kf1.state_xy(), ctx.kf2.state_xy())
        pair_iou = _iou(left_det.mask, right_det.mask)
        pair_dist_ratio = _dist(left_det.centroid_xy, right_det.centroid_xy) / max(frame_diag, 1.0)
        in_close_interaction = (pair_iou >= ctx.close_pair_iou_thr) or (
            pair_dist_ratio <= ctx.close_pair_dist_ratio_thr
        )
        if in_close_interaction:
            ctx.close_cooldown = ctx.cooldown_after_close
            if ctx.recovery_lock <= 0:
                ctx.recovery_anchor1, ctx.recovery_anchor2 = preds[0], preds[1]
            ctx.recovery_lock = max(ctx.recovery_lock, ctx.recovery_lock_frames)
        else:
            ctx.close_cooldown = max(0, ctx.close_cooldown - 1)
            if ctx.recovery_lock > 0:
                ctx.recovery_lock -= 1
        if ctx.recovery_lock > 0 and ctx.recovery_anchor1 is not None and ctx.recovery_anchor2 is not None:
            rec1, rec2, rec_margin = _assignment_margin(
                ctx.recovery_anchor1,
                ctx.recovery_anchor2,
                left_det,
                right_det,
                feat1=ctx.track_feat1,
                feat2=ctx.track_feat2,
            )
            if rec_margin < 22.0:
                assigned1, assigned2 = None, None
                hold1 = ctx.last_det1 is not None
                hold2 = ctx.last_det2 is not None
            else:
                assigned1, assigned2 = rec1, rec2
        else:
            ass1, ass2, c_al, c_sw = _match_two_tracks_to_two_dets(
                (preds[0], preds[1]),
                (ctx.track_feat1, ctx.track_feat2),
                (ctx.last_mask1, ctx.last_mask2),
                left_det,
                right_det,
                frame_diag,
                w_app=0.28,
            )
            pred_margin = abs(float(c_al - c_sw))
            hard_lock = in_close_interaction or (ctx.close_cooldown > 0) or (ctx.occlusion_hold_frames > 0)
            if hard_lock:
                metrics["swap_locked_frames"] += 1
            separated = row is not None and _meta_state(row) in SAM_FRIENDLY_STATES
            min_margin = (14.0 if high_motion else 18.0) if hard_lock else (
                (4.5 if high_motion else 5.5) if separated else (7.5 if high_motion else 9.0)
            )
            if pred_margin < min_margin:
                assigned1, assigned2 = None, None
                hold1 = ctx.last_det1 is not None
                hold2 = ctx.last_det2 is not None
            else:
                assigned1, assigned2 = ass1, ass2
        ctx.swap_vote_streak = 0
        if (
            post_recovery_lock
            and ctx.locked_id1_det_rank is not None
            and ctx.locked_id2_det_rank is not None
            and rank_det_a is not None
            and rank_det_b is not None
            and assigned1 is not None
            and assigned2 is not None
        ):
            preds_here = (ctx.kf1.state_xy(), ctx.kf2.state_xy())
            rstart = ctx.recovery_lock_start_frame_idx
            fsr = max(0, int(frame_idx) - int(rstart if rstart is not None else frame_idx))
            assigned1, assigned2, blk, ck, sw, allowed = _apply_post_recovery_rank_lock(
                ctx,
                rank_det_a,
                rank_det_b,
                assigned1,
                assigned2,
                preds_here,
                frame_diag,
                frames_since_recovery_start=fsr,
                frame_idx=frame_idx,
            )
            ctx.last_recovery_lock_swap_blocked = blk
            ctx.last_recovery_lock_keep_cost = ck
            ctx.last_recovery_lock_swap_cost = sw
            ctx.last_recovery_lock_id_switch_allowed = allowed
            if blk:
                ctx.post_recovery_lock_remaining = min(
                    int(RECOVERY_LOCK_MAX_REMAINING),
                    int(ctx.post_recovery_lock_remaining) + int(RECOVERY_LOCK_EXTEND_ON_BLOCK),
                )
                print(
                    f"[recovery_lock] frame={frame_idx} lock_extended reason=unstable_assignment (swap_blocked)"
                )
        if assigned1 is not None and assigned2 is not None:
            ctx.kf1.update(assigned1.centroid_xy[0], assigned1.centroid_xy[1], r_meas=r_meas)
            ctx.kf2.update(assigned2.centroid_xy[0], assigned2.centroid_xy[1], r_meas=r_meas)
            ctx.track_feat1 = _ema_feat(ctx.track_feat1, assigned1.app_feat)
            ctx.track_feat2 = _ema_feat(ctx.track_feat2, assigned2.app_feat)
            ctx.last_mask1 = assigned1.mask.copy()
            ctx.last_mask2 = assigned2.mask.copy()
            ctx.last_det1 = assigned1
            ctx.last_det2 = assigned2
            ctx.prev_processed_idx = frame_idx
            ctx.occlusion_hold_frames = max(0, ctx.occlusion_hold_frames - 1)
        else:
            ctx.prev_processed_idx = frame_idx
    return assigned1, assigned2, hold1, hold2


def _legacy_one_det(
    ctx: _LegacyCtx,
    frame_idx: int,
    dt: float,
    frame_diag: float,
    dets: list[Det],
    metrics: dict[str, Any],
) -> tuple[Optional[Det], Optional[Det], bool, bool]:
    metrics["frames_with_1det"] += 1
    det_one = dets[0]
    p1_xy, p2_xy = ctx.kf1.state_xy(), ctx.kf2.state_xy()
    da = _dist(p1_xy, det_one.centroid_xy)
    db = _dist(p2_xy, det_one.centroid_xy)
    gate_px = 0.35 * frame_diag
    if da < db * ctx.single_det_gate_ratio and da < gate_px:
        assigned1, assigned2 = det_one, None
        ctx.kf1.update(det_one.centroid_xy[0], det_one.centroid_xy[1])
        ctx.track_feat1 = _ema_feat(ctx.track_feat1, det_one.app_feat)
        ctx.last_mask1 = det_one.mask.copy()
        ctx.last_det1 = det_one
    elif db < da * ctx.single_det_gate_ratio and db < gate_px:
        assigned1, assigned2 = None, det_one
        ctx.kf2.update(det_one.centroid_xy[0], det_one.centroid_xy[1])
        ctx.track_feat2 = _ema_feat(ctx.track_feat2, det_one.app_feat)
        ctx.last_mask2 = det_one.mask.copy()
        ctx.last_det2 = det_one
    else:
        assigned1, assigned2 = None, None
    hold1 = assigned1 is None and ctx.last_det1 is not None
    hold2 = assigned2 is None and ctx.last_det2 is not None
    ctx.prev_processed_idx = frame_idx
    ctx.occlusion_hold_frames = min(ctx.occlusion_hold_frames + 1, 6)
    ctx.recovery_lock = max(ctx.recovery_lock, ctx.recovery_lock_frames)
    if ctx.recovery_anchor1 is None or ctx.recovery_anchor2 is None:
        ctx.recovery_anchor1, ctx.recovery_anchor2 = p1_xy, p2_xy
    ctx.swap_vote_streak = 0
    return assigned1, assigned2, hold1, hold2


def _bbox_around_pred(cx: float, cy: float, last_det: Optional[Det], half: int = 48) -> tuple[int, int, int, int]:
    if last_det is not None:
        x1, y1, x2, y2 = last_det.bbox_xyxy
        bw = max(8, x2 - x1 + 1)
        bh = max(8, y2 - y1 + 1)
        half = max(half, int(max(bw, bh) * 0.35))
    ix, iy = int(round(cx)), int(round(cy))
    return (ix - half, iy - half, ix + half, iy + half)


def _draw_dashed_rect(
    img: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    color: tuple[int, int, int],
    thickness: int = 2,
    dash: int = 10,
) -> None:
    def dash_line(p0: tuple[int, int], p1: tuple[int, int]) -> None:
        d = max(1, int(np.hypot(p1[0] - p0[0], p1[1] - p0[1])))
        if d == 0:
            return
        vx = (p1[0] - p0[0]) / d
        vy = (p1[1] - p0[1]) / d
        t = 0
        draw = True
        while t < d:
            t2 = min(d, t + dash)
            if draw:
                cv2.line(
                    img,
                    (int(p0[0] + vx * t), int(p0[1] + vy * t)),
                    (int(p0[0] + vx * t2), int(p0[1] + vy * t2)),
                    color,
                    thickness,
                    cv2.LINE_AA,
                )
            t = t2
            draw = not draw

    dash_line((x1, y1), (x2, y1))
    dash_line((x2, y1), (x2, y2))
    dash_line((x2, y2), (x1, y2))
    dash_line((x1, y2), (x1, y1))


def _build_tracks_payload(
    assigned1: Optional[Det],
    assigned2: Optional[Det],
    kf1: KalmanCV2D,
    kf2: KalmanCV2D,
    last_det1: Optional[Det],
    last_det2: Optional[Det],
    meta_boxes: list[tuple[int, int, int, int]],
    tracks_ready: bool,
    association_mode: str,
    *,
    observation_source_frame: str = "kalman_prediction",
) -> list[dict[str, Any]]:
    def one(
        tid: int,
        ad: Optional[Det],
        kf: KalmanCV2D,
        last_d: Optional[Det],
        meta_idx: int,
    ) -> dict[str, Any]:
        held = ad is None and last_d is not None and association_mode in ("normal_update", "cautious_update")
        if ad is not None:
            return {
                "track_id": tid,
                "centroid_xy": [ad.centroid_xy[0], ad.centroid_xy[1]],
                "bbox_xyxy": list(ad.bbox_xyxy),
                "source": "sam_mask",
                "det_rank": ad.det_rank,
                "score": ad.score,
                "held": False,
            }
        if tracks_ready and kf.ready:
            cx, cy = kf.state_xy()
            bb = _bbox_around_pred(cx, cy, last_d)
            ksrc = (
                "opencv_fallback"
                if observation_source_frame == "opencv_fallback"
                else "kalman_prediction"
            )
            return {
                "track_id": tid,
                "centroid_xy": [cx, cy],
                "bbox_xyxy": list(bb),
                "source": ksrc,
                "det_rank": None,
                "score": None,
                "held": bool(held),
            }
        if meta_idx < len(meta_boxes):
            x1, y1, x2, y2 = meta_boxes[meta_idx]
            cx = 0.5 * (x1 + x2)
            cy = 0.5 * (y1 + y2)
            return {
                "track_id": tid,
                "centroid_xy": [cx, cy],
                "bbox_xyxy": [x1, y1, x2, y2],
                "source": "opencv_fallback" if observation_source_frame == "opencv_fallback" else "meta_fallback",
                "det_rank": None,
                "score": None,
                "held": False,
            }
        return {
            "track_id": tid,
            "centroid_xy": [0.0, 0.0],
            "bbox_xyxy": [0, 0, 0, 0],
            "source": "none",
            "det_rank": None,
            "score": None,
            "held": False,
        }

    return [
        one(1, assigned1, kf1, last_det1, 0),
        one(2, assigned2, kf2, last_det2, 1),
    ]


def run_association(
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
    if keyframes_meta is None:
        cand = frames_dir.parent / "keyframes_meta.json"
        if cand.is_file():
            keyframes_meta = cand
    if keyframes_meta is None or not keyframes_meta.is_file():
        raise SystemExit(
            "keyframes_meta.json 이 필요합니다. --keyframes-meta 로 지정하거나 "
            "frames-dir 의 부모 폴더에 keyframes_meta.json 을 두세요."
        )
    meta_path = Path(keyframes_meta)
    rows = _load_sam_keyframes_from_meta(meta_path)
    stem_to_frame_idx = {
        Path(str(r.get("filename") or "")).stem: int(r.get("frame_idx", 0))
        for r in rows
        if str(r.get("filename") or "").strip()
    }
    masks = _parse_masks(masks_dir, stem_to_frame_idx=stem_to_frame_idx)

    out_dir.mkdir(parents=True, exist_ok=True)
    overlay_dir = out_dir / "overlay_frames"
    overlay_dir.mkdir(parents=True, exist_ok=True)
    for old in overlay_dir.glob("*.png"):
        try:
            old.unlink()
        except OSError:
            pass

    ctx = _LegacyCtx()
    tracks_ready = False
    prev_vid_idx: Optional[int] = None
    prev_mode: Optional[str] = None
    reliable_c1: Optional[tuple[float, float]] = None
    reliable_c2: Optional[tuple[float, float]] = None
    reliable_v1: Optional[tuple[float, float]] = None
    reliable_v2: Optional[tuple[float, float]] = None
    last_hw: tuple[int, int] = (1080, 1920)

    n0 = n1 = n2p = 0
    n_predict = n_group = n_recovery = 0
    n_opencv_fb = 0
    n_weak_opencv_aux = 0
    n_cautious = 0
    n_normal = 0
    n_mask_rejected = 0
    n_adaptive_kf_frames = 0
    n_adaptive_nondefault_frames = 0
    n_high_motion = 0
    n_recovery_window_assignment_changes = 0
    recovery_consensus_flip_frames: list[int] = []
    id_swap_candidate_frames: list[int] = []
    n_recovery_stabilizing = 0
    n_recovery_swap_blocked = 0
    n_pre_overlap_lock = 0
    n_locked_sam_update = 0
    n_predict_mc2 = 0
    n_valid_masks_after_fix = 0
    n_far_kalman_penalty_only = 0
    n_far_kalman_rejected = 0
    n_actual_swap_frames = 0
    n_swap_blocked_hysteresis = 0
    n_swap_blocked_pre_overlap = 0
    n_stationary_swap_blocked = 0
    n_hold_last_reliable = 0
    n_group_hold = 0
    n_weak_hold = 0
    n_pen_like_candidate_frames = 0
    n_rejected_large_mask_frames = 0
    n_rejected_shape_mismatch_frames = 0
    n_recovery_swap_allowed = 0
    n_recovery_swap_blocked = 0
    frame_decision_logs: list[dict[str, Any]] = []
    retry_bucket_ctr: Counter[str] = Counter()

    sam_retry_rows: list[dict[str, Any]] = []
    for retry_path in (
        meta_path.parent / "sam_results_meta.json",
        Path(masks_dir).resolve().parent / "sam_results_meta.json",
    ):
        if not retry_path.is_file():
            continue
        try:
            sam_retry_rows = list(
                json.loads(retry_path.read_text(encoding="utf-8")).get("frames") or []
            )
            break
        except (OSError, json.JSONDecodeError):
            continue

    retry_by_fidx = _sam_retry_by_frame_idx(sam_retry_rows)

    result: dict[str, Any] = {
        "keyframes_meta": str(meta_path.resolve()),
        "frames_dir": str(frames_dir.resolve()),
        "masks_dir": str(masks_dir.resolve()),
        "frames": [],
        "metrics": {
            "frames_total": 0,
            "frames_with_2dets": 0,
            "frames_with_1det": 0,
            "frames_with_0det_or_filtered": 0,
            "swap_commits": 0,
            "swap_locked_frames": 0,
        },
    }

    color1 = (0, 255, 255)
    color2 = (255, 0, 255)

    for _, row in enumerate(rows):
        kidx = int(row.get("keyframe_index", 0))
        frame_idx = int(row.get("frame_idx", 0))
        fname = str(row.get("filename") or "")
        stem = Path(fname).stem
        mc = _count_masks_on_disk(masks_dir, stem)
        rinfo = retry_by_fidx.get(frame_idx)
        if rinfo is not None:
            initial_mask_count = int(rinfo["initial_mask_count"])
            final_mask_count = int(rinfo["final_mask_count"])
        else:
            initial_mask_count = int(mc)
            final_mask_count = int(mc)
        retry_result = f"{initial_mask_count}->{final_mask_count}"
        retry_bucket_ctr[retry_result] += 1

        meta_ia = _meta_id_update_allowed(row)
        num_objects = int(row.get("num_objects") or 0)
        fm = int(final_mask_count)
        if fm == 0:
            sam_status = "mask_missing"
            n0 += 1
        elif fm == 1:
            sam_status = "group_occlusion" if num_objects >= 2 else "single_mask"
            n1 += 1
        else:
            sam_status = "multi_mask"
            n2p += 1

        meta_boxes = _meta_object_bboxes(row)
        meta_cts = _meta_centroids_from_row(row)
        if len(meta_cts) < 2 and len(meta_boxes) >= 2:
            meta_cts = [_centroid_from_box(meta_boxes[0]), _centroid_from_box(meta_boxes[1])]

        frame_path = _resolve_frame_path(frames_dir, fname)
        frame_bgr: Optional[np.ndarray]
        if frame_path is not None:
            frame_bgr = cv2.imread(str(frame_path), cv2.IMREAD_COLOR)
        else:
            frame_bgr = None
        if frame_bgr is None:
            h, w = last_hw
            frame_bgr = np.zeros((h, w, 3), dtype=np.uint8)
            cv2.putText(
                frame_bgr,
                "MISSING_IMAGE",
                (24, 48),
                cv2.FONT_HERSHEY_SIMPLEX,
                1.0,
                (0, 0, 255),
                2,
                cv2.LINE_AA,
            )
        else:
            last_hw = (int(frame_bgr.shape[0]), int(frame_bgr.shape[1]))
        h, w = frame_bgr.shape[:2]
        frame_diag = float(max((w * w + h * h) ** 0.5, 1.0))

        dt = float(1.0 if prev_vid_idx is None else min(3, max(1, frame_idx - prev_vid_idx)))

        det_paths = masks.get(frame_idx, [])[:topk]
        raw_dets: list[Det] = []
        for rank, score, p in det_paths:
            d = _load_det(frame_idx, rank, score, p, frame_bgr)
            if d is not None:
                raw_dets.append(d)

        frame_area = float(max(1, h * w))
        dets_pre: list[Det] = []
        for d in raw_dets:
            ar = float(d.area) / frame_area
            if ar < 0.00025 or ar > 0.28:
                continue
            dets_pre.append(d)

        assigned1: Optional[Det] = None
        assigned2: Optional[Det] = None
        hold1 = False
        hold2 = False
        association_mode = "normal_update"
        single_vis: Optional[Det] = None
        mask_quality_notes: list[dict[str, Any]] = []
        valid_dets: list[Det] = []
        gate_stats: dict[str, int] = {}
        decision_extra: dict[str, Any] = {}
        predict_only_reason = ""
        swap_margin: Optional[float] = None
        pen_like_dets: list[Det] = []
        pen_shape_reject_count = 0
        large_mask_reject_count = 0
        hold_reason = ""

        if tracks_ready and ctx.kf1.ready and ctx.kf2.ready:
            kf_preds = (ctx.kf1.state_xy(), ctx.kf2.state_xy())
        else:
            kf_preds = ((float(w) * 0.35, float(h) * 0.5), (float(w) * 0.65, float(h) * 0.5))
        lc1 = ctx.last_det1.centroid_xy if ctx.last_det1 is not None else None
        lc2 = ctx.last_det2.centroid_xy if ctx.last_det2 is not None else None

        if tracks_ready and ctx.kf1.ready and ctx.kf2.ready:
            q_scale, p_inflate, r_strong, hm = _kalman_adaptive_params(
                row,
                lc1=lc1,
                lc2=lc2,
                kf_preds=kf_preds,
                fragile_streak=ctx.fragile_streak,
                frame_diag=frame_diag,
            )
            n_adaptive_kf_frames += 1
            if abs(q_scale - 1.0) > 0.04 or abs(p_inflate - 1.0) > 0.02:
                n_adaptive_nondefault_frames += 1
            if hm:
                n_high_motion += 1
        else:
            q_scale, p_inflate, r_strong, hm = 1.0, 1.0, 9.0, False

        ocv_ok = (
            tracks_ready
            and num_objects >= 2
            and len(meta_boxes) >= 2
            and len(meta_cts) >= 2
        )
        weak_ocv_this_frame = False
        wk_scale = 70.0 if hm else 44.0

        if fm == 0 and ocv_ok:
            association_mode = "opencv_fallback"
            n_opencv_fb += 1
            n_weak_opencv_aux += 1
            weak_ocv_this_frame = True
            ctx.kf1.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
            ctx.kf2.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
            p1, p2 = ctx.kf1.state_xy(), ctx.kf2.state_xy()
            oa, ob = meta_cts[0], meta_cts[1]
            z1, z2 = _match_two_obs_to_preds(p1, p2, oa, ob)
            ctx.kf1.weak_update(z1[0], z1[1], r_scale=wk_scale)
            ctx.kf2.weak_update(z2[0], z2[1], r_scale=wk_scale)
        elif fm == 0:
            association_mode = "predict_only"
            n_predict += 1
            if tracks_ready:
                ctx.kf1.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
                ctx.kf2.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
        elif fm == 1:
            association_mode = "group_occlusion"
            n_group += 1
            if tracks_ready:
                ctx.kf1.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
                ctx.kf2.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
            if ocv_ok:
                n_weak_opencv_aux += 1
                weak_ocv_this_frame = True
                p1, p2 = ctx.kf1.state_xy(), ctx.kf2.state_xy()
                oa, ob = meta_cts[0], meta_cts[1]
                z1, z2 = _match_two_obs_to_preds(p1, p2, oa, ob)
                ctx.kf1.weak_update(z1[0], z1[1], r_scale=wk_scale)
                ctx.kf2.weak_update(z2[0], z2[1], r_scale=wk_scale)
            paths1 = sorted(masks_dir.glob(f"{stem}_mask*_s*.png"))
            if paths1:
                prs = _mask_rank_score_from_filename(paths1[0].name)
                if prs is not None:
                    rnk, sc = prs
                    single_vis = _load_det(frame_idx, rnk, sc, paths1[0], frame_bgr)
        else:
            scored: list[tuple[Det, str, dict[str, Any]]] = []
            for d in dets_pre:
                lab, info = _mask_quality_for_det(
                    d,
                    frame_diag=frame_diag,
                    frame_area=frame_area,
                    meta_boxes=meta_boxes,
                    meta_cts=meta_cts,
                    kf_preds=kf_preds,
                    last_c1=lc1,
                    last_c2=lc2,
                    high_motion=hm,
                )
                scored.append((d, lab, info))
                mask_quality_notes.append({"det_rank": d.det_rank, "quality": lab, **info})
                if lab == "rejected" and info.get("far_from_kalman"):
                    n_far_kalman_rejected += 1
                if info.get("far_from_kalman") and lab in ("valid", "low_confidence"):
                    n_far_kalman_penalty_only += 1
            n_mask_rejected += sum(1 for _, lab, _ in scored if lab == "rejected")

            valid_dets, gate_stats = _ensure_two_usable_candidates(scored, dets_pre, fm)
            if len(valid_dets) >= 2:
                n_valid_masks_after_fix += 1
            prev_refs = [d for d in (ctx.last_det1, ctx.last_det2) if d is not None]
            for vd in valid_dets:
                ok_pen, rs, pdiag = _pen_like_candidate_check(
                    vd,
                    frame_area=frame_area,
                    prev_dets=prev_refs,
                    frame_diag=frame_diag,
                )
                if ok_pen:
                    pen_like_dets.append(vd)
                else:
                    if any("large_mask" in r for r in rs):
                        large_mask_reject_count += 1
                    if any("shape_mismatch" in r for r in rs):
                        pen_shape_reject_count += 1
                mask_quality_notes.append({"det_rank": vd.det_rank, "quality": "pen_like" if ok_pen else "pen_rejected", **pdiag})
            if len(pen_like_dets) >= 2:
                n_pen_like_candidate_frames += 1
                if _invalid_candidate_pair(pen_like_dets[0], pen_like_dets[1], frame_area=frame_area):
                    # 같은 큰 영역을 둘 다 잡은 경우는 pen-like 후보를 무효화해 hold로 보낸다.
                    pen_like_dets = []
                    large_mask_reject_count += 2
                    n_rejected_large_mask_frames += 1
            if large_mask_reject_count > 0:
                n_rejected_large_mask_frames += 1
            if pen_shape_reject_count > 0:
                n_rejected_shape_mismatch_frames += 1

            _update_pre_overlap_lock(ctx, row, pen_like_dets if pen_like_dets else valid_dets, meta_cts, frame_diag)

            state_now = _meta_state(row)
            rel_now = _meta_reliability(row)
            # reliability=T(transition)는 full-frame에서 흔하므로 weak로 보지 않는다.
            weak_state = weak_ocv_this_frame or rel_now in ("I",)
            group_like_state = state_now in ("group_occlusion", "merged", "sustained_overlap", "ambiguous", "near_touch")

            if fm >= 2 and len(pen_like_dets) >= 2 and ((not group_like_state and not weak_state) or not tracks_ready):
                prev_fidx = int(prev_vid_idx) if prev_vid_idx is not None else None
                frame_gap = int(frame_idx - prev_fidx) if prev_fidx is not None else 1
                cands = sorted(pen_like_dets[:2], key=lambda z: (-float(z.score), -z.area))
                cand0, cand1 = cands[0], cands[1]

                if not tracks_ready:
                    association_mode = "normal_update"
                    n_normal += 1
                    if meta_cts and len(meta_cts) >= 2:
                        d00 = _dist(cand0.centroid_xy, meta_cts[0]) + _dist(cand1.centroid_xy, meta_cts[1])
                        d01 = _dist(cand0.centroid_xy, meta_cts[1]) + _dist(cand1.centroid_xy, meta_cts[0])
                        assigned1, assigned2 = (cand0, cand1) if d00 <= d01 else (cand1, cand0)
                    else:
                        assigned1, assigned2 = cand0, cand1
                    ctx.kf1.init(assigned1.centroid_xy[0], assigned1.centroid_xy[1])
                    ctx.kf2.init(assigned2.centroid_xy[0], assigned2.centroid_xy[1])
                    ctx.track_feat1 = assigned1.app_feat.astype(np.float32).copy()
                    ctx.track_feat2 = assigned2.app_feat.astype(np.float32).copy()
                    n1f = float(np.linalg.norm(ctx.track_feat1))
                    n2f = float(np.linalg.norm(ctx.track_feat2))
                    if n1f > 1e-6:
                        ctx.track_feat1 = ctx.track_feat1 / n1f
                    if n2f > 1e-6:
                        ctx.track_feat2 = ctx.track_feat2 / n2f
                    ctx.last_mask1 = assigned1.mask.copy()
                    ctx.last_mask2 = assigned2.mask.copy()
                    ctx.last_det1 = assigned1
                    ctx.last_det2 = assigned2
                    tracks_ready = True
                    ctx.prev_processed_idx = frame_idx
                    decision_extra = {
                        "sam_update_used": True,
                        "bbox_source": "sam_mask",
                        "chosen_assignment": "keep",
                        "predict_only_reason": "",
                    }
                else:
                    res = _run_sam_two_mask_association(
                        ctx,
                        cand0,
                        cand1,
                        row,
                        frame_idx=frame_idx,
                        frame_gap=frame_gap,
                        frame_diag=frame_diag,
                        dt=dt,
                        r_strong=r_strong,
                        q_scale=q_scale,
                        p_inflate=p_inflate,
                        prev_mode=prev_mode,
                        metrics=result["metrics"],
                    )
                    assigned1 = res["assigned1"]
                    assigned2 = res["assigned2"]
                    hold1 = bool(res["hold1"])
                    hold2 = bool(res["hold2"])
                    association_mode = str(res["association_mode"])
                    decision_extra = dict(res)
                    swap_margin = abs(float(res["swap_cost"]) - float(res["keep_cost"]))

                    if association_mode == "locked_sam_update":
                        n_locked_sam_update += 1
                        if ctx.pre_overlap_lock_remaining > 0:
                            n_pre_overlap_lock += 1
                    elif association_mode == "recovery_matching":
                        n_recovery += 1
                    else:
                        n_normal += 1

                    if res.get("chosen_assignment") == "swap" and res.get("swap_allowed"):
                        n_actual_swap_frames += 1
                        id_swap_candidate_frames.append(int(frame_idx))
                    if res.get("recovery_swap_allowed"):
                        n_recovery_swap_allowed += 1
                    if res.get("recovery_swap_blocked"):
                        n_recovery_swap_blocked += 1
                    elif res.get("swap_block_reason") == "stationary_guard":
                        n_stationary_swap_blocked += 1
                    elif res.get("swap_preferred") and res.get("swap_block_reason") == "hysteresis":
                        n_swap_blocked_hysteresis += 1
                    elif res.get("swap_preferred") and "pre_overlap" in str(res.get("swap_block_reason")):
                        n_swap_blocked_pre_overlap += 1

            elif fm >= 2 and tracks_ready:
                if group_like_state:
                    association_mode = "group_hold"
                    n_group_hold += 1
                    hold_reason = "group_like_or_overlap_state"
                elif weak_state:
                    association_mode = "weak_hold"
                    n_weak_hold += 1
                    hold_reason = "weak_state_or_aux_only"
                else:
                    association_mode = "hold_last_reliable"
                    n_hold_last_reliable += 1
                    hold_reason = "pen_like_candidates_insufficient_or_unstable"
                decision_extra = {
                    "predict_only_reason": "",
                    "hold_reason": hold_reason,
                    "sam_update_used": False,
                    "bbox_source": "last_reliable",
                }
                if tracks_ready:
                    ctx.kf1.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
                    ctx.kf2.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
                    hold1 = ctx.last_det1 is not None
                    hold2 = ctx.last_det2 is not None
            elif len(valid_dets) == 1:
                association_mode = "group_occlusion"
                n_group += 1
                single_vis = valid_dets[0]
                predict_only_reason = "single_mask"
                decision_extra = {"predict_only_reason": predict_only_reason}
                if tracks_ready:
                    ctx.kf1.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
                    ctx.kf2.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
            else:
                association_mode = "predict_only"
                n_predict += 1
                if fm >= 2:
                    n_predict_mc2 += 1
                    predict_only_reason = "severe_mask_reject_or_empty"
                else:
                    predict_only_reason = "no_usable_masks"
                decision_extra = {"predict_only_reason": predict_only_reason}
                if tracks_ready:
                    ctx.kf1.predict(dt, q_scale=q_scale, p_inflate=p_inflate)
                    ctx.kf2.predict(dt, q_scale=q_scale, p_inflate=p_inflate)

        if association_mode in (
            "normal_update",
            "locked_sam_update",
            "recovery_matching",
            "cautious_update",
            "recovery_stabilizing",
        ) and assigned1 is not None and assigned2 is not None:
            rel_s = str(row.get("reliability") or "").strip().upper()
            if rel_s in ("A", "O") or meta_ia is True:
                reliable_c1 = ctx.kf1.state_xy()
                reliable_c2 = ctx.kf2.state_xy()
                reliable_v1 = ctx.kf1.velocity_xy()
                reliable_v2 = ctx.kf2.velocity_xy()

        result["metrics"]["frames_total"] += 1
        if fm >= 2 and len(dets_pre) > 0 and len(valid_dets) < 2:
            result["metrics"]["frames_with_0det_or_filtered"] += 1

        vis = frame_bgr.copy()
        _draw_label(vis, f"kf={kidx} f={frame_idx} mc={mc} fm={fm}", (8, 24), (180, 180, 180))
        _draw_label(
            vis,
            f"pen_like={len(pen_like_dets)} weak={int(bool(weak_ocv_this_frame))} group={_meta_state(row)}",
            (8, 100),
            (180, 180, 180),
        )

        if association_mode == "predict_only":
            if tracks_ready and ctx.kf1.ready:
                cx, cy = ctx.kf1.state_xy()
                x1, y1, x2, y2 = _bbox_around_pred(cx, cy, ctx.last_det1)
                _draw_dashed_rect(vis, x1, y1, x2, y2, color1, 2)
            if tracks_ready and ctx.kf2.ready:
                cx, cy = ctx.kf2.state_xy()
                x1, y1, x2, y2 = _bbox_around_pred(cx, cy, ctx.last_det2)
                _draw_dashed_rect(vis, x1, y1, x2, y2, color2, 2)
            if not tracks_ready and len(meta_boxes) >= 2:
                for i, (x1, y1, x2, y2) in enumerate(meta_boxes[:2]):
                    c = color1 if i == 0 else color2
                    cv2.rectangle(vis, (x1, y1), (x2, y2), c, 1)
            _draw_label(vis, "PREDICT_ONLY", (8, 50), (0, 165, 255))
        elif association_mode == "opencv_fallback":
            if tracks_ready and ctx.kf1.ready:
                cx, cy = ctx.kf1.state_xy()
                x1, y1, x2, y2 = _bbox_around_pred(cx, cy, ctx.last_det1)
                _draw_dashed_rect(vis, x1, y1, x2, y2, color1, 2)
            if tracks_ready and ctx.kf2.ready:
                cx, cy = ctx.kf2.state_xy()
                x1, y1, x2, y2 = _bbox_around_pred(cx, cy, ctx.last_det2)
                _draw_dashed_rect(vis, x1, y1, x2, y2, color2, 2)
            for x1, y1, x2, y2 in meta_boxes[:2]:
                cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 200, 120), 2)
            _draw_label(vis, "FALLBACK", (8, 50), (0, 200, 120))
        elif association_mode == "group_occlusion":
            if single_vis is not None:
                vis = _overlay(vis, single_vis.mask, (140, 140, 140), alpha * 0.5)
            if tracks_ready and ctx.kf1.ready:
                cx, cy = ctx.kf1.state_xy()
                x1, y1, x2, y2 = _bbox_around_pred(cx, cy, ctx.last_det1)
                cv2.rectangle(vis, (x1, y1), (x2, y2), color1, 1)
            if tracks_ready and ctx.kf2.ready:
                cx, cy = ctx.kf2.state_xy()
                x1, y1, x2, y2 = _bbox_around_pred(cx, cy, ctx.last_det2)
                cv2.rectangle(vis, (x1, y1), (x2, y2), color2, 1)
            if weak_ocv_this_frame:
                for x1, y1, x2, y2 in meta_boxes[:2]:
                    cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 200, 120), 1)
                _draw_label(vis, "GROUP + OCV weak", (8, 50), (0, 128, 255))
            else:
                _draw_label(vis, "GROUP_OCCLUSION / ID_UPDATE_OFF", (8, 50), (0, 128, 255))
        elif association_mode in ("hold_last_reliable", "group_hold", "weak_hold"):
            if tracks_ready and ctx.kf1.ready:
                cx, cy = ctx.kf1.state_xy()
                x1, y1, x2, y2 = _bbox_around_pred(cx, cy, ctx.last_det1)
                _draw_dashed_rect(vis, x1, y1, x2, y2, color1, 2)
            if tracks_ready and ctx.kf2.ready:
                cx, cy = ctx.kf2.state_xy()
                x1, y1, x2, y2 = _bbox_around_pred(cx, cy, ctx.last_det2)
                _draw_dashed_rect(vis, x1, y1, x2, y2, color2, 2)
            tag = association_mode.upper()
            _draw_label(vis, tag, (8, 50), (0, 165, 255))
            if hold_reason:
                _draw_label(vis, f"HOLD: {hold_reason}", (8, 76), (0, 180, 255))
        else:
            render1 = assigned1 if assigned1 is not None else (ctx.last_det1 if hold1 else None)
            render2 = assigned2 if assigned2 is not None else (ctx.last_det2 if hold2 else None)
            if render1 is not None:
                vis = _overlay(vis, render1.mask, color1, alpha if assigned1 is not None else alpha * 0.45)
                x1, y1, x2, y2 = render1.bbox_xyxy
                cv2.rectangle(vis, (x1, y1), (x2, y2), color1, 2)
                lab = "ID1(H)" if assigned1 is None else "ID1"
                if association_mode == "recovery_matching":
                    lab = "ID1(R)"
                elif association_mode == "recovery_stabilizing":
                    lab = "ID1(S)"
                elif association_mode == "cautious_update":
                    lab = "ID1(C)"
                _draw_label(vis, lab, (x1, max(20, y1 - 5)), color1)
            if render2 is not None:
                vis = _overlay(vis, render2.mask, color2, alpha if assigned2 is not None else alpha * 0.45)
                x1, y1, x2, y2 = render2.bbox_xyxy
                cv2.rectangle(vis, (x1, y1), (x2, y2), color2, 2)
                lab = "ID2(H)" if assigned2 is None else "ID2"
                if association_mode == "recovery_matching":
                    lab = "ID2(R)"
                elif association_mode == "recovery_stabilizing":
                    lab = "ID2(S)"
                elif association_mode == "cautious_update":
                    lab = "ID2(C)"
                _draw_label(vis, lab, (x1, max(20, y1 - 5)), color2)
            if association_mode == "recovery_matching":
                _draw_label(vis, "RECOVERY", (8, 76), (0, 220, 180))
            elif association_mode == "recovery_stabilizing":
                sub = "SWAP_BLOCKED" if ctx.last_recovery_lock_swap_blocked else "STABILIZING"
                _draw_label(vis, f"RECOVERY_LOCK / {sub}", (8, 76), (0, 200, 140))
            elif association_mode == "cautious_update":
                _draw_label(vis, "CAUTIOUS", (8, 76), (0, 200, 255))
            elif association_mode == "locked_sam_update":
                _draw_label(vis, "LOCKED_SAM_UPDATE", (8, 76), (0, 180, 255))
            elif association_mode == "pre_overlap_lock":
                _draw_label(vis, "PRE_OVERLAP_LOCK", (8, 76), (0, 180, 255))
            elif association_mode == "normal_update":
                _draw_label(vis, "NORMAL_UPDATE", (8, 76), (0, 220, 120))
        if decision_extra.get("hold_reason"):
            _draw_label(vis, f"hold_reason={decision_extra.get('hold_reason')}", (8, 126), (160, 160, 220))

        out_overlay = overlay_dir / f"kf_{kidx:06d}.png"
        cv2.imwrite(str(out_overlay), vis)

        if association_mode == "opencv_fallback":
            id_out: bool | str = "cautious"
        elif association_mode in ("predict_only", "group_occlusion", "hold_last_reliable", "group_hold", "weak_hold"):
            id_out = False
        else:
            id_out = meta_ia

        if association_mode == "opencv_fallback":
            obs_src = "opencv_fallback"
        elif association_mode == "group_occlusion":
            obs_src = "opencv_weak_aux" if weak_ocv_this_frame else "group_occlusion"
        elif association_mode == "predict_only":
            obs_src = "kalman_prediction"
        elif association_mode in ("hold_last_reliable", "group_hold", "weak_hold"):
            obs_src = "last_reliable_hold"
        else:
            obs_src = "sam_mask"

        tracks_payload = _build_tracks_payload(
            assigned1,
            assigned2,
            ctx.kf1,
            ctx.kf2,
            ctx.last_det1,
            ctx.last_det2,
            meta_boxes,
            tracks_ready,
            association_mode,
            observation_source_frame=obs_src,
        )

        result["frames"].append(
            {
                "keyframe_index": kidx,
                "frame_idx": frame_idx,
                "mask_count": mc,
                "initial_mask_count": int(initial_mask_count),
                "final_mask_count": int(final_mask_count),
                "retry_result": str(retry_result),
                "sam_status": sam_status,
                "association_mode": association_mode,
                "observation_source": obs_src,
                "id_update_allowed": id_out,
                "mask_quality": mask_quality_notes,
                "swap_margin": swap_margin,
                "recovery_lock_active": bool(
                    ctx.locked_id1_det_rank is not None
                    and (ctx.post_recovery_lock_remaining > 0 or association_mode == "recovery_stabilizing")
                ),
                "recovery_lock_remaining": int(ctx.post_recovery_lock_remaining),
                "locked_assignment": (
                    {
                        "ID1": f"mask_rank_{int(ctx.locked_id1_det_rank)}",
                        "ID2": f"mask_rank_{int(ctx.locked_id2_det_rank)}",
                    }
                    if ctx.locked_id1_det_rank is not None and ctx.locked_id2_det_rank is not None
                    else None
                ),
                "keep_cost": float(ctx.last_recovery_lock_keep_cost),
                "swap_cost": float(ctx.last_recovery_lock_swap_cost),
                "swap_candidate_blocked": bool(
                    association_mode == "recovery_stabilizing" and ctx.last_recovery_lock_swap_blocked
                ),
                "id_switch_allowed": bool(ctx.last_recovery_lock_id_switch_allowed),
                "frame_path": str(frame_path) if frame_path else "",
                "overlay_path": str(out_overlay.resolve()),
                "tracks": tracks_payload,
            }
        )

        strong_f = (
            tracks_ready
            and assigned1 is not None
            and assigned2 is not None
            and not hold1
            and not hold2
            and association_mode
            in (
                "normal_update",
                "locked_sam_update",
                "recovery_matching",
                "cautious_update",
                "recovery_stabilizing",
            )
        )
        if strong_f:
            ctx.fragile_streak = 0
            ctx.recovery_delta_ring.clear()
        elif association_mode not in ("recovery_matching", "cautious_update", "recovery_stabilizing"):
            ctx.recovery_delta_ring.clear()
            if tracks_ready and association_mode in ("predict_only", "opencv_fallback", "group_occlusion"):
                ctx.fragile_streak = int(min(ctx.fragile_streak + 1, 60))
            elif tracks_ready and association_mode == "normal_update" and (hold1 or hold2):
                ctx.fragile_streak = int(min(ctx.fragile_streak + 1, 60))

        if valid_dets:
            for i, cd in enumerate(valid_dets[:2]):
                bx = list(cd.bbox_xyxy)
                ar = float((max(1, cd.bbox_xyxy[2] - cd.bbox_xyxy[0] + 1) * max(1, cd.bbox_xyxy[3] - cd.bbox_xyxy[1] + 1)) / max(frame_area, 1.0))
                decision_extra[f"candidate_{i}_bbox"] = bx
                decision_extra[f"candidate_{i}_area_ratio"] = ar
        decision_extra["raw_candidate_count"] = int(len(dets_pre))
        decision_extra["pen_like_candidate_count"] = int(len(pen_like_dets))
        decision_extra["rejected_by_pen_shape_count"] = int(pen_shape_reject_count)
        decision_extra["rejected_by_large_mask_count"] = int(large_mask_reject_count)
        decision_extra["previous_id1_bbox"] = list(ctx.last_det1.bbox_xyxy) if ctx.last_det1 is not None else None
        decision_extra["previous_id2_bbox"] = list(ctx.last_det2.bbox_xyxy) if ctx.last_det2 is not None else None
        decision_extra["chosen_id1_candidate"] = int(assigned1.det_rank) if assigned1 is not None else None
        decision_extra["chosen_id2_candidate"] = int(assigned2.det_rank) if assigned2 is not None else None
        decision_extra["weak_opencv_aux"] = bool(weak_ocv_this_frame)
        if hold_reason and not decision_extra.get("hold_reason"):
            decision_extra["hold_reason"] = hold_reason
        if predict_only_reason:
            decision_extra["predict_only_reason"] = predict_only_reason
        log_entry = _frame_decision_log_entry(
            frame_idx=frame_idx,
            kidx=kidx,
            row=row,
            mask_count=mc,
            valid_dets=valid_dets,
            mask_quality_notes=mask_quality_notes,
            association_mode=association_mode,
            assigned1=assigned1,
            assigned2=assigned2,
            hold1=hold1,
            hold2=hold2,
            gate_stats=gate_stats,
            decision_extra=decision_extra,
        )
        frame_decision_logs.append(log_entry)
        if fm >= 2 and log_entry.get("update_mode") == "PREDICT_ONLY":
            print(
                f"[assoc_debug] f={frame_idx} state={log_entry.get('state')} "
                f"mc={mc} valid_masks={len(valid_dets)} fail={log_entry.get('fail_reason')} "
                f"mode={association_mode} reason={log_entry.get('predict_only_reason')} "
                f"src1={log_entry.get('track1_source')} src2={log_entry.get('track2_source')}"
            )

        ctx.prev_meta_state = _meta_state(row)
        prev_mode = association_mode
        prev_vid_idx = frame_idx

    n_in = len(rows)
    n_tr = len(result["frames"])
    n_ov = len(list(overlay_dir.glob("*.png")))
    expected_kf = set(int(r.get("keyframe_index", 0)) for r in rows)
    got_kf = set(int(f["keyframe_index"]) for f in result["frames"])
    missing_kf = sorted(expected_kf - got_kf)
    seq_fidx = [int(r.get("frame_idx", -1)) for r in rows]
    res_fidx = [int(f["frame_idx"]) for f in result["frames"]]
    mismatch_positions = [i for i, (a, b) in enumerate(zip(seq_fidx, res_fidx)) if a != b]

    n_retry_used = sum(1 for r in sam_retry_rows if r.get("retry_used"))
    n_retry_recovered = sum(
        1
        for r in sam_retry_rows
        if r.get("retry_used")
        and int(r.get("mask_count_after_retry", 0) or 0)
        > int(r.get("mask_count_initial", 0) or 0)
    )
    missing_frame_idx_list = sorted(set(seq_fidx) - set(res_fidx))

    val = {
        "input_keyframes": n_in,
        "mask_count_0": n0,
        "mask_count_1": n1,
        "mask_count_ge2": n2p,
        "retry_result_0->0": int(retry_bucket_ctr.get("0->0", 0)),
        "retry_result_0->1": int(retry_bucket_ctr.get("0->1", 0)),
        "retry_result_0->2": int(retry_bucket_ctr.get("0->2", 0)),
        "retry_result_1->0": int(retry_bucket_ctr.get("1->0", 0)),
        "retry_result_1->1": int(retry_bucket_ctr.get("1->1", 0)),
        "retry_result_1->2": int(retry_bucket_ctr.get("1->2", 0)),
        "retry_result_other": {k: int(v) for k, v in sorted(retry_bucket_ctr.items()) if k not in ("0->0", "0->1", "0->2", "1->0", "1->1", "1->2")},
        "retry_used_frames": n_retry_used,
        "retry_recovered_frames": n_retry_recovered,
        "predict_only_frames": n_predict,
        "group_occlusion_frames": n_group,
        "opencv_fallback_frames": n_opencv_fb,
        "weak_opencv_aux_frames": n_weak_opencv_aux,
        "adaptive_kalman_predict_frames": n_adaptive_kf_frames,
        "adaptive_process_noise_nondefault_frames": n_adaptive_nondefault_frames,
        "high_motion_frames": n_high_motion,
        "recovery_matching_frames": n_recovery,
        "recovery_stabilizing_frames": n_recovery_stabilizing,
        "recovery_swap_blocked_under_lock_frames": n_recovery_swap_blocked,
        "cautious_update_frames": n_cautious,
        "normal_update_frames": n_normal,
        "locked_sam_update_frames": n_locked_sam_update,
        "hold_last_reliable_frames": n_hold_last_reliable,
        "group_hold_frames": n_group_hold,
        "weak_hold_frames": n_weak_hold,
        "pen_like_candidate_frames": n_pen_like_candidate_frames,
        "rejected_large_mask_frames": n_rejected_large_mask_frames,
        "rejected_shape_mismatch_frames": n_rejected_shape_mismatch_frames,
        "valid_masks_after_fix": n_valid_masks_after_fix,
        "pre_overlap_lock_frames": n_pre_overlap_lock,
        "predict_only_with_mc2_frames": n_predict_mc2,
        "mask_quality_rejected_total": n_mask_rejected,
        "far_from_kalman_rejected_count": n_far_kalman_rejected,
        "far_from_kalman_penalty_only_count": n_far_kalman_penalty_only,
        "stationary_swap_blocked_frames": n_stationary_swap_blocked,
        "actual_swap_frames": n_actual_swap_frames,
        "swap_blocked_by_hysteresis": n_swap_blocked_hysteresis,
        "swap_blocked_by_pre_overlap_lock": n_swap_blocked_pre_overlap,
        "recovery_swap_allowed_frames": n_recovery_swap_allowed,
        "recovery_swap_blocked_frames": n_recovery_swap_blocked,
        "recovery_window_assignment_changes": n_recovery_window_assignment_changes,
        "recovery_window_flip_frame_idxs": recovery_consensus_flip_frames,
        "recovery_candidate_window": RECOVERY_CANDIDATE_WINDOW,
        "id_swap_candidate_frames": id_swap_candidate_frames,
        "tracks_json_frames": n_tr,
        "overlay_frames": n_ov,
        "missing_keyframe_index": missing_kf,
        "missing_frame_idx_list": missing_frame_idx_list,
        "missing_frame_idx_positions": mismatch_positions,
        "counts_match": bool(n_in == n_tr == n_ov),
    }
    result["validation"] = val

    print("[associate_ids 검증]")
    for k, v in val.items():
        print(f"  {k}: {v}")

    out_json = out_dir / "tracks.json"
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    log_path = out_dir / "frame_decision_log.jsonl"
    with log_path.open("w", encoding="utf-8") as lf:
        for entry in frame_decision_logs:
            lf.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(f"[associate_ids] frame_decision_log -> {log_path}")

    return out_json


def export_association_videos(
    frames_dir: Path,
    masks_dir: Path,
    meta_path: Path,
    out_dir: Path,
    *,
    fps: float = 30.0,
) -> dict[str, str]:
    """raw_sam_overlay.mp4, associated_overlay.mp4, compare_raw_vs_associated.mp4"""
    # associate_ids.py is executed as `python utils\associate_ids.py`,
    # so `utils/` is on sys.path and we should import the sibling module directly.
    from association_overlay_export import (
        export_associated_overlay,
        export_compare_side_by_side,
        export_raw_sam_overlay,
    )

    for old_mp4 in (
        out_dir / "raw_sam_overlay.mp4",
        out_dir / "associated_overlay.mp4",
        out_dir / "compare_raw_vs_associated.mp4",
    ):
        if old_mp4.is_file():
            try:
                old_mp4.unlink()
            except OSError:
                pass

    raw_dir = out_dir / "raw_sam_overlay_frames"
    raw_mp4 = export_raw_sam_overlay(frames_dir, masks_dir, meta_path, raw_dir, fps=fps)
    assoc_mp4 = out_dir / "associated_overlay.mp4"
    export_associated_overlay(out_dir / "overlay_frames", assoc_mp4, fps=fps)
    cmp_mp4 = out_dir / "compare_raw_vs_associated.mp4"
    export_compare_side_by_side(raw_dir, out_dir / "overlay_frames", cmp_mp4, fps=fps)
    return {
        "raw_sam_overlay": str(raw_mp4),
        "associated_overlay": str(assoc_mp4),
        "compare_raw_vs_associated": str(cmp_mp4),
    }


def write_association_report(
    out_dir: Path,
    result: dict[str, Any],
    *,
    video_paths: Optional[dict[str, str]] = None,
    note: str = "",
) -> Path:
    val = result.get("validation") or {}
    report = out_dir / "association_report.md"
    lines = [
        "# Association report",
        "",
        note or "SAM3 masks were generated successfully; issues were primarily in association.",
        "",
        "## SAM3 (input)",
        f"- input_keyframes: {val.get('input_keyframes')}",
        f"- mask_count_ge2: {val.get('mask_count_ge2')}",
        f"- mask_count_1: {val.get('mask_count_1')}",
        f"- mask_count_0: {val.get('mask_count_0')}",
        "",
        "## Association modes (after)",
        f"- normal_update_frames: **{val.get('normal_update_frames')}**",
        f"- predict_only_frames: {val.get('predict_only_frames')}",
        f"- recovery_stabilizing_frames: {val.get('recovery_stabilizing_frames')}",
        f"- recovery_matching_frames: {val.get('recovery_matching_frames')}",
        f"- pre_overlap_lock_frames: {val.get('pre_overlap_lock_frames')}",
        f"- cautious_update_frames: {val.get('cautious_update_frames')}",
        f"- mask_quality_rejected_total: {val.get('mask_quality_rejected_total')}",
        f"- id_swap_candidate_frames: {val.get('id_swap_candidate_frames')}",
        "",
        "## Overlays",
    ]
    if video_paths:
        for k, v in video_paths.items():
            lines.append(f"- **{k}**: `{v}`")
    else:
        lines.append("- (videos not exported)")
    lines.append("")
    lines.append("## Per-frame log")
    lines.append(f"- `{out_dir / 'frame_decision_log.jsonl'}`")
    report.write_text("\n".join(lines), encoding="utf-8")
    print(f"[associate_ids] report -> {report}")
    return report



def _build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Associate SAM3 masks into 2 IDs (pen prototype).")
    p.add_argument(
        "--frames-dir",
        required=True,
        help="이미지 폴더: frame_******.jpg 또는 keyframe_extractor 형식 ******_f******_<reason>.jpg",
    )
    p.add_argument(
        "--masks-dir",
        required=True,
        help="SAM3 마스크: frame_******_mask**_s*.png 또는 키프레임 stem에 이어지는 _mask**_s*.png",
    )
    p.add_argument("--out-dir", required=True, help="Output directory")
    p.add_argument(
        "--keyframes-meta",
        type=Path,
        default=None,
        help="keyframes_meta.json (sam_keyframes 순서로 전 프레임 처리). 생략 시 frames-dir 부모의 keyframes_meta.json",
    )
    p.add_argument("--topk", type=int, default=2)
    p.add_argument("--alpha", type=float, default=0.35)
    p.add_argument(
        "--no-export-overlays",
        action="store_true",
        help="Skip raw_sam_overlay / compare MP4 export",
    )
    p.add_argument("--overlay-fps", type=float, default=30.0)
    p.add_argument(
        "--stable-mode",
        action="store_true",
        help="Use simplified stable association (associate_ids_stable.py policy).",
    )
    return p


if __name__ == "__main__":
    args = _build_argparser().parse_args()
    out_dir = Path(args.out_dir)
    if args.stable_mode:
        from associate_ids_stable import run_association_stable

        tracks = run_association_stable(
            Path(args.frames_dir),
            Path(args.masks_dir),
            out_dir,
            keyframes_meta=args.keyframes_meta,
            topk=int(args.topk),
            alpha=float(args.alpha),
            export_overlays=not bool(args.no_export_overlays),
            overlay_fps=float(args.overlay_fps),
        )
        print(f"Saved (stable mode): {tracks}")
        raise SystemExit(0)
    tracks = run_association(
        Path(args.frames_dir),
        Path(args.masks_dir),
        out_dir,
        keyframes_meta=args.keyframes_meta,
        topk=int(args.topk),
        alpha=float(args.alpha),
        export_overlays=not bool(args.no_export_overlays),
        overlay_fps=float(args.overlay_fps),
    )
    result = json.loads(tracks.read_text(encoding="utf-8"))
    video_paths = None
    if not args.no_export_overlays:
        meta = args.keyframes_meta or Path(args.frames_dir).parent / "keyframes_meta.json"
        video_paths = export_association_videos(
            Path(args.frames_dir),
            Path(args.masks_dir),
            Path(meta),
            out_dir,
            fps=float(args.overlay_fps),
        )
    write_association_report(
        out_dir,
        result,
        video_paths=video_paths,
        note="black_pen / beige_pen run — compare raw SAM3 vs associated overlay.",
    )
    print(f"Saved: {tracks}")

