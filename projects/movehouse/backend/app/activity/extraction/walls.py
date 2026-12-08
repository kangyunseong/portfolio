import cv2
import numpy as np
from shapely import Polygon, affinity, unary_union


def wall_obstacles(
    image, floor_px, cm_per_px, *, kernel_px=7, min_span_px=70, min_area_px=400
):
    """Retain connected, thick dark wall strokes; exclude thin text/symbol ink."""
    dark = (image.max(axis=2) < 65).astype(np.uint8) * 255
    dark = cv2.morphologyEx(
        dark, cv2.MORPH_OPEN, np.ones((kernel_px, kernel_px), np.uint8)
    )
    count, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    mask = np.zeros_like(dark)
    for n in range(1, count):
        _, _, w, h, area = stats[n]
        if max(w, h) >= min_span_px and area >= min_area_px:
            mask[labels == n] = 255
    contours, hierarchy = cv2.findContours(
        mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    polygons = []
    if hierarchy is not None:
        for n, c in enumerate(contours):
            if hierarchy[0, n, 3] != -1 or len(c) < 3:
                continue
            holes = []
            child = hierarchy[0, n, 2]
            while child != -1:
                if len(contours[child]) >= 3:
                    holes.append(contours[child].reshape(-1, 2))
                child = hierarchy[0, child, 0]
            poly = Polygon(c.reshape(-1, 2), holes).buffer(0).intersection(floor_px)
            if not poly.is_empty:
                polygons.append(poly)
    walls = unary_union(polygons)
    return affinity.scale(walls, xfact=cm_per_px, yfact=cm_per_px, origin=(0, 0)), mask
