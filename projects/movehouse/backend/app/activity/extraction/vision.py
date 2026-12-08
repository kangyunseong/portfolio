"""OpenCV floorplan geometry: walls, door gaps and room outlines in image pixels.

Works on drawn plans with dark, thick, axis-aligned walls on a light or coloured floor (the usual Korean listing plan):
1. dark grey or black pixels (Otsu threshold over the unsaturated pixels; coloured floor fills such as wood or
   tiles are not walls); wall thickness `t` from the distance transform;
2. thin strokes (text, door swing arcs, furniture outlines) removed by an opening with a t/2 kernel;
3. horizontal and vertical wall strokes (openings with 3t-long line kernels), each connected stroke a segment;
4. gaps: from each segment end, walk along its centre line; wall pixels met after a gap of 1.5t to `max_gap_px`
   make a candidate (a gap at a corner, against a crossing wall, included);
5. each gap is read by its drawn symbol: a swing arc (radius = gap) -> a door; lines along the gap -> a window or
   sliding panel (kept as wall); neither -> a plain gap;
6. the gaps are sealed and the light regions not touching the image border are the rooms (interior faces); a
   plain gap between two rooms is opened again (no wall is drawn there: one open space, e.g. kitchen and
   living room), a plain gap to the outside stays a door candidate;
7. each room outline is simplified and snapped to horizontal / vertical edges.
Everything is in pixels. Centimetres need a scale (app/ai/extraction.py); this module never makes one up.
Non-rectilinear plans, hatched walls and photos of plans with perspective are not handled (reported in `notes`).
"""

import os
from dataclasses import dataclass, field

# Decompression-bomb guard: OpenCV refuses images above this many pixels (read when an image is decoded).
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(40_000_000))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_SIDE_PX = 8000
MIN_SIDE_PX = 100
# Colour as chroma (max - min of B, G, R, 0..255), not HSV saturation, which jumps to 255 on a near-black pixel
# with a little colour noise (the black walls of the lee plan came out hollow).
WALL_CHROMA_MAX = 25  # walls are black or grey: a more coloured pixel (wood, tile, carpet fill) is floor
INK_GRAY_MAX = (
    200  # symbol strokes (arcs, glazing lines) are grey or darker and colourless ...
)
INK_CHROMA_MAX = 20
INK_DARK_MAX = 70  # ... or very dark (an anti-aliased stroke on a coloured floor picks up the floor's colour)
SWING_SHARE = 0.75  # share of the quarter circle (radius = gap) that must be drawn for a swing door
SWING_CONTRAST = 0.3  # and by this much more than on circles of 0.7 and 1.2 x the radius (lines and texture that
#                       happen to cross the arc cross those too; lee and park plans of 2026-10-30)
SIDE_PROBE_T = 2.5  # each side of a gap is probed up to this many wall thicknesses out (3: CubiCasa doors lost;
#                    2: the lee bathroom door, 2.3 t from its bathroom past a sliver, led "outside")
OPEN_PLAIN_T = 6.0  # a gap between rooms without a symbol and wider than this many wall thicknesses is open space
GLAZING_SHARE = 0.85  # share of a line along the gap that must be drawn for a window / sliding panel
STROKE_T = 1.4  # a horizontal or vertical wall stroke is at least this many wall thicknesses long
CLOSE_BREAKS = 1.3  # wall breaks narrower than this many wall thicknesses are closed (doors are 1.5 t or wider)
MAX_GAP_SHARE = 0.6  # longest gap searched, as a share of the shorter image side (was 0.3, then 0.4: a 4.6 m window
#                     on park, then the windows of small studio plans spanning most of the far wall, were missed) ...
DOOR_GAP_SHARE = 0.4  # ... but a gap longer than this share is kept only when drawn as a window: longer plain or
#                       swing "gaps" were walks across rooms (CubiCasa door widths off by 30 cm at 0.6)


class ImageError(ValueError):
    pass


@dataclass
class VisionRoom:
    label: int
    polygon: list[
        tuple[float, float]
    ]  # interior outline (wall faces), pixels, rectilinear
    area_px: float
    center: tuple[float, float]


