from typing import Optional, Sequence, Tuple, Union

from PIL import Image, ImageDraw, ImageFilter

Rect = Tuple[int, int, int, int]
RgbColor = Tuple[int, int, int]
ColorInput = Union[str, RgbColor, Sequence[int]]


def _parse_rgb_color(color: Optional[ColorInput], fallback: RgbColor) -> RgbColor:
    if color is None:
        return fallback
    if isinstance(color, str):
        s = color.strip().lstrip("#")
        if len(s) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in s):
            return int(s[:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        return fallback
    if len(color) >= 3:
        r = max(0, min(255, int(color[0])))
        g = max(0, min(255, int(color[1])))
        b = max(0, min(255, int(color[2])))
        return r, g, b
    return fallback


def apply_privacy_masks(
        image: Image.Image,
        rects: Sequence[Rect],
        mode: str = "mosaic",
        mosaic_size: int = 12,
        block_color: RgbColor = (30, 30, 30),
        color: Optional[ColorInput] = None,
        blur_radius: float = 8.0,
) -> Image.Image:
    """
    对指定矩形区域列表进行局部打码
    mode: "mosaic" (马赛克) | "blur" (高斯模糊) | "solid" (纯色块)
    """
    result = image.copy() if image.mode == "RGB" else image.convert("RGB")
    if not rects:
        return result

    draw = ImageDraw.Draw(result)
    safe_mosaic = max(4, mosaic_size)
    safe_blur_radius = max(0.5, float(blur_radius))
    fill_rgb = _parse_rgb_color(color, block_color)
    img_w, img_h = result.size

    for x1, y1, x2, y2 in rects:
        left, right = sorted((max(0, x1), min(img_w, x2)))
        top, bottom = sorted((max(0, y1), min(img_h, y2)))
        w, h = right - left, bottom - top
        if w <= 2 or h <= 2:
            continue

        if mode == "solid":
            draw.rectangle([left, top, right, bottom], fill=fill_rgb)
        elif mode == "blur":
            region = result.crop((left, top, right, bottom))
            blurred = region.filter(ImageFilter.GaussianBlur(radius=safe_blur_radius))
            result.paste(blurred, (left, top))
        else:
            region = result.crop((left, top, right, bottom))
            small_w = max(2, w // safe_mosaic) if w >= safe_mosaic * 2 else max(1, w // 2)
            small_h = max(2, h // safe_mosaic) if h >= safe_mosaic * 2 else max(1, h // 2)
            pixelated = region.resize((small_w, small_h), Image.Resampling.BILINEAR)
            pixelated = pixelated.resize((w, h), Image.Resampling.NEAREST)
            result.paste(pixelated, (left, top))

    return result
