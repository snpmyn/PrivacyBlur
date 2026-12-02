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
    mode: "mosaic" (马赛克) | "blur" (高斯模糊) | "solid" (纯色块，防还原最安全)
    """
    result = image.copy().convert("RGB")
    draw = ImageDraw.Draw(result)

    for (x1, y1, x2, y2) in rects:
        # 规范化坐标，兼容用户从右下往左上拖框的情况
        left, right = sorted((max(0, x1), min(result.width, x2)))
        top, bottom = sorted((max(0, y1), min(result.height, y2)))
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
            # 像素化马赛克：先缩小再邻近插值放大
            region = result.crop((left, top, right, bottom))
            small_w = max(1, w // mosaic_size)
            small_h = max(1, h // mosaic_size)
            pixelated = region.resize((small_w, small_h), Image.Resampling.BILINEAR)
            pixelated = pixelated.resize((w, h), Image.Resampling.NEAREST)
            result.paste(pixelated, (left, top))

    return result