@dataclass
class VisionDoor:
    start: tuple[float, float]  # on the wall centre line, pixels
    end: tuple[float, float]
    width_px: float
    axis: str  # "h": in a horizontal wall, "v": in a vertical wall
    rooms: tuple[int, int]  # room labels on each side; 0 = outside the plan
    # "swing": a door swing arc is drawn; "sliding": lines along the gap between two rooms; "plain": no symbol (an
    # opening, a door whose symbol was not recognised, or not a door)
    symbol: str = "plain"
    hinge: tuple[float, float] | None = None  # swing: the jamb the arc is centred on
    swing_room: int | None = (
        None  # swing: the room label on the side the leaf opens into
    )


@dataclass
class VisionResult:
    width: int
    height: int
    wall_px: float
    rooms: list[VisionRoom] = field(default_factory=list)
    doors: list[VisionDoor] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    labels: np.ndarray | None = None  # room label per pixel (0: wall or outside)
    windows: list[VisionDoor] = field(
        default_factory=list
    )  # gaps to the outside with lines along them: wall
    swing_gaps: list[tuple] = field(
        default_factory=list
    )  # raw arc evidence, even when both room sides were lost
    room_types: dict[int, str] = field(default_factory=dict)
    source: str = "opencv"


def decode(image_bytes: bytes, colour: bool = False) -> np.ndarray:
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ImageError(f"image larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
    data = np.frombuffer(image_bytes, np.uint8)
    try:
        image = cv2.imdecode(data, cv2.IMREAD_COLOR if colour else cv2.IMREAD_GRAYSCALE)
    except cv2.error as error:  # e.g. above OPENCV_IO_MAX_IMAGE_PIXELS
        raise ImageError(
            f"the image could not be decoded ({str(error)[:80]})"
        ) from error
    if image is None:
        raise ImageError("the image could not be decoded")
    h, w = image.shape[:2]
    if max(h, w) > MAX_SIDE_PX or min(h, w) < MIN_SIDE_PX:
        raise ImageError(
            f"image size {w}x{h} px outside {MIN_SIDE_PX}-{MAX_SIDE_PX} px"
        )
    return image


def _segments(mask: np.ndarray, axis: str) -> list[tuple[int, int, int, int]]:
    """Bounding boxes (x0, y0, x1, y1) of the wall strokes of one direction."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    return [
        (int(x), int(y), int(x + w - 1), int(y + h - 1))
        for x, y, w, h, area in stats[1:]
        if area > 0
    ]


def _same_gap(axis: str, lo, hi, other_lo, other_hi, t: float) -> bool:
    """Two gaps of one axis: the same ends within a wall thickness, or parallel within two wall thicknesses and
    overlapping over most of the longer one (a door next to a longer gap stays a gap of its own)."""
    if all(abs(p - q) <= t for p, q in zip((*lo, *hi), (*other_lo, *other_hi))):
        return True
    i, j = (0, 1) if axis == "h" else (1, 0)  # i: along the gap, j: across it
    if abs(lo[j] - other_lo[j]) > 2 * t:
        return False
    overlap = min(hi[i], other_hi[i]) - max(lo[i], other_lo[i])
    return overlap >= 0.6 * max(hi[i] - lo[i], other_hi[i] - other_lo[i])


def _centre(run: np.ndarray, origin: int) -> float:
    """Centre of the wall pixels in one row or column of a stroke's bounding box."""
    on = np.nonzero(run)[0]
    return origin + (float(on.min() + on.max()) / 2 if on.size else (len(run) - 1) / 2)


def _walk(
    walls: np.ndarray, x: float, y: float, dx: int, dy: int, start: int, limit: int
) -> int | None:
    """Distance from (x, y) along (dx, dy) to the first wall pixel after leaving the stroke, or None."""
    h, w = walls.shape
    left = False
    for step in range(1, limit + start + 1):
        px, py = int(round(x + dx * step)), int(round(y + dy * step))
        if not (0 <= px < w and 0 <= py < h):
            return None
        on = walls[py, px] > 0
        if not left:
            if not on:
                left = True
                gap_start = step
            continue
        if on:
            return gap_start, step
    return None


def analyze_floorplan(
    image_bytes: bytes,
    max_gap_px: float | None = None,
    wall_px: float | None = None,
    hatch_px: int | None = None,
    outline_px: int | None = None,
) -> VisionResult:
    """`wall_px`: the wall thickness to work with instead of the estimate (app/ai/extraction.py tries several when the
    scale is known). `hatch_px`: read walls drawn as outlines with hatching (two lines and cross-hatch between them,
    as architectural drawings do): the drawn strokes are closed over gaps up to this size into solid bands first."""
    image = decode(image_bytes, colour=True)
    base = analyze_floorplan(image_bytes) if outline_px else None
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    chroma = image.max(axis=2).astype(np.int16) - image.min(axis=2)
    h, w = gray.shape
    plain = chroma <= WALL_CHROMA_MAX
    # Was: Otsu over all pixels, which in a plan with wood-coloured floors put the floors with the walls (the
    # bedrooms of the park plan of 2026-10-30 vanished). The walls are the dark class of the colourless pixels.
    threshold = 127.0
    if plain.any():
        threshold, _ = cv2.threshold(
            gray[plain].reshape(1, -1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
        )
    dark = (((gray <= threshold) & plain) * 255).astype(np.uint8)
    ink = (
        ((gray <= INK_GRAY_MAX) & (chroma <= INK_CHROMA_MAX)) | (gray <= INK_DARK_MAX)
    ).astype(np.uint8)
    if outline_px:
        # Fill only between long parallel ink strokes. Closing the whole image
        # also fills text, door arcs and furniture symbols; directional strokes
        # exclude these before any band is filled.
        span = max(30, 4 * outline_px)
        horizontal_lines = cv2.morphologyEx(
            ink * 255, cv2.MORPH_OPEN, np.ones((1, span), np.uint8)
        )
        vertical_lines = cv2.morphologyEx(
            ink * 255, cv2.MORPH_OPEN, np.ones((span, 1), np.uint8)
        )
        bands = cv2.bitwise_or(
            cv2.morphologyEx(
                horizontal_lines, cv2.MORPH_CLOSE, np.ones((outline_px, 1), np.uint8)
            ),
            cv2.morphologyEx(
                vertical_lines, cv2.MORPH_CLOSE, np.ones((1, outline_px), np.uint8)
            ),
        )
        dark = cv2.bitwise_or(dark, bands)
    if hatch_px:
        # hatched or outlined walls: every drawn stroke, closed over the hatch spacing into solid bands (CubiCasa
        # architectural plans of 2026-11-01: walls were never dark solid pixels, wall IoU 0.05)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (hatch_px, hatch_px))
        dark = cv2.morphologyEx(ink * 255, cv2.MORPH_CLOSE, kernel)
    distance = cv2.distanceTransform(dark, cv2.DIST_L2, 5)
    values = distance[dark > 0]
    if values.size == 0:
        return VisionResult(w, h, 0.0, notes=["no dark strokes (walls) found"])
    if (
        values.size == dark.size
    ):  # no light background at all: the distance transform has no zero to measure from
        return VisionResult(
            w,
            h,
            0.0,
            notes=[
                "the whole image is dark: no walls drawn on a light background found"
            ],
        )
    t = (
        max(3.0, float(wall_px))
        if wall_px
        else max(3.0, _stroke_width(distance, dark, values))
    )
    if base is not None:
        half = int(np.ceil(max(t * 2, outline_px) / 2))
        for axis, a, b in base.swing_gaps:
            if axis == "h":
                lo, hi = (a[0], a[1] - half), (b[0], b[1] + half)
            else:
                lo, hi = (a[0] - half, a[1]), (b[0] + half, b[1])
            cv2.rectangle(
                dark,
                tuple(int(round(p)) for p in lo),
                tuple(int(round(p)) for p in hi),
                0,
                -1,
            )
    k = max(1, int(round(t * 0.5)))
    walls = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    # breaks narrower than a door's 1.5 t closed: plan editors draw a light node circle on every wall corner and
    # joint (park plan of 2026-10-30), which otherwise opened each room to the outside
    c = max(3, int(round(CLOSE_BREAKS * t)))
    walls = cv2.morphologyEx(
        walls, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (c, c))
    )
    # strokes from STROKE_T wall thicknesses long: was 3 t, which left out the short wall piece between a corner and
    # a window, so the window was never sealed and the room behind it was lost (lee plan of 2026-10-30)
    line = max(3, int(round(STROKE_T * t)))
    horizontal = cv2.morphologyEx(walls, cv2.MORPH_OPEN, np.ones((1, line), np.uint8))
    vertical = cv2.morphologyEx(walls, cv2.MORPH_OPEN, np.ones((line, 1), np.uint8))
    max_gap = int(max_gap_px if max_gap_px else MAX_GAP_SHARE * min(h, w))
    min_gap = int(1.5 * t)
    notes = [
        f"wall thickness about {t:.1f} px; door gaps searched between {min_gap} and {max_gap} px"
    ]

    gaps, breaks = (
        [],
        [],
    )  # breaks: gaps too short for a door between two pieces of one wall, always sealed
    for axis, mask in (("h", horizontal), ("v", vertical)):
        for x0, y0, x1, y1 in _segments(mask, axis):
            # each end on the centre of the stroke at that end, not of the whole component: a solid block can join
            # two walls at different heights into one component (park plan of 2026-10-30: a door looked for 10 px
            # off its wall)
            if axis == "h":
                ends = [
                    ((x1, _centre(mask[y0 : y1 + 1, x1], y0)), 1, 0),
                    ((x0, _centre(mask[y0 : y1 + 1, x0], y0)), -1, 0),
                ]
            else:
                ends = [
                    ((_centre(mask[y1, x0 : x1 + 1], x0), y1), 0, 1),
                    ((_centre(mask[y0, x0 : x1 + 1], x0), y0), 0, -1),
                ]
            for (ex, ey), dx, dy in ends:
                found = _walk(walls, ex, ey, dx, dy, 0, max_gap)
                if found is None:
                    continue
                g0, g1 = found
                a = (ex + dx * g0, ey + dy * g0)
                b = (ex + dx * (g1 - 1), ey + dy * (g1 - 1))
                # was: dropped, leaving the break open (a node circle in a straight wall, park plan of 2026-10-30)
                (breaks if g1 - g0 < min_gap else gaps).append(
                    (axis, min(a, b), max(a, b))
                )
    # one gap is usually found from both of its ends, and a gap next to a corner from both wall faces (two parallel
    # walks a little over a wall thickness apart: the strip between them came out as outside, park plan 2026-10-30)
    unique = []
    for axis, a, b in gaps:
        lo, hi = (min(a, b), max(a, b))
        if not any(
            axis == u[0] and _same_gap(axis, lo, hi, u[1], u[2], t) for u in unique
        ):
            unique.append((axis, lo, hi))

    near_ink = cv2.dilate(ink, np.ones((5, 5), np.uint8))
    symbols = [_symbol(ink, axis, a, b, t, near_ink) for axis, a, b in unique]
    door_gap = DOOR_GAP_SHARE * min(h, w)
    kept = [
        i
        for i, ((axis, a, b), symbol) in enumerate(zip(unique, symbols))
        if symbol[0] == "glazed" or abs(b[0] - a[0]) + abs(b[1] - a[1]) + 1 <= door_gap
    ]
    unique, symbols = [unique[i] for i in kept], [symbols[i] for i in kept]

    # a door drawn inside a longer gap on the same wall line (a walk past the jamb): the shorter one with a symbol
    # stays, the longer one goes (park plan of 2026-11-01: a 40 px bathroom door inside a 114 px "door", and the two
    # then blocked each other in the draft)
    def span(g):
        axis, a, b = g
        i = 0 if axis == "h" else 1
        return axis, a[1 - i], a[i], b[i]

    by_length = sorted(
        range(len(unique)),
        key=lambda i: (
            abs(unique[i][2][0] - unique[i][1][0])
            + abs(unique[i][2][1] - unique[i][1][1])
        ),
    )
    drop = set()
    for n, i in enumerate(by_length):
        if symbols[i][0] == "plain":
            continue
        ai, ci, lo_i, hi_i = span(unique[i])
        for j in by_length[n + 1 :]:
            aj, cj, lo_j, hi_j = span(unique[j])
            overlap = min(hi_i, hi_j) - max(lo_i, lo_j)
            if (
                aj == ai
                and abs(cj - ci) <= t
                and overlap >= 0.5 * (hi_i - lo_i)
                and (hi_j - lo_j) > (hi_i - lo_i) + t
            ):
                drop.add(j)
    # A swing arc/leaf can create a second, plain gap through the opening's
    # sweep. Sealing that gap would cut off the real door from its room.
    # Suppress only a parallel plain gap inside the evidenced swing side;
    # no source wall pixels are removed here.
    for i, symbol in enumerate(symbols):
        if symbol[0] != "swing" or i in drop:
            continue
        ai, ci, lo_i, hi_i = span(unique[i])
        length = hi_i - lo_i
        for j, other in enumerate(symbols):
            if other[0] != "plain" or j in drop:
                continue
            aj, cj, lo_j, hi_j = span(unique[j])
            offset = (cj - ci) * symbol[2]
            overlap = min(hi_i, hi_j) - max(lo_i, lo_j)
            if (
                aj == ai
                and t < offset <= length
                and hi_j - lo_j <= 2 * length
                and overlap >= 0.5 * length
            ):
                drop.add(j)
    unique = [g for i, g in enumerate(unique) if i not in drop]
    symbols = [s for i, s in enumerate(symbols) if i not in drop]
    rooms, room_labels = _rooms(walls, unique + breaks, t)
    sides = [_sides(room_labels, axis, a, b, t) for axis, a, b in unique]
    circulation_ports = _open_circulation_ports(rooms, unique, symbols, sides)
    # a wide plain gap between two rooms has no wall drawn across it: an open space (was: sealed, which cut
    # open-plan kitchens and halls into strips joined by 3-4 m "doors", lee plan of 2026-10-30); a narrow one stays
    # a door candidate (a doorway, or a door whose symbol was not recognised), so its width is still checked
    opened = {
        i
        for i, ((axis, a, b), symbol, side) in enumerate(zip(unique, symbols, sides))
        if symbol[0] == "plain"
        and 0 not in side
        and side[0] != side[1]
        and (
            abs(b[0] - a[0]) + abs(b[1] - a[1]) + 1 > OPEN_PLAIN_T * t
            or tuple(sorted(side)) in circulation_ports
        )
    }
    if opened:
        rooms, room_labels = _rooms(
            walls, [g for i, g in enumerate(unique) if i not in opened] + breaks, t
        )
        sides = [_sides(room_labels, axis, a, b, t) for axis, a, b in unique]
        notes.append(
            f"{len(opened)} gaps between rooms have no door or window symbol: read as open space, not doors"
        )

    doors, windows = [], []
    for i, ((axis, a, b), (symbol, hinge, leaf_sign), side) in enumerate(
        zip(unique, symbols, sides)
    ):
        if i in opened or side[0] == side[1]:
            continue  # both sides in the same space: not a door between spaces
        length = abs(b[0] - a[0]) + abs(b[1] - a[1]) + 1
        # lines along a gap to the outside: a window (kept as wall); between two rooms: a sliding door (balcony
        # doors of Korean flats are drawn like windows), kept as a door so the room behind it is not cut off
        window = symbol == "glazed" and 0 in side
        door = VisionDoor(
            start=(a[0], a[1]),
            end=(b[0], b[1]),
            width_px=float(length),
            axis=axis,
            rooms=(side[0], side[1]),
            symbol="sliding" if symbol == "glazed" else symbol,
            hinge=hinge,
            swing_room=None if leaf_sign is None else side[0 if leaf_sign < 0 else 1],
        )
        (windows if window else doors).append(door)
    if windows:
        notes.append(
            f"{len(windows)} gaps to the outside have lines drawn along them: read as windows (kept as wall)"
        )
    if not rooms:
        notes.append("no enclosed room found (walls not closed, or not a drawn plan)")
    return VisionResult(
        w,
        h,
        t,
        rooms,
        doors,
        notes,
        room_labels,
        windows,
        [g for g, s in zip(unique, symbols) if s[0] == "swing"],
    )


def _open_circulation_ports(rooms, gaps, symbols, sides):
    """One open seam for a compact pocket between two evidenced swing doors.

    Keep other region boundaries: the pocket joins its smallest larger open
    neighbor, rather than merging a hallway and living room into one region.
    """
    ports = set()
    areas = {room.label: room.area_px for room in rooms}
    for room in rooms:
        links = [
            (side, abs(b[0] - a[0]) + abs(b[1] - a[1]) + 1)
            for (_, a, b), symbol, side in zip(gaps, symbols, sides)
            if symbol[0] == "swing" and room.label in side and 0 not in side
        ]
        neighbors = {n for side, _ in links for n in side if n != room.label}
        if (
            len(neighbors) >= 2
            and room.area_px <= 4 * min(length for _, length in links) ** 2
        ):
            plain_neighbors = {
                n
                for symbol, side in zip(symbols, sides)
                if symbol[0] == "plain" and room.label in side and 0 not in side
                for n in side
                if n != room.label and areas.get(n, 0) > room.area_px
            }
            if plain_neighbors:
                neighbor = min(plain_neighbors, key=lambda n: (areas[n], n))
                ports.add(tuple(sorted((room.label, neighbor))))
    return ports


def _stroke_width(distance: np.ndarray, dark: np.ndarray, values: np.ndarray) -> float:
    """The usual wall thickness: the median width along the centre lines of strokes at least 5 px wide (text and
    thin lines are narrower). Was: twice the 97th percentile of the distance, which solid filled blocks (shafts,
    columns) pushed to twice the wall (26 px for 10-12 px walls on the park plan of 2026-10-30)."""
    ridge = (distance >= cv2.dilate(distance, np.ones((3, 3), np.uint8))) & (dark > 0)
    widths = np.round(2 * distance[ridge])
    widths = widths[widths >= 5]
    if widths.size < 50:  # no thick strokes to speak of: the old estimate
        return float(2 * np.percentile(values, 97))
    return float(np.median(widths))


def _rooms(walls: np.ndarray, gaps, t: float) -> tuple[list[VisionRoom], np.ndarray]:
    """The enclosed light regions once `gaps` are sealed, and the room label of each pixel."""
    h, w = walls.shape
    sealed = walls.copy()
    half, pad = (
        int(np.ceil(t / 2)) + 1,
        2,
    )  # padded: stroke ends differ by a pixel between the masks
    for axis, a, b in gaps:
        if axis == "h":
            cv2.rectangle(
                sealed,
                (int(a[0]) - pad, int(a[1] - half)),
                (int(b[0]) + pad, int(b[1] + half)),
                255,
                -1,
            )
        else:
            cv2.rectangle(
                sealed,
                (int(a[0] - half), int(a[1]) - pad),
                (int(b[0] + half), int(b[1]) + pad),
                255,
                -1,
            )
    free = cv2.bitwise_not(sealed)
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(
        free, connectivity=4
    )
    border = set(
        np.unique(
            np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])
        )
    )
    min_area = (3 * t) ** 2
    rooms, keep = [], np.zeros(count, dtype=int)
    for label in range(1, count):
        if label in border or stats[label, cv2.CC_STAT_AREA] < min_area:
            continue
        x, y, width, height = stats[label, :4]
        mask = (labels[y : y + height, x : x + width] == label).astype(np.uint8) * 255
        contours, _ = cv2.findContours(
            mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE, offset=(int(x), int(y))
        )
        contour = max(contours, key=cv2.contourArea)
        approx = (
            cv2.approxPolyDP(contour, max(2.0, t * 0.5), True)
            .reshape(-1, 2)
            .astype(float)
        )
        polygon = _rectilinear(approx)
        if len(polygon) < 4:
            continue
        keep[label] = len(rooms) + 1
        rooms.append(
            VisionRoom(
                len(rooms) + 1,
                polygon,
                float(stats[label, cv2.CC_STAT_AREA]),
                (float(centroids[label][0]), float(centroids[label][1])),
            )
        )
    return rooms, keep[labels]


