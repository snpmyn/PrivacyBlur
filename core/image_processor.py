from typing import List, Tuple

from PIL import Image, ImageDraw, ImageFilter

Rect = Tuple[int, int, int, int]


def apply_privacy_masks(
        image: Image.Image,
        rects: List[Rect],
        mode: str = "mosaic",
        mosaic_size: int = 12,
        block_color: Tuple[int, int, int] = (30, 30, 30),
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
    img_w, img_h = result.size

    for x1, y1, x2, y2 in rects:
        left, right = sorted((max(0, x1), min(img_w, x2)))
        top, bottom = sorted((max(0, y1), min(img_h, y2)))
        w, h = right - left, bottom - top
        if w <= 2 or h <= 2:
            continue

        if mode == "solid":
            draw.rectangle([left, top, right, bottom], fill=block_color)
        elif mode == "blur":
            region = result.crop((left, top, right, bottom))
            blurred = region.filter(ImageFilter.GaussianBlur(radius=12))
            result.paste(blurred, (left, top))
        else:
            region = result.crop((left, top, right, bottom))
            small_w = max(2, w // safe_mosaic) if w >= safe_mosaic * 2 else max(1, w // 2)
            small_h = max(2, h // safe_mosaic) if h >= safe_mosaic * 2 else max(1, h // 2)
            pixelated = region.resize((small_w, small_h), Image.Resampling.BILINEAR)
            pixelated = pixelated.resize((w, h), Image.Resampling.NEAREST)
            result.paste(pixelated, (left, top))

    return result
