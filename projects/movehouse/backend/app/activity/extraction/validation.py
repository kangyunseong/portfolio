import math
from shapely import Point, box, unary_union
from shapely.geometry import shape


def validate_spatial_case(case):
    """Shared final gate for legacy AI polygons and pixel-evidence extraction.

    Checks geometry consistency only, never declares image-reading accuracy.
    Unknown scale must be rejected before movement evaluation.
    """
    scale = case.get("cm_per_px")
    if (
        not isinstance(scale, (int, float))
        or isinstance(scale, bool)
        or not math.isfinite(scale)
        or scale <= 0
    ):
        raise ValueError("축척이 확인되지 않았습니다.")
    floor, walls, free = [shape(case[k]) for k in ("floor", "walls", "free")]
    if (
        any(not g.is_valid for g in (floor, walls, free))
        or floor.area < 1
        or free.area < 1
    ):
        raise ValueError("바닥·벽·이동 영역의 경계가 유효하지 않습니다.")
    if walls.area / floor.area > 0.55:
        raise ValueError("벽 후보가 바닥 대부분을 덮습니다.")
    if walls.difference(floor).area > 1:
        raise ValueError("벽이 바닥 외곽을 벗어납니다.")
    if max(case["width_cm"], case["height_cm"]) > 5000:
        raise ValueError("축척 또는 cm 크기를 확인해주세요.")
    entry = case["entry"]
    point = Point(entry[:2])
    if (
        len(entry) != 3
        or not all(math.isfinite(v) for v in entry)
        or not 0 <= entry[2] < 360
    ):
        raise ValueError("현관 좌표·방향이 올바르지 않습니다.")
    entrances = [
        shape(o["polygon"]) for o in case["opening_regions"] if o["kind"] == "entrance"
    ]
    if (
        len(entrances) != 1
        or not entrances[0].buffer(5).covers(point)
        or not floor.buffer(5).covers(point)
    ):
        raise ValueError("현관 위치와 현관 개구부가 연결되지 않습니다.")
    occupied = []
    ids = set()
    for f in case["fixtures"]:
        if f["id"] in ids or f["side"] not in ("left", "right", "top", "bottom"):
            raise ValueError("시설 ID·접근 면이 올바르지 않습니다.")
        x1, y1, x2, y2 = f["bounds"]
        if not all(math.isfinite(v) for v in f["bounds"]) or x1 >= x2 or y1 >= y2:
            raise ValueError("시설 좌표가 올바르지 않습니다.")
        p = box(*f["bounds"])
        if not floor.buffer(1).covers(p) or any(
            p.intersection(q).area > 1 for q in occupied
        ):
            raise ValueError("시설이 외곽을 벗어나거나 다른 시설과 겹칩니다.")
        occupied.append(p)
        ids.add(f["id"])
    for obstacle in case.get("obstacles", []):
        bounds = obstacle["bounds"]
        if (
            len(bounds) != 4
            or not all(math.isfinite(v) for v in bounds)
            or bounds[0] >= bounds[2]
            or bounds[1] >= bounds[3]
        ):
            raise ValueError("장애물 좌표가 올바르지 않습니다.")
        p = box(*bounds)
        if (
            obstacle["id"] in ids
            or not floor.buffer(1).covers(p)
            or any(p.intersection(q).area > 1 for q in occupied)
        ):
            raise ValueError("장애물 ID·외곽·겹침을 확인해주세요.")
        occupied.append(p)
        ids.add(obstacle["id"])
    expected = floor.difference(unary_union([walls, *occupied]))
    if expected.symmetric_difference(free).area > 1:
        raise ValueError("이동 영역과 벽·시설 좌표가 일치하지 않습니다.")
    for index, room in enumerate(case.get("rooms", [])):
        p = shape(room["polygon"])
        if not p.is_valid or p.difference(floor.buffer(1)).area > 1:
            raise ValueError("방 경계가 세대 밖이거나 잘못됐습니다.")
        if any(
            p.intersection(shape(other["polygon"])).area > 1
            for other in case["rooms"][:index]
        ):
            raise ValueError("방 후보끼리 겹칩니다.")
    return case
