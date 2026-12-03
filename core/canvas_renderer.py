import math
from dataclasses import dataclass
from typing import List, Optional, Tuple, Union

from PIL import Image, ImageDraw, ImageFilter

from core.image_processor import apply_privacy_masks
from ui.widgets import FontType, load_font_cached

Rect = Tuple[int, int, int, int]
FillColor = Optional[Union[int, str, Tuple[int, ...]]]


@dataclass
class BoxAnnotation:
    x1: int
    y1: int
    x2: int
    y2: int
    color: str = "#EF4444"
    width: int = 3

    def as_key(self) -> Tuple[int, int, int, int, str, int]:
        return self.x1, self.y1, self.x2, self.y2, self.color, self.width


@dataclass
class TextAnnotation:
    x: int
    y: int
    text: str
    color: str = "#EF4444"
    font_size: int = 20
    custom_w: Optional[int] = None
    custom_h: Optional[int] = None

    def as_key(self) -> Tuple[int, int, str, str, int, Optional[int], Optional[int]]:
        return self.x, self.y, self.text, self.color, self.font_size, self.custom_w, self.custom_h


@dataclass
class ArrowAnnotation:
    x1: int
    y1: int
    x2: int
    y2: int
    color: str = "#EF4444"
    width: int = 4

    def as_key(self) -> Tuple[int, int, int, int, str, int]:
        return self.x1, self.y1, self.x2, self.y2, self.color, self.width


def normalize_shape_rect(x1: int, y1: int, x2: int, y2: int, shape: str) -> Rect:
    left, right = sorted((x1, x2))
    top, bottom = sorted((y1, y2))
    if shape != "circle":
        return left, top, right, bottom
    w = right - left
    h = bottom - top
    side = min(w, h)
    cx = (left + right) // 2
    cy = (top + bottom) // 2
    half = side // 2
    return cx - half, cy - half, cx - half + side, cy - half + side


