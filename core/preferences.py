import json
import os
from pathlib import Path
from typing import Any, Dict, Tuple

from PIL import Image, ImageDraw, ImageFont

DEFAULT_MASK_MODE = "solid"
DEFAULT_MASK_COLOR = "#EAB308"
DEFAULT_MASK_SHAPE = "rect"
DEFAULT_ACTIVE_TOOL = "mask"  # "mask" | "box" | "text" | "arrow"

HANDLE_HALF_SIZE = 5
HANDLE_HIT_RADIUS = 7
EDGE_HIT_TOLERANCE = 6
MIN_BOX_SIZE_ORIG = 12
MIN_TEXT_BOX_W = 24
MIN_TEXT_BOX_H = 20

MASK_MODE_LABELS: Dict[str, str] = {
    "solid": "纯色块",
    "mosaic": "马赛克",
    "blur": "高斯模糊",
}

MASK_SHAPE_LABELS: Dict[str, str] = {
    "rect": "矩形",
    "round_rect": "圆角矩形",
    "ellipse": "椭圆",
    "circle": "圆",
}

MASK_COLOR_OPTIONS: Tuple[Tuple[str, str], ...] = (
    ("灰", "#475569"),
    ("蓝", "#1D4ED8"),
    ("红", "#DC2626"),
    ("黑", "#000000"),
    ("黄", "#EAB308"),
)


def _resolve_prefs_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "PrivacyBlur" / "prefs.json"
    return Path.home() / ".privacy_masker_prefs.json"


_PREFS_PATH = _resolve_prefs_path()


def is_valid_hex_color(value: str) -> bool:
    s = value.strip()
    if len(s) != 7 or not s.startswith("#"):
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in s[1:])


def get_default_prefs() -> Dict[str, Any]:
    return {
        "auto_ocr": False,
        "auto_clipboard": False,
        "mask_mode": DEFAULT_MASK_MODE,
        "mask_color": DEFAULT_MASK_COLOR,
        "mask_shape": DEFAULT_MASK_SHAPE,
    }


def load_prefs() -> Dict[str, Any]:
    defaults = get_default_prefs()
    try:
        if not _PREFS_PATH.exists():
            return defaults
        data = json.loads(_PREFS_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return defaults
        if isinstance(data.get("auto_ocr"), bool):
            defaults["auto_ocr"] = data["auto_ocr"]
        if isinstance(data.get("auto_clipboard"), bool):
            defaults["auto_clipboard"] = data["auto_clipboard"]
        if data.get("mask_mode") in MASK_MODE_LABELS:
            defaults["mask_mode"] = data["mask_mode"]
        if isinstance(data.get("mask_color"), str) and is_valid_hex_color(data["mask_color"]):
            defaults["mask_color"] = data["mask_color"].upper()
        if data.get("mask_shape") in MASK_SHAPE_LABELS:
            defaults["mask_shape"] = data["mask_shape"]
    except (OSError, ValueError, TypeError):
        pass
    return defaults


def save_prefs(prefs: Dict[str, Any]) -> None:
    clean_payload = {
        "auto_ocr": bool(prefs.get("auto_ocr", False)),
        "auto_clipboard": bool(prefs.get("auto_clipboard", False)),
        "mask_mode": prefs.get("mask_mode", DEFAULT_MASK_MODE),
        "mask_color": prefs.get("mask_color", DEFAULT_MASK_COLOR),
        "mask_shape": prefs.get("mask_shape", DEFAULT_MASK_SHAPE),
    }
    candidates = [_PREFS_PATH, Path.home() / ".privacy_masker_prefs.json"]
    for target in candidates:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(clean_payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return
        except OSError:
            continue


def _load_sample_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or "C:/Windows"
    fonts_dir = Path(windir) / "Fonts"
    for font_name in ("msyh.ttc", "simhei.ttf", "simsun.ttc", "arial.ttf"):
        candidate = fonts_dir / font_name
        if not candidate.exists():
            continue
        try:
            return ImageFont.truetype(str(candidate), size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def create_opaque_sample_image(width: int = 960, height: int = 580) -> Image.Image:
    """生成不透明的示例样张底图，便于未载入真实图片时直接试用各项标注。"""
    w = max(480, width)
    h = max(320, height)
    img = Image.new("RGB", (w, h), "#1E293B")
    draw = ImageDraw.Draw(img)

    step = 32
    for gx in range(0, w, step):
        draw.line([(gx, 0), (gx, h)], fill="#263349", width=1)
    for gy in range(0, h, step):
        draw.line([(0, gy), (w, gy)], fill="#263349", width=1)

    pad_x = max(48, w // 10)
    pad_y = max(44, h // 10)
    card_x1, card_y1 = pad_x, pad_y
    card_x2, card_y2 = w - pad_x, h - pad_y
    draw.rounded_rectangle([card_x1, card_y1, card_x2, card_y2], radius=14, fill="#F8FAFC", outline="#CBD5E1", width=2)

    bar_h = 42
    draw.rounded_rectangle(
        [card_x1, card_y1, card_x2, card_y1 + bar_h],
        radius=14,
        fill="#E2E8F0",
        outline="#CBD5E1",
        width=2,
    )
    draw.rectangle([card_x1, card_y1 + bar_h - 14, card_x2, card_y1 + bar_h], fill="#E2E8F0")

    for idx, dot_color in enumerate(("#EF4444", "#F59E0B", "#10B981")):
        dx = card_x1 + 18 + idx * 20
        dy = card_y1 + bar_h // 2
        draw.ellipse([dx - 5, dy - 5, dx + 5, dy + 5], fill=dot_color)

    body_x1 = card_x1 + 28
    body_y1 = card_y1 + bar_h + 24
    title_font = _load_sample_font(20)
    body_font = _load_sample_font(14)

    draw.text((body_x1, body_y1), "示例样张（未载入真实图片）", fill="#0F172A", font=title_font)
    draw.text(
        (body_x1, body_y1 + 32),
        "可直接试用打码、选框、文本、箭头；点击上方「截图」或「选择」替换真实图片",
        fill="#475569",
        font=body_font,
    )

    sample_blocks = [
        (body_x1, body_y1 + 78, body_x1 + 240, body_y1 + 114, "#DBEAFE", "#3B82F6", "示例字段 A：138-0000-0000"),
        (body_x1 + 268, body_y1 + 78, body_x1 + 520, body_y1 + 114, "#FEF3C7", "#D97706",
         "示例字段 B：demo@example.com"),
        (body_x1, body_y1 + 134, body_x1 + 520, body_y1 + 236, "#F1F5F9", "#94A3B8",
         "示例内容区域（可拖拽框选测试马赛克 / 模糊 / 纯色块）"),
    ]
    for bx1, by1, bx2, by2, fill_hex, border_hex, label in sample_blocks:
        if bx2 > card_x2 - 24:
            bx2 = card_x2 - 24
        if bx2 - bx1 > 60 and by2 - by1 > 20:
            draw.rounded_rectangle([bx1, by1, bx2, by2], radius=8, fill=fill_hex, outline=border_hex, width=2)
            draw.text((bx1 + 12, by1 + 9), label, fill="#1E293B", font=body_font)

    return img