def _sides(room_labels: np.ndarray, axis: str, a, b, t: float) -> tuple[int, int]:
    """Room labels just before and after the gap across its wall (0: outside the plan). Each side is probed from
    just past the wall face up to SIDE_PROBE_T wall thicknesses out, so a sliver too small to be a room next to the door (a
    drawing line beside it) does not make the door lead outside (was: a bathroom door "to the outside", lee plan of
    2026-10-31)."""
    h, w = room_labels.shape
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    sides = []
    for sign in (-1, 1):
        label = 0
        for offset in np.arange(t / 2 + 3, SIDE_PROBE_T * t + 3, 2.0):
            px, py = (
                (mid[0], mid[1] + sign * offset)
                if axis == "h"
                else (mid[0] + sign * offset, mid[1])
            )
            px, py = int(round(px)), int(round(py))
            if not (0 <= px < w and 0 <= py < h):
                break
            label = int(room_labels[py, px])
            if label:
                break
        sides.append(label)
    return sides[0], sides[1]


def _drawn(ink: np.ndarray, points, near_ink=None) -> float:
    """Share of the points on (or two pixels from) a drawn stroke; points outside the image count as not drawn."""
    h, w = ink.shape
    if len(points) == 0:
        return 0.0
    xy = np.rint(np.asarray(points)).astype(np.int64)
    x, y = xy[:, 0], xy[:, 1]
    valid = (x >= 2) & (x < w - 2) & (y >= 2) & (y < h - 2)
    x, y = x[valid], y[valid]
    if near_ink is not None:
        hits = np.count_nonzero(near_ink[y, x])
    else:
        offsets = np.arange(-2, 3)
        neighborhoods = ink[
            y[:, None, None] + offsets[None, :, None],
            x[:, None, None] + offsets[None, None, :],
        ]
        hits = np.count_nonzero(neighborhoods.any(axis=(1, 2)))
    return int(hits) / len(points)


