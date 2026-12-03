import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.canvas_renderer import Rect, TextAnnotation, compute_text_box_and_pos
from core.preferences import EDGE_HIT_TOLERANCE, HANDLE_HIT_RADIUS

CornerName = str  # "nw" | "ne" | "se" | "sw"
EdgeName = str  # "n" | "s" | "w" | "e"


def rect_corners(x1: float, y1: float, x2: float, y2: float) -> Dict[CornerName, Tuple[float, float]]:
    return {"nw": (x1, y1), "ne": (x2, y1), "se": (x2, y2), "sw": (x1, y2)}


def find_corner_at_disp(
        cx: float,
        cy: float,
        corners: Dict[CornerName, Tuple[float, float]],
        hit_radius: float = HANDLE_HIT_RADIUS,
) -> Optional[CornerName]:
    for name, (hx, hy) in corners.items():
        if abs(cx - hx) <= hit_radius and abs(cy - hy) <= hit_radius:
            return name
    return None


def find_edge_at_disp(
        cx: float,
        cy: float,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        tol: float = EDGE_HIT_TOLERANCE,
) -> Optional[EdgeName]:
    if x1 - tol <= cx <= x2 + tol:
        if abs(cy - y1) <= tol:
            return "n"
        if abs(cy - y2) <= tol:
            return "s"
    if y1 - tol <= cy <= y2 + tol:
        if abs(cx - x1) <= tol:
            return "w"
        if abs(cx - x2) <= tol:
            return "e"
    return None


def corner_cursor(corner: CornerName) -> str:
    return "size_nw_se" if corner in ("nw", "se") else "size_ne_sw"


def edge_cursor(edge: EdgeName) -> str:
    return "sb_v_double_arrow" if edge in ("n", "s") else "sb_h_double_arrow"


def compute_corner_resized_rect(
        cx_orig: int,
        cy_orig: int,
        anchor_orig: Tuple[int, int],
        corner: CornerName,
        min_w: int,
        min_h: int,
        img_w: int,
        img_h: int,
) -> Tuple[int, int, int, int]:
    ax, ay = anchor_orig
    eff_min_w = max(1, min(int(min_w), int(img_w)))
    eff_min_h = max(1, min(int(min_h), int(img_h)))

    if corner == "nw":
        nx1, ny1, nx2, ny2 = min(cx_orig, ax - eff_min_w), min(cy_orig, ay - eff_min_h), ax, ay
    elif corner == "ne":
        nx1, ny1, nx2, ny2 = ax, min(cy_orig, ay - eff_min_h), max(cx_orig, ax + eff_min_w), ay
    elif corner == "se":
        nx1, ny1, nx2, ny2 = ax, ay, max(cx_orig, ax + eff_min_w), max(cy_orig, ay + eff_min_h)
    else:
        nx1, ny1, nx2, ny2 = min(cx_orig, ax - eff_min_w), ay, ax, max(cy_orig, ay + eff_min_h)

    max_x1 = max(0, img_w - eff_min_w)
    max_y1 = max(0, img_h - eff_min_h)
    nx1 = max(0, min(max_x1, int(nx1)))
    ny1 = max(0, min(max_y1, int(ny1)))
    nx2 = max(nx1 + eff_min_w, min(img_w, int(nx2)))
    ny2 = max(ny1 + eff_min_h, min(img_h, int(ny2)))
    return nx1, ny1, nx2, ny2


def find_reverse_match(items: List[Any], predicate: Callable[[int, Any], bool]) -> int:
    for idx in range(len(items) - 1, -1, -1):
        if predicate(idx, items[idx]):
            return idx
    return -1


def point_in_shaped_rect(ox: int, oy: int, rect: Rect, mask_shape: str) -> bool:
    x1, y1, x2, y2 = rect
    left, right = sorted((x1, x2))
    top, bottom = sorted((y1, y2))
    if mask_shape in ("ellipse", "circle"):
        cx, cy = (left + right) / 2.0, (top + bottom) / 2.0
        rx, ry = max(1.0, (right - left) / 2.0), max(1.0, (bottom - top) / 2.0)
        return ((ox - cx) / rx) ** 2 + ((oy - cy) / ry) ** 2 <= 1.0
    return left <= ox <= right and top <= oy <= bottom


def get_text_bounds_orig(item: TextAnnotation) -> Tuple[int, int, int, int]:
    bx1, by1, bx2, by2, _ = compute_text_box_and_pos(
        item.x, item.y, item.text, item.font_size, custom_w=item.custom_w, custom_h=item.custom_h
    )
    return int(round(bx1)), int(round(by1)), int(round(bx2)), int(round(by2))


def point_to_segment_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    vx, vy = x2 - x1, y2 - y1
    wx, wy = px - x1, py - y1
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq <= 1e-6:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / seg_len_sq))
    return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))


def rects_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])
