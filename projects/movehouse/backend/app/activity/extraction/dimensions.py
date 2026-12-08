"""Read explicit millimetre dimensions from PDF text and vector end ticks.

Optional, local PDF support. No OCR, inferred numbers, or physical measurements.
Only short perpendicular ticks bracketing a centred numeric label are accepted.
The caller must declare the document's unit; unitless numbers are never guessed.
"""

from dataclasses import asdict, dataclass
import math
import re
import statistics


@dataclass(frozen=True)
class Dimension:
    text: str
    length_cm: float
    axis: str
    start_pt: tuple[float, float]
    end_pt: tuple[float, float]
    text_box_pt: tuple[float, float, float, float]

    @property
    def cm_per_pt(self):
        return self.length_cm / math.dist(self.start_pt, self.end_pt)

    def as_dict(self):
        return {
            **asdict(self),
            "cm_per_pt": self.cm_per_pt,
            "provenance": "reported_document_dimension",
        }


def read_dimensions(words, segments, *, unit):
    if unit != "mm":
        raise ValueError("Explicit millimetre document unit is required")
    found = []
    for word in words:
        x0, y0, x1, y1, text = word[:5]
        if not re.fullmatch(r"\d{3,5}", text) or not 100 <= int(text) <= 50000:
            continue
        axis = "x" if x1 - x0 >= y1 - y0 else "y"
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        center, cross = (cx, cy) if axis == "x" else (cy, cx)
        ticks = []
        for a, b in segments:
            along_a, cross_a = a if axis == "x" else a[::-1]
            along_b, cross_b = b if axis == "x" else b[::-1]
            if abs(along_a - along_b) > 0.2 or not 2 <= abs(cross_b - cross_a) <= 18:
                continue
            if min(cross_a, cross_b) - 3 <= cross <= max(cross_a, cross_b) + 3:
                ticks.append((along_a + along_b) / 2)
        ticks = sorted(set(round(t, 2) for t in ticks))
        before = [
            t for t in ticks if t < center - (x1 - x0 if axis == "x" else y1 - y0) / 2
        ]
        after = [
            t for t in ticks if t > center + (x1 - x0 if axis == "x" else y1 - y0) / 2
        ]
        if not before or not after:
            continue
        lo, hi = before[-1], after[0]
        if hi - lo < 10 or abs((lo + hi) / 2 - center) > 0.18 * (hi - lo):
            continue
        a, b = ((lo, cross), (hi, cross)) if axis == "x" else ((cross, lo), (cross, hi))
        found.append(Dimension(text, int(text) / 10, axis, a, b, (x0, y0, x1, y1)))
    return found


def calibrate(dimensions, *, max_deviation=0.02, min_count=3):
    """Require a majority, >=3 agreeing labels, and independent x/y evidence.

    Brochure drawings are approximate: keep every rejected dimension in the report.
    A fitted scale is an estimate, never a verified interior clear dimension.
    """
    if len(dimensions) < min_count:
        raise ValueError("Not enough explicit dimensions for calibration")
    median = statistics.median(d.cm_per_pt for d in dimensions)
    used = [d for d in dimensions if abs(d.cm_per_pt / median - 1) <= max_deviation]
    if (
        len(used) < min_count
        or len(used) <= len(dimensions) / 2
        or {d.axis for d in used} != {"x", "y"}
    ):
        raise ValueError("Dimensions do not support a consistent two-axis scale")
    while True:
        scale = statistics.median(d.cm_per_pt for d in used)
        trimmed = [d for d in used if abs(d.cm_per_pt / scale - 1) <= max_deviation]
        if len(trimmed) == len(used):
            break
        used = trimmed
        if (
            len(used) < min_count
            or len(used) <= len(dimensions) / 2
            or {d.axis for d in used} != {"x", "y"}
        ):
            raise ValueError("Scale residual exceeds tolerance")
    return {
        "cm_per_pt": scale,
        "provenance": "estimated",
        "max_relative_residual": max(abs(d.cm_per_pt / scale - 1) for d in used),
        "used": [d.as_dict() for d in used],
        "rejected": [d.as_dict() for d in dimensions if d not in used],
    }


def read_page(page, clip, *, unit):
    """PyMuPDF page adapter; import/render dependencies stay outside the server."""
    x0, y0, x1, y1 = clip
    words = [
        w
        for w in page.get_text("words")
        if x0 <= w[0] <= w[2] <= x1 and y0 <= w[1] <= w[3] <= y1
    ]
    segments = [
        (tuple(i[1]), tuple(i[2]))
        for drawing in page.get_drawings()
        for i in drawing["items"]
        if i[0] == "l"
    ]
    return read_dimensions(words, segments, unit=unit)