def _symbol(ink: np.ndarray, axis: str, a, b, t: float, near_ink=None):
    """How the gap from a to b is drawn: ("swing", hinge, leaf side -1/+1), ("glazed", None, None) for lines along
    the gap (a window or sliding panel), or ("plain", None, None). The arc is looked for first: many plans draw
    the door frame or sill across a door opening too."""
    (ax, ay), (bx, by) = a, b
    length = abs(bx - ax) + abs(by - ay)
    if length < 2:
        return "plain", None, None
    angles = np.radians(np.linspace(15, 75, 40))
    cosines, sines = np.cos(angles), np.sin(angles)
    if near_ink is None:
        near_ink = cv2.dilate(ink, np.ones((5, 5), np.uint8))
    hypotheses, arcs = [], []
    for hinge, far in ((a, b), (b, a)):
        ux, uy = (far[0] - hinge[0]) / length, (far[1] - hinge[1]) / length
        for sign in (-1, 1):
            nx, ny = (0, sign) if axis == "h" else (sign, 0)
            for face in (
                0.0,
                t / 2,
            ):  # the arc is centred on the wall centre line or on the face it opens from
                cx, cy = hinge[0] + face * nx, hinge[1] + face * ny

                # the measured gap leaves out the jamb pixels; the leaf can be narrower than the opening (frame)
                for radius in (1.05 * length, length, 0.9 * length, 0.8 * length):
                    hypotheses.append((hinge, sign))
                    radii = np.array([radius, 0.7 * radius, 1.2 * radius])[:, None]
                    arcs.append(
                        np.stack(
                            (
                                cx + radii * (cosines * ux + sines * nx),
                                cy + radii * (cosines * uy + sines * ny),
                            ),
                            axis=-1,
                        )
                    )
    # All hypotheses and their two control arcs use the same pixel neighborhood.
    # Batch the sampling, preserving original order so tied scores keep the same hinge.
    xy = np.rint(np.asarray(arcs)).astype(np.int64)
    x, y = xy[..., 0], xy[..., 1]
    h, w = ink.shape
    valid = (x >= 2) & (x < w - 2) & (y >= 2) & (y < h - 2)
    hits = np.zeros(valid.shape, dtype=bool)
    hits[valid] = near_ink[y[valid], x[valid]] != 0
    shares = hits.mean(axis=-1)
    eligible = (shares[:, 0] >= SWING_SHARE) & (
        shares[:, 0] - shares[:, 1:].max(axis=1) >= SWING_CONTRAST
    )
    if eligible.any():
        index = int(np.argmax(np.where(eligible, shares[:, 0], -1)))
        hinge, sign = hypotheses[index]
        return "swing", (float(hinge[0]), float(hinge[1])), sign
    along = [
        (i + 0.5) / 20 for i in range(2, 18)
    ]  # 10 % .. 90 % of the gap: away from the jambs
    for offset in np.arange(-t / 2, t / 2 + 0.5, 1.0):
        if axis == "h":
            line = [(ax + f * (bx - ax), ay + offset) for f in along]
        else:
            line = [(ax + offset, ay + f * (by - ay)) for f in along]
        if _drawn(ink, line, near_ink) >= GLAZING_SHARE:
            return "glazed", None, None
    return "plain", None, None


def _rectilinear(points: np.ndarray) -> list[tuple[float, float]]:
    """Snap a simplified outline to horizontal / vertical edges (each edge to its dominant direction)."""
    n = len(points)
    if n < 4:
        return []
    out = [tuple(points[0])]
    for i in range(1, n + 1):
        x, y = points[i % n]
        px, py = out[-1]
        if abs(x - px) >= abs(y - py):
            nxt = (x, py)
        else:
            nxt = (px, y)
        if nxt != out[-1]:
            out.append(nxt)
    if out[-1] == out[0]:
        out.pop()
    # drop collinear points
    clean = []
    for i, p in enumerate(out):
        prev, nxt = out[i - 1], out[(i + 1) % len(out)]
        if (prev[0] == p[0] == nxt[0]) or (prev[1] == p[1] == nxt[1]):
            continue
        clean.append((float(p[0]), float(p[1])))
    return clean
