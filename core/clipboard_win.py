import io
import time
from typing import Optional

import pywintypes
import win32clipboard
from PIL import Image, ImageGrab, UnidentifiedImageError


def get_image_from_clipboard() -> Optional[Image.Image]:
    """从 Windows 剪贴板读取图片 (支持截图工具、微信 / QQ 截图与图片文件路径)"""
    data = ImageGrab.grabclipboard()
    if isinstance(data, Image.Image):
        return data.convert("RGB")
    if isinstance(data, list) and len(data) > 0:
        try:
            with Image.open(str(data[0])) as img:
                return img.convert("RGB")
        except (OSError, UnidentifiedImageError, ValueError):
            return None
    return None


def set_image_to_clipboard(image: Image.Image, retries: int = 5, retry_delay: float = 0.05) -> bool:
    """将处理后的 PIL 图片写入 Windows 剪贴板 (CF_DIB 格式) 带剪贴板占用重试"""
    output = io.BytesIO()
    try:
        image.convert("RGB").save(output, format="BMP")
        raw_bmp = output.getvalue()
        if len(raw_bmp) <= 14:
            return False
        dib_data = raw_bmp[14:]
    finally:
        output.close()

    last_err: Optional[Exception] = None
    for attempt in range(max(1, retries)):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib_data)
                return True
            finally:
                win32clipboard.CloseClipboard()
        except (pywintypes.error, OSError) as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(retry_delay)

    if last_err is not None:
        raise RuntimeError(f"写入剪贴板失败：{last_err}") from last_err
    return False
