import io
from typing import Optional

import win32clipboard
from PIL import Image, ImageGrab, UnidentifiedImageError


def get_image_from_clipboard() -> Optional[Image.Image]:
    """从 Windows 剪贴板读取图片 (支持截图工具、微信 / QQ截图等)"""
    data = ImageGrab.grabclipboard()
    if isinstance(data, Image.Image):
        return data.convert("RGB")
    # 兼容直接复制图片文件的情况
    if isinstance(data, list) and len(data) > 0:
        try:
            with Image.open(data[0]) as img:
                return img.convert("RGB")
        except (OSError, UnidentifiedImageError):
            return None
    return None


def set_image_to_clipboard(image: Image.Image) -> None:
    """将处理后的 PIL 图片写入 Windows 剪贴板 (DIB 格式，可直接 Ctrl+V 粘贴)"""
    output = io.BytesIO()
    try:
        image.convert("RGB").save(output, format="BMP")
        # BMP 文件头占前 14 字节，Windows 剪贴板 CF_DIB 需要去掉这 14 字节
        dib_data = output.getvalue()[14:]
    finally:
        output.close()

    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib_data)
    finally:
        win32clipboard.CloseClipboard()