def _draw_normalized_shapes(
        draw: ImageDraw.ImageDraw,
        rects: List[Rect],
        shape: str,
        fill: FillColor,
) -> None:
    for rect in rects:
        x1, y1, x2, y2 = normalize_shape_rect(*rect, shape=shape)
        if x2 <= x1 or y2 <= y1:
            continue
        if shape in ("ellipse", "circle"):
            draw.ellipse([x1, y1, x2, y2], fill=fill)
        elif shape == "round_rect":
            radius = max(4, min(28, min(x2 - x1, y2 - y1) // 4))
            draw.rounded_rectangle([x1, y1, x2, y2], radius=radius, fill=fill)
        else:
            draw.rectangle([x1, y1, x2, y2], fill=fill)


def apply_shaped_masks(
        image: Image.Image,
        rects: List[Rect],
        mode: str,
        color_hex: str,
        shape: str,
) -> Image.Image:
    if not rects:
        return image.copy()

    if mode == "solid":
        out = image.copy()
        draw = ImageDraw.Draw(out)
        _draw_normalized_shapes(draw, rects, shape=shape, fill=color_hex)
        return out

    try:
        full_masked = apply_privacy_masks(image, rects, mode=mode, color=color_hex)  # type: ignore[call-arg]
    except TypeError:
        full_masked = apply_privacy_masks(image, rects, mode=mode)

    if mode == "blur":
        full_masked = full_masked.filter(ImageFilter.GaussianBlur(radius=8))

    if shape == "rect":
        return full_masked

    mask = Image.new("L", image.size, 0)
    mdraw = ImageDraw.Draw(mask)
    _draw_normalized_shapes(mdraw, rects, shape=shape, fill=255)

    return Image.composite(full_masked, image, mask)


def draw_translucent_rects_on_image(
        image: Image.Image,
        rects: List[Rect],
        shape: str = "rect",
        fill_rgba: Tuple[int, int, int, int] = (249, 115, 22, 76),
        outline_hex: str = "#F97316",
        coord_scale: float = 1.0,
) -> Image.Image:
    """在底图上绘制半透明待确认区域，透视背后内容以便剔除误框后再确认覆盖"""
    if not rects:
        return image
    base_rgba = image.convert("RGBA")
    overlay = Image.new("RGBA", base_rgba.size, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    scaled_rects: List[Rect] = []
    for x1, y1, x2, y2 in rects:
        sx1 = int(round(min(x1, x2) * coord_scale))
        sy1 = int(round(min(y1, y2) * coord_scale))
        sx2 = int(round(max(x1, x2) * coord_scale))
        sy2 = int(round(max(y1, y2) * coord_scale))
        if sx2 > sx1 and sy2 > sy1:
            scaled_rects.append((sx1, sy1, sx2, sy2))

    if not scaled_rects:
        return image

    _draw_normalized_shapes(odraw, scaled_rects, shape=shape, fill=fill_rgba)
    combined = Image.alpha_composite(base_rgba, overlay).convert("RGB")
    cdraw = ImageDraw.Draw(combined)
    for rect in scaled_rects:
        nx1, ny1, nx2, ny2 = normalize_shape_rect(*rect, shape=shape)
        if shape in ("ellipse", "circle"):
            cdraw.ellipse([nx1, ny1, nx2, ny2], outline=outline_hex, width=2)
        elif shape == "round_rect":
            radius = max(4, min(28, min(nx2 - nx1, ny2 - ny1) // 4))
            cdraw.rounded_rectangle([nx1, ny1, nx2, ny2], radius=radius, outline=outline_hex, width=2)
        else:
            cdraw.rectangle([nx1, ny1, nx2, ny2], outline=outline_hex, width=2)
    return combined


def draw_boxes_on_image(
        image: Image.Image,
        boxes: List[BoxAnnotation],
        coord_scale: float = 1.0,
) -> Image.Image:
    if not boxes:
        return image
    out = image.copy()
    draw = ImageDraw.Draw(out)
    for b in boxes:
        sx1 = int(round(min(b.x1, b.x2) * coord_scale))
        sy1 = int(round(min(b.y1, b.y2) * coord_scale))
        sx2 = int(round(max(b.x1, b.x2) * coord_scale))
        sy2 = int(round(max(b.y1, b.y2) * coord_scale))
        line_w = max(2, int(round(b.width * coord_scale)))
        if sx2 - sx1 > 1 and sy2 - sy1 > 1:
            draw.rectangle([sx1, sy1, sx2, sy2], outline=b.color, width=line_w)
    return out


def draw_arrows_on_image(
        image: Image.Image,
        arrows: List[ArrowAnnotation],
        coord_scale: float = 1.0,
) -> Image.Image:
    if not arrows:
        return image
    out = image.copy()
    draw = ImageDraw.Draw(out)
    for arr in arrows:
        sx1 = arr.x1 * coord_scale
        sy1 = arr.y1 * coord_scale
        sx2 = arr.x2 * coord_scale
        sy2 = arr.y2 * coord_scale
        line_w = max(2, int(round(arr.width * coord_scale)))

        angle = math.atan2(sy2 - sy1, sx2 - sx1)
        head_len = max(10.0, line_w * 3.6)
        head_angle = math.radians(28)

        hx1 = sx2 - head_len * math.cos(angle - head_angle)
        hy1 = sy2 - head_len * math.sin(angle - head_angle)
        hx2 = sx2 - head_len * math.cos(angle + head_angle)
        hy2 = sy2 - head_len * math.sin(angle + head_angle)

        shaft_end_x = sx2 - (head_len * 0.65) * math.cos(angle)
        shaft_end_y = sy2 - (head_len * 0.65) * math.sin(angle)

        draw.line([(sx1, sy1), (shaft_end_x, shaft_end_y)], fill=arr.color, width=line_w)
        draw.polygon([(sx2, sy2), (hx1, hy1), (hx2, hy2)], fill=arr.color)
    return out


def text_padding(font_size: int) -> int:
    return max(8, int(round(font_size * 0.45)))


def _wrap_text_lines_with_probe(
        text: str,
        font: FontType,
        max_inner_w: float,
        probe: ImageDraw.ImageDraw,
) -> List[str]:
    if max_inner_w <= 8 or not text:
        return [text]
    lines: List[str] = []
    for para in text.split("\n"):
        if not para:
            lines.append("")
            continue
        cur = ""
        for ch in para:
            trial = cur + ch
            b = probe.textbbox((0, 0), trial, font=font)
            w = float(b[2] - b[0])
            if cur and w > max_inner_w:
                lines.append(cur)
                cur = ch
            else:
                cur = trial
        lines.append(cur)
    return lines if lines else [text]


def wrap_text_lines(text: str, font: FontType, max_inner_w: float) -> List[str]:
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    return _wrap_text_lines_with_probe(text, font=font, max_inner_w=max_inner_w, probe=probe)


def compute_text_box_and_pos(
        x: float,
        y: float,
        text: str,
        font_size: int,
        custom_w: Optional[float] = None,
        custom_h: Optional[float] = None,
) -> Tuple[float, float, float, float, List[Tuple[str, float, float, float]]]:
    fsize = max(10, int(round(font_size)))
    font = load_font_cached(fsize, bold=True)
    pad = text_padding(fsize)
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))

    if custom_w is not None and float(custom_w) > pad * 2 + 8:
        lines = _wrap_text_lines_with_probe(text, font=font, max_inner_w=float(custom_w) - pad * 2, probe=probe)
    else:
        lines = text.split("\n") if "\n" in text else [text]

    line_boxes = [probe.textbbox((0, 0), ln if ln else " ", font=font) for ln in lines]
    max_line_w = max((float(b[2] - b[0]) for b in line_boxes), default=1.0)
    single_h = max((float(b[3] - b[1]) for b in line_boxes), default=float(fsize))
    line_gap = max(2.0, float(fsize) * 0.2)
    total_text_h = len(lines) * single_h + max(0, len(lines) - 1) * line_gap

    auto_w = max_line_w + pad * 2
    auto_h = total_text_h + pad * 2

    box_w = max(auto_w, float(custom_w)) if custom_w is not None else auto_w
    box_h = max(auto_h, float(custom_h)) if custom_h is not None else auto_h

    bx1 = float(x)
    by1 = float(y)
    bx2 = bx1 + box_w
    by2 = by1 + box_h

    center_x = (bx1 + bx2) / 2.0
    center_y = (by1 + by2) / 2.0
    first_line_top = center_y - total_text_h / 2.0
    line_step_y = single_h + line_gap

    line_items: List[Tuple[str, float, float, float]] = []
    for idx_line, (ln, lbox) in enumerate(zip(lines, line_boxes)):
        lw = float(lbox[2] - lbox[0])
        lx = center_x - lw / 2.0 - float(lbox[0])
        ly = first_line_top + idx_line * line_step_y - float(lbox[1])
        line_items.append((ln, lx, ly, line_step_y))

    return bx1, by1, bx2, by2, line_items


def draw_text_annotations_on_image(
        image: Image.Image,
        annotations: List[TextAnnotation],
        coord_scale: float = 1.0,
) -> Image.Image:
    if not annotations:
        return image
    safe_scale = max(0.0, float(coord_scale))
    out = image.copy()
    draw = ImageDraw.Draw(out)
    for item in annotations:
        fsize = max(10, int(round(item.font_size * safe_scale)))
        font = load_font_cached(fsize, bold=True)
        cw = item.custom_w * safe_scale if item.custom_w is not None else None
        ch = item.custom_h * safe_scale if item.custom_h is not None else None
        bx1, by1, bx2, by2, line_items = compute_text_box_and_pos(
            item.x * safe_scale,
            item.y * safe_scale,
            item.text,
            fsize,
            custom_w=cw,
            custom_h=ch,
        )
        pad = text_padding(fsize)
        draw.rounded_rectangle(
            [bx1, by1, bx2, by2],
            radius=max(6, int(round(pad * 0.75))),
            fill="#FFFFFF",
            outline=item.color,
            width=max(1, int(round(1.5 * safe_scale))),
        )
        for ln, lx, ly, _ in line_items:
            if ln:
                draw.text((lx, ly), ln, fill=item.color, font=font)
    return out


def render_composite_image(
        base_image: Image.Image,
        rects: List[Rect],
        boxes: List[BoxAnnotation],
        arrows: List[ArrowAnnotation],
        texts: List[TextAnnotation],
        mode: str,
        color_hex: str,
        shape: str,
        coord_scale: float = 1.0,
) -> Image.Image:
    masked = apply_shaped_masks(base_image, rects, mode=mode, color_hex=color_hex, shape=shape)
    with_boxes = draw_boxes_on_image(masked, boxes, coord_scale=coord_scale)
    with_arrows = draw_arrows_on_image(with_boxes, arrows, coord_scale=coord_scale)
    return draw_text_annotations_on_image(with_arrows, texts, coord_scale=coord_scale)
