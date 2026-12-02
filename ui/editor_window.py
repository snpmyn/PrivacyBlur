import json
import logging
import math
import threading
import tkinter as tk
from dataclasses import dataclass
from functools import lru_cache, partial
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk, UnidentifiedImageError

from core.clipboard_win import set_image_to_clipboard
from core.image_processor import apply_privacy_masks
from core.ocr_detector import PrivacyDetector
from core.screen_capture import capture_screen_region

Rect = Tuple[int, int, int, int]
BoxWithLabel = Tuple[int, int, int, int, str]
FontType = Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
RgbaColor = Tuple[int, int, int, int]
CornerName = str  # "nw" | "ne" | "se" | "sw"
EdgeName = str  # "n" | "s" | "w" | "e"

logger = logging.getLogger(__name__)

_PREFS_PATH = Path.home() / ".privacy_masker_prefs.json"

DEFAULT_MASK_MODE = "solid"
DEFAULT_MASK_COLOR = "#000000"
DEFAULT_MASK_SHAPE = "rect"
DEFAULT_ACTIVE_TOOL = "mask"  # "mask" | "box" | "text" | "arrow"

HANDLE_HALF_SIZE = 5
HANDLE_HIT_RADIUS = 7
EDGE_HIT_TOLERANCE = 6
MIN_BOX_SIZE_ORIG = 12
MIN_TEXT_FONT_SIZE = 10
MAX_TEXT_FONT_SIZE = 120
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
    ("黑", "#000000"),
    ("白", "#FFFFFF"),
    ("灰", "#475569"),
    ("蓝", "#1D4ED8"),
)


def _is_valid_hex_color(value: str) -> bool:
    s = value.strip()
    if len(s) != 7 or not s.startswith("#"):
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in s[1:])


def _pick_contrasting_fg_hex(bg_hex: str) -> str:
    h = bg_hex.strip().lstrip("#")
    if len(h) != 6:
        return "#FFFFFF"
    r, g, b = int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return "#0F172A" if luminance > 160 else "#FFFFFF"


def _load_prefs() -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
        "auto_ocr": False,
        "mask_mode": DEFAULT_MASK_MODE,
        "mask_color": DEFAULT_MASK_COLOR,
        "mask_shape": DEFAULT_MASK_SHAPE,
    }
    try:
        if not _PREFS_PATH.exists():
            return defaults
        data = json.loads(_PREFS_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return defaults
        if isinstance(data.get("auto_ocr"), bool):
            defaults["auto_ocr"] = data["auto_ocr"]
        if data.get("mask_mode") in MASK_MODE_LABELS:
            defaults["mask_mode"] = data["mask_mode"]
        if isinstance(data.get("mask_color"), str) and _is_valid_hex_color(data["mask_color"]):
            defaults["mask_color"] = data["mask_color"].upper()
        if data.get("mask_shape") in MASK_SHAPE_LABELS:
            defaults["mask_shape"] = data["mask_shape"]
    except (OSError, ValueError, TypeError):
        pass
    return defaults


def _save_prefs(prefs: Dict[str, Any]) -> None:
    try:
        clean_payload = {
            "auto_ocr": bool(prefs.get("auto_ocr", False)),
            "mask_mode": prefs.get("mask_mode", DEFAULT_MASK_MODE),
            "mask_color": prefs.get("mask_color", DEFAULT_MASK_COLOR),
            "mask_shape": prefs.get("mask_shape", DEFAULT_MASK_SHAPE),
        }
        _PREFS_PATH.write_text(json.dumps(clean_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _hex_to_rgba(hex_str: str, alpha: int = 255) -> RgbaColor:
    h = hex_str.lstrip("#")
    return int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha


@lru_cache(maxsize=16)
def _render_toolbar_divider_cached(
        height: int = 32,
        stroke_w: int = 2,
        color: RgbaColor = (148, 163, 184, 255),
        scale: int = 4,
) -> ImageTk.PhotoImage:
    """超采样绘制两端圆角的竖向分隔线（高度与常规按钮一致）"""
    width = max(8, stroke_w + 4)
    w_hi, h_hi = width * scale, height * scale
    img = Image.new("RGBA", (w_hi, h_hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    sw_hi = max(2, stroke_w * scale)
    r_hi = sw_hi / 2.0
    x1 = (w_hi - sw_hi) / 2.0
    x2 = x1 + sw_hi
    y1 = r_hi
    y2 = h_hi - r_hi

    draw.rectangle([x1, y1, x2, y2], fill=color)
    draw.ellipse([x1, 0, x2, sw_hi], fill=color)
    draw.ellipse([x1, h_hi - sw_hi, x2, h_hi], fill=color)

    resized = img.resize((width, height), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(resized)


class _ToolbarDivider(tk.Label):
    """与工具栏按钮等高的圆角竖向分隔线"""

    def __init__(self, parent: tk.Misc, bg_color: str, height: int = 32) -> None:
        super().__init__(parent, bg=bg_color, bd=0, highlightthickness=0)
        self._photo = _render_toolbar_divider_cached(height=height)
        self.configure(image=self._photo)


@dataclass
class BoxAnnotation:
    """原图坐标系下的高亮/标记选框"""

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
    """原图坐标系下的文本标注"""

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
    """原图坐标系下的箭头标注"""

    x1: int
    y1: int
    x2: int
    y2: int
    color: str = "#EF4444"
    width: int = 4

    def as_key(self) -> Tuple[int, int, int, int, str, int]:
        return self.x1, self.y1, self.x2, self.y2, self.color, self.width


UndoSnapshot = Tuple[List[Rect], List[BoxAnnotation], List[TextAnnotation], List[ArrowAnnotation]]


@lru_cache(maxsize=32)
def _load_font_cached(size: int, bold: bool = False) -> FontType:
    safe_size = max(8, int(size))
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=safe_size)
        except OSError:
            continue
    return ImageFont.load_default()


def _draw_round_caps_line(
        draw: ImageDraw.ImageDraw,
        p1: Tuple[float, float],
        p2: Tuple[float, float],
        fill: RgbaColor,
        width: float,
) -> None:
    """绘制带平滑圆角端点的线段"""
    x1, y1 = p1
    x2, y2 = p2
    draw.line([(x1, y1), (x2, y2)], fill=fill, width=max(1, int(round(width))))
    r = width / 2.0
    for px, py in ((x1, y1), (x2, y2)):
        draw.ellipse([px - r, py - r, px + r, py + r], fill=fill)


@lru_cache(maxsize=64)
def _render_tool_glyph_cached(
        glyph: str,
        size: int,
        fg_color: RgbaColor,
        scale: int = 4,
) -> Image.Image:
    """超采样绘制精致的选框 / 文本 / 箭头矢量风格图标"""
    s = max(12, int(size))
    w_hi = s * scale
    img = Image.new("RGBA", (w_hi, w_hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    if glyph == "box":
        outer_pad = 3.2 * scale
        left, top, right, bottom = outer_pad, outer_pad, w_hi - outer_pad, w_hi - outer_pad
        frame_stroke = max(1.6, 1.55 * scale)
        corner_stroke = max(2.2, 2.25 * scale)
        rad = 2.2 * scale
        arm = 3.5 * scale

        soft_fg = (fg_color[0], fg_color[1], fg_color[2], max(95, int(fg_color[3] * 0.48)))
        draw.rounded_rectangle(
            [left, top, right, bottom],
            radius=rad,
            outline=soft_fg,
            width=max(1, int(round(frame_stroke))),
        )

        _draw_round_caps_line(draw, (left, top + arm), (left, top + rad), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (left + rad, top), (left + arm, top), fg_color, corner_stroke)
        draw.arc(
            [left, top, left + rad * 2, top + rad * 2],
            start=180,
            end=270,
            fill=fg_color,
            width=max(1, int(round(corner_stroke))),
        )

        _draw_round_caps_line(draw, (right - arm, top), (right - rad, top), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (right, top + rad), (right, top + arm), fg_color, corner_stroke)
        draw.arc(
            [right - rad * 2, top, right, top + rad * 2],
            start=270,
            end=360,
            fill=fg_color,
            width=max(1, int(round(corner_stroke))),
        )

        _draw_round_caps_line(
            draw, (right, bottom - arm), (right, bottom - rad), fg_color, corner_stroke
        )
        _draw_round_caps_line(
            draw, (right - rad, bottom), (right - arm, bottom), fg_color, corner_stroke
        )
        draw.arc(
            [right - rad * 2, bottom - rad * 2, right, bottom],
            start=0,
            end=90,
            fill=fg_color,
            width=max(1, int(round(corner_stroke))),
        )

        _draw_round_caps_line(
            draw, (left + arm, bottom), (left + rad, bottom), fg_color, corner_stroke
        )
        _draw_round_caps_line(
            draw, (left, bottom - rad), (left, bottom - arm), fg_color, corner_stroke
        )
        draw.arc(
            [left, bottom - rad * 2, left + rad * 2, bottom],
            start=90,
            end=180,
            fill=fg_color,
            width=max(1, int(round(corner_stroke))),
        )

    elif glyph == "text":
        stroke_main = max(2.2, 2.2 * scale)
        stroke_sub = max(1.4, 1.35 * scale)
        top_y = 3.2 * scale
        bot_y = w_hi - 3.4 * scale
        left_x = 3.2 * scale
        right_x = w_hi - 3.2 * scale
        mid_x = w_hi / 2.0

        _draw_round_caps_line(draw, (left_x, top_y), (right_x, top_y), fg_color, stroke_main)
        _draw_round_caps_line(
            draw, (left_x, top_y), (left_x, top_y + 1.5 * scale), fg_color, stroke_sub
        )
        _draw_round_caps_line(
            draw, (right_x, top_y), (right_x, top_y + 1.5 * scale), fg_color, stroke_sub
        )

        _draw_round_caps_line(draw, (mid_x, top_y), (mid_x, bot_y), fg_color, stroke_main)
        _draw_round_caps_line(
            draw,
            (mid_x - 2.2 * scale, bot_y),
            (mid_x + 2.2 * scale, bot_y),
            fg_color,
            stroke_sub,
        )

    elif glyph == "arrow":
        start_x = 3.4 * scale
        start_y = w_hi - 3.6 * scale
        end_x = w_hi - 3.3 * scale
        end_y = 3.5 * scale

        shaft_w = max(2.2, 2.15 * scale)
        angle = math.atan2(end_y - start_y, end_x - start_x)
        head_len = 5.8 * scale
        spread = math.radians(29)

        hx1 = end_x - head_len * math.cos(angle - spread)
        hy1 = end_y - head_len * math.sin(angle - spread)
        hx2 = end_x - head_len * math.cos(angle + spread)
        hy2 = end_y - head_len * math.sin(angle + spread)

        back_x = end_x - head_len * 0.68 * math.cos(angle)
        back_y = end_y - head_len * 0.68 * math.sin(angle)
        _draw_round_caps_line(draw, (start_x, start_y), (back_x, back_y), fg_color, shaft_w)

        draw.polygon([(end_x, end_y), (hx1, hy1), (hx2, hy2)], fill=fg_color)
        cap_r = shaft_w * 0.42
        for px, py in ((end_x, end_y), (hx1, hy1), (hx2, hy2)):
            draw.ellipse([px - cap_r, py - cap_r, px + cap_r, py + cap_r], fill=fg_color)

    return img.resize((s, s), Image.Resampling.LANCZOS)


@lru_cache(maxsize=128)
def _render_pill_rgba_cached(
        width: int,
        height: int,
        radius: int,
        bg_color: RgbaColor,
        text: str,
        text_color: RgbaColor,
        font_size: int,
        bold: bool,
        border_color: Optional[RgbaColor],
        border_width: int = 1,
        icon_name: Optional[str] = None,
        icon_size: int = 16,
        scale: int = 2,
) -> Image.Image:
    """超采样绘制抗锯齿圆角胶囊底图（支持纯文字或居中矢量图标）"""
    w_hi, h_hi, r_hi = width * scale, height * scale, radius * scale
    img = Image.new("RGBA", (w_hi, h_hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    outline_w = max(1, int(round(border_width * scale))) if border_color else 0
    draw.rounded_rectangle(
        [0, 0, w_hi - 1, h_hi - 1],
        radius=r_hi,
        fill=bg_color,
        outline=border_color,
        width=outline_w,
    )

    if icon_name:
        glyph_img = _render_tool_glyph_cached(
            glyph=icon_name,
            size=icon_size,
            fg_color=text_color,
        )
        glyph_hi = glyph_img.resize((icon_size * scale, icon_size * scale), Image.Resampling.LANCZOS)
        gx = (w_hi - glyph_hi.width) // 2
        gy = (h_hi - glyph_hi.height) // 2
        img.alpha_composite(glyph_hi, (gx, gy))
    else:
        font = _load_font_cached(font_size * scale, bold=bold)
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = (w_hi - tw) // 2 - bbox[0]
        ty = (h_hi - th) // 2 - bbox[1]
        draw.text((tx, ty), text, fill=text_color, font=font)

    return img.resize((width, height), Image.Resampling.LANCZOS)


@lru_cache(maxsize=32)
def _render_rounded_card_cached(
        width: int,
        height: int,
        radius: int,
        bg_color: RgbaColor,
        border_color: Optional[RgbaColor],
        scale: int = 2,
) -> ImageTk.PhotoImage:
    """超采样绘制抗锯齿圆角卡片背景"""
    w_s = max(16, int(width))
    h_s = max(16, int(height))
    r_s = max(1, min(int(radius), w_s // 2, h_s // 2))
    w_hi, h_hi, r_hi = w_s * scale, h_s * scale, r_s * scale
    img = Image.new("RGBA", (w_hi, h_hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [0, 0, w_hi - 1, h_hi - 1],
        radius=r_hi,
        fill=bg_color,
        outline=border_color,
        width=max(1, scale) if border_color else 0,
    )
    resized = img.resize((w_s, h_s), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(resized)


@lru_cache(maxsize=32)
def _render_close_icon_cached(size: int, hover: bool = False, scale: int = 2) -> ImageTk.PhotoImage:
    """超采样绘制圆角关闭徽标与抗锯齿叉号"""
    w_hi = size * scale
    img = Image.new("RGBA", (w_hi, w_hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    radius = max(3, int(size * 0.35)) * scale
    bg_rgba = (220, 38, 38, 245) if hover else (15, 23, 42, 215)
    border_rgba = (255, 255, 255, 235)

    draw.rounded_rectangle(
        [0, 0, w_hi - 1, w_hi - 1],
        radius=radius,
        fill=bg_rgba,
        outline=border_rgba,
        width=max(1, scale),
    )

    pad = max(3, int(round(size * 0.34))) * scale
    stroke_w = max(2, int(round(size * 0.11)) * scale)
    fg_rgba = (255, 255, 255, 255)

    draw.line([(pad, pad), (w_hi - 1 - pad, w_hi - 1 - pad)], fill=fg_rgba, width=stroke_w)
    draw.line([(w_hi - 1 - pad, pad), (pad, w_hi - 1 - pad)], fill=fg_rgba, width=stroke_w)

    r_cap = stroke_w // 2
    for px, py in (
            (pad, pad),
            (w_hi - 1 - pad, w_hi - 1 - pad),
            (w_hi - 1 - pad, pad),
            (pad, w_hi - 1 - pad),
    ):
        draw.ellipse([px - r_cap, py - r_cap, px + r_cap, py + r_cap], fill=fg_rgba)

    resized = img.resize((size, size), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(resized)


class RoundedPillButton(tk.Label):
    """圆角胶囊按钮组件（支持纯文本或矢量图标）"""

    def __init__(
            self,
            master: tk.Misc,
            text: str,
            command: Callable[[], None],
            width: int = 96,
            height: int = 34,
            radius: int = 17,
            bg_hex: str = "#FFFFFF",
            hover_hex: str = "#EDF2F7",
            active_hex: Optional[str] = None,
            fg_hex: str = "#1F2937",
            active_fg_hex: Optional[str] = None,
            border_hex: Optional[str] = "#E2E8F0",
            border_width: int = 1,
            font_size: int = 13,
            bold: bool = False,
            parent_bg: str = "#F5F7FA",
            icon_name: Optional[str] = None,
            icon_size: int = 17,
    ) -> None:
        super().__init__(master, bg=parent_bg, cursor="hand2", bd=0, highlightthickness=0)
        self.text = text
        self.command = command
        self.width = width
        self.height = height
        self.radius = radius
        self.bg_rgba = _hex_to_rgba(bg_hex)
        self.hover_rgba = _hex_to_rgba(hover_hex)
        self.active_rgba = _hex_to_rgba(active_hex) if active_hex else None
        self.fg_rgba = _hex_to_rgba(fg_hex)
        self.active_fg_rgba = _hex_to_rgba(active_fg_hex) if active_fg_hex else self.fg_rgba
        self.border_rgba = _hex_to_rgba(border_hex) if border_hex else None
        self.border_width = max(1, int(border_width))
        self.font_size = font_size
        self.bold = bold
        self.icon_name = icon_name
        self.icon_size = icon_size

        self._is_hovered = False
        self._is_active = False
        self._is_disabled = False
        self._photo: Optional[ImageTk.PhotoImage] = None

        self._refresh_photo()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def set_disabled(self, disabled: bool) -> None:
        if self._is_disabled == disabled:
            return
        self._is_disabled = disabled
        if disabled:
            self._is_hovered = False
        self.configure(cursor="arrow" if disabled else "hand2")
        self._refresh_photo()

    def set_active(self, active: bool) -> None:
        if self._is_active == active:
            return
        self._is_active = active
        self._refresh_photo()

    def set_text(self, text: str) -> None:
        if self.text == text:
            return
        self.text = text
        self._refresh_photo()

    def set_palette(
            self,
            bg_hex: str,
            hover_hex: str,
            fg_hex: str,
            border_hex: Optional[str] = None,
    ) -> None:
        self.bg_rgba = _hex_to_rgba(bg_hex)
        self.hover_rgba = _hex_to_rgba(hover_hex)
        self.fg_rgba = _hex_to_rgba(fg_hex)
        self.border_rgba = _hex_to_rgba(border_hex) if border_hex else None
        self._refresh_photo()

    def _refresh_photo(self) -> None:
        if self._is_active and self.active_rgba is not None:
            bg = self.active_rgba
            fg = self.active_fg_rgba
            border = None
        elif self._is_hovered and not self._is_disabled:
            bg = self.hover_rgba
            fg = self.fg_rgba
            border = self.border_rgba
        else:
            bg = self.bg_rgba
            fg = self.fg_rgba
            border = self.border_rgba

        if self._is_disabled and not self._is_active:
            fg = (fg[0], fg[1], fg[2], 125)

        rgba_img = _render_pill_rgba_cached(
            width=self.width,
            height=self.height,
            radius=self.radius,
            bg_color=bg,
            text=self.text,
            text_color=fg,
            font_size=self.font_size,
            bold=self.bold,
            border_color=border,
            border_width=self.border_width,
            icon_name=self.icon_name,
            icon_size=self.icon_size,
        )
        photo = ImageTk.PhotoImage(rgba_img)
        self._photo = photo
        self.configure(image=photo)

    def _on_enter(self, _event: Any = None) -> None:
        if self._is_disabled:
            return
        self._is_hovered = True
        self._refresh_photo()

    def _on_leave(self, _event: Any = None) -> None:
        self._is_hovered = False
        self._refresh_photo()

    def _on_click(self, _event: Any = None) -> None:
        if self._is_disabled:
            return
        self.command()


class _SettingsDialog(tk.Toplevel):
    """打码与识别设置弹框"""

    def __init__(
            self,
            parent: Optional[tk.Misc],
            current_shape: str,
            current_mode: str,
            current_color: str,
            current_auto_ocr: bool,
    ) -> None:
        super().__init__(parent)
        self.title("打码设置")
        self.configure(bg="#F8FAFC")
        self.resizable(False, False)
        if isinstance(parent, tk.Wm):
            self.transient(parent)
        self.grab_set()

        self.result: Optional[Dict[str, Any]] = None

        self._shape_var = tk.StringVar(value=current_shape)
        self._mode_var = tk.StringVar(value=current_mode)
        self._color_var = tk.StringVar(value=current_color.upper())
        self._auto_ocr_var = tk.BooleanVar(value=current_auto_ocr)

        card = tk.Frame(
            self,
            bg="#FFFFFF",
            padx=20,
            pady=18,
            highlightthickness=1,
            highlightbackground="#E2E8F0",
        )
        card.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)

        self._add_section_title(card, "打码形状")
        shape_row = tk.Frame(card, bg="#FFFFFF")
        shape_row.pack(fill=tk.X, pady=(0, 12))
        for key, label in MASK_SHAPE_LABELS.items():
            tk.Radiobutton(
                shape_row,
                text=label,
                variable=self._shape_var,
                value=key,
                bg="#FFFFFF",
                fg="#1E293B",
                selectcolor="#EFF6FF",
                activebackground="#FFFFFF",
                font=("Microsoft YaHei", 10),
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 14))

        self._add_section_title(card, "打码方式")
        mode_row = tk.Frame(card, bg="#FFFFFF")
        mode_row.pack(fill=tk.X, pady=(0, 12))
        for key, label in MASK_MODE_LABELS.items():
            tk.Radiobutton(
                mode_row,
                text=label,
                variable=self._mode_var,
                value=key,
                bg="#FFFFFF",
                fg="#1E293B",
                selectcolor="#EFF6FF",
                activebackground="#FFFFFF",
                font=("Microsoft YaHei", 10),
                cursor="hand2",
                command=self._sync_color_section_visibility,
            ).pack(side=tk.LEFT, padx=(0, 16))

        self._color_section = tk.Frame(card, bg="#FFFFFF")
        self._add_section_title(self._color_section, "打码颜色")
        color_row = tk.Frame(self._color_section, bg="#FFFFFF")
        color_row.pack(fill=tk.X, pady=(0, 6))
        for label, hex_val in MASK_COLOR_OPTIONS:
            tk.Radiobutton(
                color_row,
                text=f"{label} ({hex_val})",
                variable=self._color_var,
                value=hex_val,
                bg="#FFFFFF",
                fg="#1E293B",
                selectcolor="#EFF6FF",
                activebackground="#FFFFFF",
                font=("Microsoft YaHei", 10),
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 10))

        custom_row = tk.Frame(self._color_section, bg="#FFFFFF")
        custom_row.pack(fill=tk.X, pady=(2, 12))
        tk.Label(
            custom_row,
            text="自定义色值：",
            bg="#FFFFFF",
            fg="#475569",
            font=("Microsoft YaHei", 10),
        ).pack(side=tk.LEFT)
        tk.Entry(
            custom_row,
            textvariable=self._color_var,
            width=12,
            font=("Consolas", 10),
            relief=tk.SOLID,
            bd=1,
        ).pack(side=tk.LEFT, padx=6)

        self._ocr_section = tk.Frame(card, bg="#FFFFFF")
        self._ocr_section.pack(fill=tk.X)
        self._add_section_title(self._ocr_section, "隐私识别")
        tk.Checkbutton(
            self._ocr_section,
            text="打开或截图后自动执行 OCR 敏感信息检测",
            variable=self._auto_ocr_var,
            bg="#FFFFFF",
            fg="#1E293B",
            selectcolor="#EFF6FF",
            activebackground="#FFFFFF",
            font=("Microsoft YaHei", 10),
            cursor="hand2",
        ).pack(anchor="w", pady=(0, 14))

        footer = tk.Frame(card, bg="#FFFFFF")
        footer.pack(fill=tk.X)

        tk.Button(
            footer,
            text="恢复默认",
            bg="#F1F5F9",
            fg="#475569",
            relief=tk.FLAT,
            font=("Microsoft YaHei", 10),
            padx=12,
            pady=5,
            cursor="hand2",
            command=self._reset_defaults,
        ).pack(side=tk.LEFT)

        tk.Button(
            footer,
            text="保存",
            bg="#2563EB",
            fg="#FFFFFF",
            relief=tk.FLAT,
            font=("Microsoft YaHei", 10, "bold"),
            padx=16,
            pady=5,
            cursor="hand2",
            command=self._save,
        ).pack(side=tk.RIGHT, padx=(8, 0))

        tk.Button(
            footer,
            text="取消",
            bg="#F1F5F9",
            fg="#475569",
            relief=tk.FLAT,
            font=("Microsoft YaHei", 10),
            padx=14,
            pady=5,
            cursor="hand2",
            command=self.destroy,
        ).pack(side=tk.RIGHT)

        self._sync_color_section_visibility()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        ref_w = parent.winfo_width() if parent is not None else 0
        ref_h = parent.winfo_height() if parent is not None else 0
        ref_x = parent.winfo_rootx() if parent is not None else 0
        ref_y = parent.winfo_rooty() if parent is not None else 0
        px = ref_x + max(0, (ref_w - self.winfo_width()) // 2)
        py = ref_y + max(0, (ref_h - self.winfo_height()) // 2)
        self.geometry(f"+{px}+{py}")
        self.wait_window()

    def _sync_color_section_visibility(self) -> None:
        if self._mode_var.get() == "solid":
            if not self._color_section.winfo_manager():
                self._color_section.pack(fill=tk.X, before=self._ocr_section)
        elif self._color_section.winfo_manager():
            self._color_section.pack_forget()
        self.update_idletasks()
        self.geometry("")

    @staticmethod
    def _add_section_title(parent: tk.Misc, title: str) -> None:
        tk.Label(
            parent,
            text=title,
            bg="#FFFFFF",
            fg="#1E293B",
            font=("Microsoft YaHei", 10, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 4))

    def _reset_defaults(self) -> None:
        self._shape_var.set(DEFAULT_MASK_SHAPE)
        self._mode_var.set(DEFAULT_MASK_MODE)
        self._color_var.set(DEFAULT_MASK_COLOR)
        self._auto_ocr_var.set(False)
        self._sync_color_section_visibility()

    def _save(self) -> None:
        raw_color = self._color_var.get().strip()
        if not raw_color.startswith("#"):
            raw_color = f"#{raw_color}"
        if not _is_valid_hex_color(raw_color):
            messagebox.showwarning("颜色格式无效", "请输入 6 位十六进制颜色，例如 #000000", parent=self)
            return
        self.result = {
            "mask_shape": self._shape_var.get(),
            "mask_mode": self._mode_var.get(),
            "mask_color": raw_color.upper(),
            "auto_ocr": bool(self._auto_ocr_var.get()),
        }
        self.destroy()


def _normalize_shape_rect(x1: int, y1: int, x2: int, y2: int, shape: str) -> Rect:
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


def _find_corner_at_disp(
        cx: float,
        cy: float,
        corners: Dict[CornerName, Tuple[float, float]],
) -> Optional[CornerName]:
    for name, (hx, hy) in corners.items():
        if abs(cx - hx) <= HANDLE_HIT_RADIUS and abs(cy - hy) <= HANDLE_HIT_RADIUS:
            return name
    return None


def _draw_boxes_on_image(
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


def _draw_arrows_on_image(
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


def _apply_shaped_masks(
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
        for rect in rects:
            x1, y1, x2, y2 = _normalize_shape_rect(*rect, shape=shape)
            if x2 <= x1 or y2 <= y1:
                continue
            if shape in ("ellipse", "circle"):
                draw.ellipse([x1, y1, x2, y2], fill=color_hex)
            elif shape == "round_rect":
                radius = max(4, min(28, min(x2 - x1, y2 - y1) // 4))
                draw.rounded_rectangle([x1, y1, x2, y2], radius=radius, fill=color_hex)
            else:
                draw.rectangle([x1, y1, x2, y2], fill=color_hex)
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
    for rect in rects:
        x1, y1, x2, y2 = _normalize_shape_rect(*rect, shape=shape)
        if x2 <= x1 or y2 <= y1:
            continue
        if shape in ("ellipse", "circle"):
            mdraw.ellipse([x1, y1, x2, y2], fill=255)
        elif shape == "round_rect":
            radius = max(4, min(28, min(x2 - x1, y2 - y1) // 4))
            mdraw.rounded_rectangle([x1, y1, x2, y2], radius=radius, fill=255)

    return Image.composite(full_masked, image, mask)


class PrivacyEditorWindow:
    BG_APP = "#F5F7FA"
    BG_CARD = "#FFFFFF"
    TEXT_PRIMARY = "#1E293B"
    TEXT_MUTED = "#64748B"
    ACCENT = "#2563EB"
    ACCENT_HOVER = "#1D4ED8"
    BOX_COLOR = "#EF4444"
    SELECTED_BOX_COLOR = "#F97316"
    CLOSE_BTN_MAX = 16
    CLOSE_BTN_MIN = 11
    CLOSE_RIGHT_PAD = 8
    CLOSE_V_PAD = 5
    TOOLBAR_OUTER_PAD = 11
    TOOLBAR_CORNER_RADIUS = 12
    _OCR_SPINNER_FRAMES = (
        "识别中 ·",
        "识别中 ··",
        "识别中 ···",
        "识别中 ··",
    )

    def __init__(
            self,
            root: tk.Tk,
            source_image: Image.Image,
            detector: Optional[PrivacyDetector] = None,
    ) -> None:
        self.root = root
        self.root.title("隐私打码小工具 · 本地离线处理")
        self.root.configure(bg=self.BG_APP)

        self.original_image = source_image.convert("RGB")
        self.detector = detector

        prefs = _load_prefs()
        self.auto_ocr_enabled: bool = bool(prefs["auto_ocr"])
        self.mask_shape: str = str(prefs["mask_shape"])
        self.mode_var = tk.StringVar(value=str(prefs["mask_mode"]))
        self.mask_color_var = tk.StringVar(value=str(prefs["mask_color"]))

        # 启动或重新打开时重置为“打码”
        self.active_tool: str = DEFAULT_ACTIVE_TOOL

        self.scale: float = 1.0
        self.disp_w: int = 1
        self.disp_h: int = 1
        self._base_disp_image: Image.Image = self.original_image
        self._rendered_img_cache_key: Optional[
            Tuple[
                str,
                str,
                str,
                Tuple[Rect, ...],
                Tuple[Tuple[int, int, int, int, str, int], ...],
                Tuple[Tuple[int, int, str, str, int, Optional[int], Optional[int]], ...],
                Tuple[Tuple[int, int, int, int, str, int], ...],
                int,
                int,
            ]
        ] = None
        self._cached_display_pil: Optional[Image.Image] = None

        self.rects: List[Rect] = []
        self.boxes: List[BoxAnnotation] = []
        self.texts: List[TextAnnotation] = []
        self.arrows: List[ArrowAnnotation] = []
        self.undo_stack: List[UndoSnapshot] = []
        self.selected_idx: Optional[int] = None
        self.selected_box_idx: Optional[int] = None
        self.selected_text_idx: Optional[int] = None
        self.selected_arrow_idx: Optional[int] = None

        self.drag_start: Optional[Tuple[int, int]] = None
        self.moving_rect_idx: Optional[int] = None
        self.moving_box_idx: Optional[int] = None
        self.moving_text_idx: Optional[int] = None
        self.moving_arrow_idx: Optional[int] = None
        self.move_last_orig: Optional[Tuple[int, int]] = None
        self.move_pushed_undo: bool = False
        self._geom_dirty_during_drag: bool = False

        # 选框角点缩放状态
        self.resizing_box_idx: Optional[int] = None
        self.resizing_box_corner: Optional[CornerName] = None
        self.resizing_box_anchor_orig: Optional[Tuple[int, int]] = None

        # 文本角点与四边调节宽高状态（对齐选框拖动手感）
        self.resizing_text_idx: Optional[int] = None
        self.resizing_text_corner: Optional[CornerName] = None
        self.resizing_text_anchor_orig: Optional[Tuple[int, int]] = None
        self.resizing_text_edge_idx: Optional[int] = None
        self.resizing_text_edge: Optional[EdgeName] = None
        self.resizing_text_edge_init_bounds_orig: Optional[Tuple[int, int, int, int]] = None

        self.resize_pushed_undo: bool = False

        self.pressed_close_idx: Optional[int] = None
        self.hover_close_idx: Optional[int] = None
        self.temp_shape_id: Optional[int] = None
        self.temp_shape_kind: Optional[str] = None
        self.temp_box_id: Optional[int] = None
        self.temp_arrow_id: Optional[int] = None
        self.tk_img: Optional[ImageTk.PhotoImage] = None
        self._toolbar_card_photo: Optional[ImageTk.PhotoImage] = None
        self._close_icons: List[ImageTk.PhotoImage] = []
        self._locked_buttons: List[RoundedPillButton] = []

        self._ocr_running: bool = False
        self._detect_seq: int = 0
        self._ocr_anim_after_id: Optional[str] = None
        self._ocr_anim_idx: int = 0
        self._resize_after_id: Optional[str] = None
        self._is_closed: bool = False

        self.root.bind("<Destroy>", self._on_root_destroy, add="+")
        self.root.bind("<Configure>", self._on_root_configure, add="+")

        self._build_ui()
        self._bind_shortcuts()
        self._sync_status_badges()
        self._sync_tool_buttons()
        self._recompute_display_geometry(avail_w=1120, avail_h=700)
        self._render(force_image=True)

        if self.auto_ocr_enabled:
            self._start_ocr_detection()

    def _on_root_destroy(self, event: Any = None) -> None:
        if event is not None and event.widget is not self.root:
            return
        self._is_closed = True
        self._stop_ocr_button_animation()
        if self._resize_after_id is not None:
            try:
                self.root.after_cancel(self._resize_after_id)
            except tk.TclError:
                pass
            self._resize_after_id = None

    def _on_root_configure(self, event: Any = None) -> None:
        if self._is_closed or event is None or event.widget is not self.root:
            return
        if self._resize_after_id is not None:
            try:
                self.root.after_cancel(self._resize_after_id)
            except tk.TclError:
                pass
        try:
            self._resize_after_id = self.root.after(80, self._apply_window_resize)
        except tk.TclError:
            self._resize_after_id = None

    def _apply_window_resize(self) -> None:
        self._resize_after_id = None
        if self._is_closed or not self.canvas_wrap.winfo_exists():
            return
        avail_w = max(200, self.canvas_wrap.winfo_width() - self.TOOLBAR_OUTER_PAD * 2)
        avail_h = max(160, self.canvas_wrap.winfo_height() - self.TOOLBAR_OUTER_PAD * 2)
        old_w, old_h = self.disp_w, self.disp_h
        self._recompute_display_geometry(avail_w=avail_w, avail_h=avail_h)
        if (self.disp_w, self.disp_h) != (old_w, old_h):
            self._render(force_image=True)
        else:
            self._center_canvas_in_wrap()

    def _center_canvas_in_wrap(self) -> None:
        self.canvas.place(
            relx=0.5,
            rely=0.5,
            anchor=tk.CENTER,
            width=self.disp_w,
            height=self.disp_h,
        )

    def _recompute_display_geometry(self, avail_w: int, avail_h: int) -> None:
        img_w = max(1, self.original_image.width)
        img_h = max(1, self.original_image.height)
        scale_w = avail_w / img_w
        scale_h = avail_h / img_h
        self.scale = max(0.05, min(1.5 if img_w < 480 and img_h < 320 else 1.0, scale_w, scale_h))

        self.disp_w = max(1, int(round(img_w * self.scale)))
        self.disp_h = max(1, int(round(img_h * self.scale)))

        resample = Image.Resampling.BICUBIC if self.scale > 1.0 else Image.Resampling.BILINEAR
        self._base_disp_image = self.original_image.resize((self.disp_w, self.disp_h), resample)
        self._rendered_img_cache_key = None
        self._cached_display_pil = None

        self.canvas.configure(width=self.disp_w, height=self.disp_h)
        self._center_canvas_in_wrap()

    def _on_toolbar_bg_configure(self, event: Any = None) -> None:
        if self._is_closed or not hasattr(self, "toolbar_bg_canvas"):
            return
        w = max(64, int(event.width) if event is not None else self.toolbar_bg_canvas.winfo_width())
        self._toolbar_frame.update_idletasks()
        content_h = max(34, self._toolbar_frame.winfo_reqheight())
        pad_v = 9
        total_h = content_h + pad_v * 2
        if int(self.toolbar_bg_canvas.cget("height")) != total_h:
            self.toolbar_bg_canvas.configure(height=total_h)

        photo = _render_rounded_card_cached(
            width=w,
            height=total_h,
            radius=self.TOOLBAR_CORNER_RADIUS,
            bg_color=(255, 255, 255, 255),
            border_color=(226, 232, 240, 255),
        )
        self._toolbar_card_photo = photo
        self.toolbar_bg_canvas.delete("card_bg")
        self.toolbar_bg_canvas.create_image(0, 0, anchor=tk.NW, image=photo, tags="card_bg")
        self.toolbar_bg_canvas.tag_lower("card_bg")

        inner_x = 12
        inner_w = max(32, w - inner_x * 2)
        self.toolbar_bg_canvas.coords("toolbar_win", inner_x, pad_v)
        self.toolbar_bg_canvas.itemconfigure("toolbar_win", width=inner_w, height=content_h)

    def _build_ui(self) -> None:
        toolbar_wrap = tk.Frame(
            self.root,
            bg=self.BG_APP,
            padx=self.TOOLBAR_OUTER_PAD,
            pady=0,
        )
        toolbar_wrap.pack(fill=tk.X, pady=(self.TOOLBAR_OUTER_PAD, 0))

        self.toolbar_bg_canvas = tk.Canvas(
            toolbar_wrap,
            height=54,
            bg=self.BG_APP,
            bd=0,
            highlightthickness=0,
        )
        self.toolbar_bg_canvas.pack(fill=tk.X)
        self.toolbar_bg_canvas.bind("<Configure>", self._on_toolbar_bg_configure)

        toolbar = tk.Frame(
            self.toolbar_bg_canvas,
            bg=self.BG_CARD,
        )
        self._toolbar_frame = toolbar
        self.toolbar_bg_canvas.create_window(12, 9, anchor=tk.NW, window=toolbar, tags="toolbar_win")

        self.mask_tool_btn = RoundedPillButton(
            toolbar,
            text="打码",
            command=self._on_mask_tool_click,
            width=54,
            height=32,
            radius=15,
            bg_hex="#FCE8E6",
            hover_hex="#FAD2CF",
            active_hex="#D93025",
            fg_hex="#A50E0E",
            active_fg_hex="#FFFFFF",
            border_hex="#F6AEA9",
            border_width=2,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.mask_tool_btn.pack(side=tk.LEFT, padx=2)
        self.mask_tool_btn.bind("<Button-3>", self._on_mask_button_right_click, add="+")
        self._locked_buttons.append(self.mask_tool_btn)

        self.box_tool_btn = RoundedPillButton(
            toolbar,
            text="选框",
            command=self._on_box_tool_click,
            width=44,
            height=32,
            radius=15,
            bg_hex="#E8F0FE",
            hover_hex="#D2E3FC",
            active_hex="#1A73E8",
            fg_hex="#174EA6",
            active_fg_hex="#FFFFFF",
            border_hex="#AECBFA",
            border_width=2,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
            icon_name="box",
            icon_size=17,
        )
        self.box_tool_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.box_tool_btn)

        self.text_tool_btn = RoundedPillButton(
            toolbar,
            text="文本",
            command=self._on_text_tool_click,
            width=44,
            height=32,
            radius=15,
            bg_hex="#E6F4EA",
            hover_hex="#CEEAD6",
            active_hex="#188038",
            fg_hex="#137333",
            active_fg_hex="#FFFFFF",
            border_hex="#A8DAB5",
            border_width=2,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
            icon_name="text",
            icon_size=17,
        )
        self.text_tool_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.text_tool_btn)

        self.arrow_tool_btn = RoundedPillButton(
            toolbar,
            text="箭头",
            command=self._on_arrow_tool_click,
            width=44,
            height=32,
            radius=15,
            bg_hex="#FEF7E0",
            hover_hex="#FEEFC3",
            active_hex="#E37400",
            fg_hex="#B06000",
            active_fg_hex="#FFFFFF",
            border_hex="#FDE293",
            border_width=2,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
            icon_name="arrow",
            icon_size=17,
        )
        self.arrow_tool_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.arrow_tool_btn)

        _ToolbarDivider(toolbar, self.BG_CARD, height=32).pack(side=tk.LEFT, padx=2)

        self.shape_badge = RoundedPillButton(
            toolbar,
            text=MASK_SHAPE_LABELS[self.mask_shape],
            command=self._open_settings_dialog,
            width=64,
            height=28,
            radius=14,
            bg_hex="#F8FAFC",
            hover_hex="#E2E8F0",
            fg_hex=self.TEXT_PRIMARY,
            border_hex="#CBD5E1",
            border_width=1,
            font_size=11,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.shape_badge.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.shape_badge)

        self.mode_badge = RoundedPillButton(
            toolbar,
            text=MASK_MODE_LABELS[self.mode_var.get()],
            command=self._open_settings_dialog,
            width=64,
            height=28,
            radius=14,
            bg_hex="#F8FAFC",
            hover_hex="#E2E8F0",
            fg_hex=self.TEXT_PRIMARY,
            border_hex="#CBD5E1",
            border_width=1,
            font_size=11,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.mode_badge.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.mode_badge)

        init_col = self.mask_color_var.get()
        self.color_badge = RoundedPillButton(
            toolbar,
            text=init_col,
            command=self._open_settings_dialog,
            width=68,
            height=28,
            radius=14,
            bg_hex=init_col,
            hover_hex=init_col,
            fg_hex=_pick_contrasting_fg_hex(init_col),
            border_hex="#CBD5E1",
            border_width=1,
            font_size=11,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self._locked_buttons.append(self.color_badge)

        self._toolbar_sep_after_badges = _ToolbarDivider(toolbar, self.BG_CARD, height=32)
        self._toolbar_sep_after_badges.pack(side=tk.LEFT, padx=2)

        self.ocr_btn = RoundedPillButton(
            toolbar,
            text="一键 OCR 打码",
            command=self._on_manual_ocr_click,
            width=106,
            height=32,
            radius=16,
            bg_hex="#EFF6FF",
            hover_hex="#DBEAFE",
            active_hex=self.ACCENT,
            fg_hex=self.ACCENT,
            active_fg_hex="#FFFFFF",
            border_hex="#BFDBFE",
            border_width=2,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.ocr_btn.pack(side=tk.LEFT, padx=2)

        _ToolbarDivider(toolbar, self.BG_CARD, height=32).pack(side=tk.LEFT, padx=2)

        self.capture_btn = RoundedPillButton(
            toolbar,
            text="截图",
            command=self._capture_new_region,
            width=56,
            height=32,
            radius=16,
            bg_hex="#F0FDF4",
            hover_hex="#DCFCE7",
            fg_hex="#15803D",
            border_hex="#BBF7D0",
            border_width=2,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.capture_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.capture_btn)

        self.select_btn = RoundedPillButton(
            toolbar,
            text="选择",
            command=self._select_local_image,
            width=56,
            height=32,
            radius=16,
            bg_hex="#F0FDF4",
            hover_hex="#DCFCE7",
            fg_hex="#15803D",
            border_hex="#BBF7D0",
            border_width=2,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.select_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.select_btn)

        self.undo_btn = RoundedPillButton(
            toolbar,
            text="撤销",
            command=self._undo,
            width=56,
            height=32,
            radius=16,
            bg_hex="#FFFFFF",
            hover_hex="#F1F5F9",
            fg_hex=self.TEXT_PRIMARY,
            border_hex="#CBD5E1",
            border_width=2,
            font_size=12,
            parent_bg=self.BG_CARD,
        )
        self.undo_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.undo_btn)

        self.clear_btn = RoundedPillButton(
            toolbar,
            text="清空",
            command=self._clear_all,
            width=56,
            height=32,
            radius=16,
            bg_hex="#FFF5F5",
            hover_hex="#FEE2E2",
            fg_hex="#DC2626",
            border_hex="#FECACA",
            border_width=2,
            font_size=12,
            parent_bg=self.BG_CARD,
        )
        self.clear_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.clear_btn)

        self.copy_btn = RoundedPillButton(
            toolbar,
            text="复制并完成",
            command=self._copy_and_close,
            width=108,
            height=34,
            radius=17,
            bg_hex=self.ACCENT,
            hover_hex=self.ACCENT_HOVER,
            fg_hex="#FFFFFF",
            border_hex="#1E40AF",
            border_width=2,
            font_size=13,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.copy_btn.pack(side=tk.RIGHT, padx=2)
        self._locked_buttons.append(self.copy_btn)

        self.count_badge = RoundedPillButton(
            toolbar,
            text="已打码 0 处",
            command=lambda: None,
            width=88,
            height=30,
            radius=15,
            bg_hex="#F1F5F9",
            hover_hex="#F1F5F9",
            fg_hex=self.TEXT_MUTED,
            border_hex=None,
            border_width=1,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.count_badge.configure(cursor="arrow")
        self.count_badge.unbind("<Button-1>")
        self.count_badge.pack(side=tk.RIGHT, padx=2)

        self.canvas_wrap = tk.Frame(
            self.root,
            bg=self.BG_APP,
            padx=self.TOOLBAR_OUTER_PAD,
            pady=self.TOOLBAR_OUTER_PAD,
        )
        self.canvas_wrap.pack(fill=tk.BOTH, expand=True)
        self.canvas_wrap.bind("<Configure>", lambda _e: self._center_canvas_in_wrap(), add="+")

        self.canvas = tk.Canvas(
            self.canvas_wrap,
            width=self.disp_w,
            height=self.disp_h,
            bg="#0F172A",
            highlightthickness=1,
            highlightbackground="#CBD5E1",
        )
        self._center_canvas_in_wrap()

        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<Motion>", self._on_mouse_move)

    def _clear_selection(self) -> None:
        self.selected_idx = None
        self.selected_box_idx = None
        self.selected_text_idx = None
        self.selected_arrow_idx = None

    def _clear_moving_state(self) -> None:
        self.moving_rect_idx = None
        self.moving_box_idx = None
        self.moving_text_idx = None
        self.moving_arrow_idx = None
        self.move_last_orig = None
        self.move_pushed_undo = False

    def _clear_resizing_state(self) -> None:
        self.resizing_box_idx = None
        self.resizing_box_corner = None
        self.resizing_box_anchor_orig = None
        self.resizing_text_idx = None
        self.resizing_text_corner = None
        self.resizing_text_anchor_orig = None
        self.resizing_text_edge_idx = None
        self.resizing_text_edge = None
        self.resizing_text_edge_init_bounds_orig = None
        self.resize_pushed_undo = False

    def _clear_temp_shapes(self) -> None:
        if self.temp_shape_id:
            self.canvas.delete(self.temp_shape_id)
            self.temp_shape_id = None
            self.temp_shape_kind = None
        if self.temp_box_id:
            self.canvas.delete(self.temp_box_id)
            self.temp_box_id = None
        if self.temp_arrow_id:
            self.canvas.delete(self.temp_arrow_id)
            self.temp_arrow_id = None

    def _set_active_tool(self, tool: str) -> None:
        if tool not in ("mask", "box", "text", "arrow"):
            return
        self.active_tool = tool
        self._sync_tool_buttons()
        self.canvas.configure(cursor="crosshair")

    def _sync_tool_buttons(self) -> None:
        self.mask_tool_btn.set_active(self.active_tool == "mask")
        self.box_tool_btn.set_active(self.active_tool == "box")
        self.text_tool_btn.set_active(self.active_tool == "text")
        self.arrow_tool_btn.set_active(self.active_tool == "arrow")

    def _on_mask_tool_click(self) -> None:
        if self._ocr_running:
            return
        self._set_active_tool("mask")

    def _on_mask_button_right_click(self, _event: Any = None) -> None:
        if self._ocr_running:
            return
        self._set_active_tool("mask")
        self._open_settings_dialog()

    def _on_box_tool_click(self) -> None:
        if self._ocr_running:
            return
        self._set_active_tool("box")

    def _on_text_tool_click(self) -> None:
        if self._ocr_running:
            return
        self._set_active_tool("text")

    def _on_arrow_tool_click(self) -> None:
        if self._ocr_running:
            return
        self._set_active_tool("arrow")

    def _open_settings_dialog(self) -> None:
        if self._ocr_running:
            return
        dlg = _SettingsDialog(
            self.root,
            current_shape=self.mask_shape,
            current_mode=self.mode_var.get(),
            current_color=self.mask_color_var.get(),
            current_auto_ocr=self.auto_ocr_enabled,
        )
        if not self._is_closed and self.root.winfo_exists():
            try:
                self.root.focus_force()
            except tk.TclError:
                pass
        if not dlg.result:
            return

        prev_auto_ocr = self.auto_ocr_enabled
        self.mask_shape = dlg.result["mask_shape"]
        self.mode_var.set(dlg.result["mask_mode"])
        self.mask_color_var.set(dlg.result["mask_color"])
        self.auto_ocr_enabled = dlg.result["auto_ocr"]

        _save_prefs(
            {
                "auto_ocr": self.auto_ocr_enabled,
                "mask_mode": self.mode_var.get(),
                "mask_color": self.mask_color_var.get(),
                "mask_shape": self.mask_shape,
            }
        )
        self._sync_status_badges()
        self._render(force_image=True)

        if self.auto_ocr_enabled and not prev_auto_ocr and not self.rects:
            self._start_ocr_detection()

    def _sync_status_badges(self) -> None:
        self.shape_badge.set_text(MASK_SHAPE_LABELS.get(self.mask_shape, self.mask_shape))
        cur_mode = self.mode_var.get()
        self.mode_badge.set_text(MASK_MODE_LABELS.get(cur_mode, cur_mode))

        if cur_mode == "solid":
            col = self.mask_color_var.get().upper()
            self.color_badge.set_text(col)
            self.color_badge.set_palette(
                bg_hex=col,
                hover_hex=col,
                fg_hex=_pick_contrasting_fg_hex(col),
                border_hex="#CBD5E1",
            )
            if not self.color_badge.winfo_manager():
                self.color_badge.pack(side=tk.LEFT, padx=2, before=self._toolbar_sep_after_badges)
        elif self.color_badge.winfo_manager():
            self.color_badge.pack_forget()

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-z>", self._on_undo_shortcut)
        self.root.bind("<Control-Z>", self._on_undo_shortcut)
        self.root.bind("<Delete>", self._on_delete_shortcut)
        self.root.bind("<BackSpace>", self._on_delete_shortcut)
        self.root.bind("<Return>", self._on_enter_shortcut)
        self.root.bind("<Escape>", self._on_escape_shortcut)

    def _on_undo_shortcut(self, _event: Any = None) -> None:
        if self._ocr_running:
            return
        self._undo()

    def _on_delete_shortcut(self, _event: Any = None) -> None:
        if self._ocr_running:
            return
        if self.selected_arrow_idx is not None and 0 <= self.selected_arrow_idx < len(self.arrows):
            self._push_undo()
            self.arrows.pop(self.selected_arrow_idx)
            self.selected_arrow_idx = None
            self._render(force_image=True)
            return
        if self.selected_text_idx is not None and 0 <= self.selected_text_idx < len(self.texts):
            self._push_undo()
            self.texts.pop(self.selected_text_idx)
            self.selected_text_idx = None
            self._render(force_image=True)
            return
        if self.selected_box_idx is not None and 0 <= self.selected_box_idx < len(self.boxes):
            self._push_undo()
            self.boxes.pop(self.selected_box_idx)
            self.selected_box_idx = None
            self._render(force_image=True)
            return
        if not self.rects:
            return
        idx = (
            self.selected_idx
            if self.selected_idx is not None and 0 <= self.selected_idx < len(self.rects)
            else len(self.rects) - 1
        )
        self._push_undo()
        self.rects.pop(idx)
        self.selected_idx = None
        self._render(force_image=True)

    def _on_enter_shortcut(self, _event: Any = None) -> None:
        if self._ocr_running:
            return
        self._copy_and_close()

    def _on_escape_shortcut(self, _event: Any = None) -> None:
        if self.drag_start is not None:
            self.drag_start = None
            self._clear_temp_shapes()
        if (
                self.moving_rect_idx is not None
                or self.moving_box_idx is not None
                or self.moving_text_idx is not None
                or self.moving_arrow_idx is not None
                or self.resizing_box_idx is not None
                or self.resizing_text_idx is not None
                or self.resizing_text_edge_idx is not None
        ):
            was_pushed = self.move_pushed_undo or self.resize_pushed_undo
            self._clear_moving_state()
            self._clear_resizing_state()
            self._geom_dirty_during_drag = False
            if was_pushed and self.undo_stack:
                self.rects, self.boxes, self.texts, self.arrows = self.undo_stack.pop()
                self._render(force_image=True)
                return
        self._clear_selection()
        self._render(force_image=False)

    def _set_ocr_lock_state(self, locked: bool) -> None:
        for btn in self._locked_buttons:
            btn.set_disabled(locked)
        if locked:
            self.drag_start = None
            self._clear_moving_state()
            self._clear_resizing_state()
            self._geom_dirty_during_drag = False
            self.pressed_close_idx = None
            self.hover_close_idx = None
            self._clear_temp_shapes()
            self.canvas.configure(cursor="watch")
        else:
            self.canvas.configure(cursor="crosshair")

    def _start_ocr_button_animation(self) -> None:
        self._stop_ocr_button_animation()
        self._ocr_anim_idx = 0
        self.ocr_btn.set_active(True)
        self.ocr_btn.set_disabled(True)
        self._tick_ocr_button_animation()

    def _tick_ocr_button_animation(self) -> None:
        self._ocr_anim_after_id = None
        if self._is_closed or not self._ocr_running:
            return
        frame = self._OCR_SPINNER_FRAMES[self._ocr_anim_idx % len(self._OCR_SPINNER_FRAMES)]
        self._ocr_anim_idx += 1
        self.ocr_btn.set_text(frame)
        try:
            self._ocr_anim_after_id = self.root.after(220, self._tick_ocr_button_animation)
        except tk.TclError:
            self._ocr_anim_after_id = None

    def _stop_ocr_button_animation(self) -> None:
        if self._ocr_anim_after_id is not None:
            try:
                self.root.after_cancel(self._ocr_anim_after_id)
            except tk.TclError:
                pass
            self._ocr_anim_after_id = None
        if not self._is_closed:
            try:
                self.ocr_btn.set_active(False)
                self.ocr_btn.set_disabled(False)
                self.ocr_btn.set_text("一键 OCR 打码")
            except tk.TclError:
                pass

    def _on_manual_ocr_click(self) -> None:
        if self._ocr_running:
            return
        self._start_ocr_detection()

    def _start_ocr_detection(self) -> None:
        if self._is_closed or self._ocr_running:
            return
        self._detect_seq += 1
        seq = self._detect_seq
        snapshot_img = self.original_image.copy()
        self._ocr_running = True
        self._set_ocr_lock_state(True)
        self._start_ocr_button_animation()
        threading.Thread(
            target=self._detect_worker,
            args=(seq, snapshot_img),
            daemon=True,
        ).start()

    def _load_source_image(self, image: Image.Image) -> None:
        self._detect_seq += 1
        self._ocr_running = False
        self._stop_ocr_button_animation()
        self._set_ocr_lock_state(False)

        self.original_image = image.convert("RGB")
        self.rects = []
        self.boxes = []
        self.texts = []
        self.arrows = []
        self.undo_stack = []
        self._clear_selection()
        self.drag_start = None
        self._clear_moving_state()
        self._clear_resizing_state()
        self._geom_dirty_during_drag = False
        self.pressed_close_idx = None
        self.hover_close_idx = None
        self._clear_temp_shapes()

        avail_w = (
            max(200, self.canvas_wrap.winfo_width() - self.TOOLBAR_OUTER_PAD * 2)
            if self.canvas_wrap.winfo_width() > 1
            else 1120
        )
        avail_h = (
            max(160, self.canvas_wrap.winfo_height() - self.TOOLBAR_OUTER_PAD * 2)
            if self.canvas_wrap.winfo_height() > 1
            else 700
        )
        self._recompute_display_geometry(avail_w=avail_w, avail_h=avail_h)
        self._render(force_image=True)

        if self.auto_ocr_enabled:
            self._start_ocr_detection()

    def _capture_new_region(self) -> None:
        if self._is_closed or self._ocr_running:
            return
        captured = capture_screen_region(self.root, hide_window=self.root)
        if captured is None or self._is_closed:
            return
        self._load_source_image(captured)

    def _select_local_image(self) -> None:
        if self._is_closed or self._ocr_running:
            return
        file_path = filedialog.askopenfilename(
            parent=self.root,
            title="选择本地图片",
            filetypes=[
                ("图片文件", "*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff"),
                ("PNG 图片", "*.png"),
                ("JPEG 图片", "*.jpg *.jpeg"),
                ("所有文件", "*.*"),
            ],
        )
        if not file_path or self._is_closed:
            return
        try:
            with Image.open(file_path) as opened:
                loaded = opened.convert("RGB")
        except (OSError, UnidentifiedImageError, ValueError) as exc:
            logger.warning("Failed to open local image (%s): %s", file_path, exc)
            messagebox.showerror("打开失败", "无法读取所选图片文件，请选择有效的图片。", parent=self.root)
            return
        self._load_source_image(loaded)

    def _place_text_at(self, tx: int, ty: int) -> None:
        if self._ocr_running:
            return
        content = simpledialog.askstring(
            "添加文本",
            "输入要添加到图片上的文本：",
            parent=self.root,
        )
        if content is None:
            return
        clean = content.strip()
        if not clean:
            return

        clamped_x = max(4, min(max(4, self.original_image.width - 20), tx))
        clamped_y = max(4, min(max(4, self.original_image.height - 20), ty))
        base_font_size = max(
            16,
            min(48, int(round(max(self.original_image.width, self.original_image.height) * 0.022))),
        )
        self._push_undo()
        self.texts.append(
            TextAnnotation(
                x=clamped_x,
                y=clamped_y,
                text=clean,
                color=self.mask_color_var.get()
                if self.mask_color_var.get() != DEFAULT_MASK_COLOR
                else "#EF4444",
                font_size=base_font_size,
            )
        )
        self._clear_selection()
        self.selected_text_idx = len(self.texts) - 1
        self._render(force_image=True)

    def _detect_worker(self, seq: int, target_image: Image.Image) -> None:
        new_rects: List[Rect] = []
        try:
            if self._is_closed or seq != self._detect_seq:
                return
            detector = self.detector or PrivacyDetector()
            if self._is_closed or seq != self._detect_seq:
                return
            detected: List[BoxWithLabel] = detector.detect(target_image)
            new_rects = [(x1, y1, x2, y2) for (x1, y1, x2, y2, _) in detected]
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            logger.warning("OCR detection failed (seq=%s): %s", seq, exc)
            new_rects = []
        finally:
            try:
                if not self._is_closed and self.root.winfo_exists():
                    self.root.after(0, partial(self._apply_detected_rects, seq, new_rects))
            except tk.TclError:
                pass

    def _apply_detected_rects(self, seq: int, detected_rects: List[Rect]) -> None:
        if seq != self._detect_seq:
            return
        self._ocr_running = False
        self._stop_ocr_button_animation()
        if self._is_closed or not self.root.winfo_exists():
            return
        self._set_ocr_lock_state(False)
        if detected_rects:
            self._push_undo()
            merged = list(self.rects)
            existing_set = set(merged)
            for r in detected_rects:
                if r not in existing_set:
                    merged.append(r)
                    existing_set.add(r)
            self.rects = merged
            self._clear_selection()
            self.selected_idx = len(self.rects) - 1
        self._render(force_image=True)

    def _push_undo(self) -> None:
        self.undo_stack.append(
            (
                list(self.rects),
                [BoxAnnotation(b.x1, b.y1, b.x2, b.y2, b.color, b.width) for b in self.boxes],
                [
                    TextAnnotation(t.x, t.y, t.text, t.color, t.font_size, t.custom_w, t.custom_h)
                    for t in self.texts
                ],
                [ArrowAnnotation(a.x1, a.y1, a.x2, a.y2, a.color, a.width) for a in self.arrows],
            )
        )

    def _undo(self) -> None:
        if self._ocr_running or not self.undo_stack:
            return
        self.rects, self.boxes, self.texts, self.arrows = self.undo_stack.pop()
        self._clear_selection()
        self._render(force_image=True)

    def _clear_all(self) -> None:
        if self._ocr_running or (not self.rects and not self.boxes and not self.texts and not self.arrows):
            return
        self._push_undo()
        self.rects = []
        self.boxes = []
        self.texts = []
        self.arrows = []
        self._clear_selection()
        self._render(force_image=True)

    def _to_orig_coords(self, cx: int, cy: int) -> Tuple[int, int]:
        max_x = max(0, self.original_image.width - 1)
        max_y = max(0, self.original_image.height - 1)
        ox = int(max(0, min(max_x, cx / self.scale)))
        oy = int(max(0, min(max_y, cy / self.scale)))
        return ox, oy

    def _get_disp_rect_bounds(self, rect: Rect) -> Tuple[int, int, int, int]:
        x1, y1, x2, y2 = rect
        dx1 = max(0, min(self.disp_w, int(min(x1, x2) * self.scale)))
        dy1 = max(0, min(self.disp_h, int(min(y1, y2) * self.scale)))
        dx2 = max(0, min(self.disp_w, int(max(x1, x2) * self.scale)))
        dy2 = max(0, min(self.disp_h, int(max(y1, y2) * self.scale)))
        return dx1, dy1, dx2, dy2

    @staticmethod
    def _rect_corners(x1: float, y1: float, x2: float, y2: float) -> Dict[CornerName, Tuple[float, float]]:
        return {
            "nw": (x1, y1),
            "ne": (x2, y1),
            "se": (x2, y2),
            "sw": (x1, y2),
        }

    @staticmethod
    def _find_edge_at_disp(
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

    @staticmethod
    def _corner_cursor(corner: CornerName) -> str:
        return "size_nw_se" if corner in ("nw", "se") else "size_ne_sw"

    @staticmethod
    def _edge_cursor(edge: EdgeName) -> str:
        return "sb_v_double_arrow" if edge in ("n", "s") else "sb_h_double_arrow"

    def _get_box_disp_bounds(self, b: BoxAnnotation) -> Tuple[float, float, float, float]:
        left = min(b.x1, b.x2) * self.scale
        top = min(b.y1, b.y2) * self.scale
        right = max(b.x1, b.x2) * self.scale
        bottom = max(b.y1, b.y2) * self.scale
        return left, top, right, bottom

    def _find_clicked_box_index(self, ox: int, oy: int) -> int:
        for idx in range(len(self.boxes) - 1, -1, -1):
            b = self.boxes[idx]
            left, right = sorted((b.x1, b.x2))
            top, bottom = sorted((b.y1, b.y2))
            if left <= ox <= right and top <= oy <= bottom:
                return idx
        return -1

    @staticmethod
    def _text_padding(font_size: int) -> int:
        return max(8, int(round(font_size * 0.45)))

    @classmethod
    def _wrap_text_lines(cls, text: str, font: FontType, max_inner_w: float) -> List[str]:
        if max_inner_w <= 8 or not text:
            return [text]
        probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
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

    @classmethod
    def _compute_text_box_and_pos(
            cls,
            x: float,
            y: float,
            text: str,
            font_size: int,
            custom_w: Optional[float] = None,
            custom_h: Optional[float] = None,
    ) -> Tuple[float, float, float, float, List[Tuple[str, float, float, float]]]:
        """
        返回 (bx1, by1, bx2, by2, line_items)，
        其中 line_items 每项为 (line_text, lx, ly, line_step_y)，保证各行独立水平居中且整体垂直居中。
        """
        fsize = max(10, int(round(font_size)))
        font = _load_font_cached(fsize, bold=True)
        pad = cls._text_padding(fsize)
        probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))

        if custom_w is not None and custom_w > pad * 2 + 8:
            lines = cls._wrap_text_lines(text, font=font, max_inner_w=custom_w - pad * 2)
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

    def _get_text_bounds_orig(self, item: TextAnnotation) -> Tuple[int, int, int, int]:
        bx1, by1, bx2, by2, _ = self._compute_text_box_and_pos(
            item.x,
            item.y,
            item.text,
            item.font_size,
            custom_w=item.custom_w,
            custom_h=item.custom_h,
        )
        return int(round(bx1)), int(round(by1)), int(round(bx2)), int(round(by2))

    def _get_text_disp_bounds(self, item: TextAnnotation) -> Tuple[float, float, float, float]:
        ox1, oy1, ox2, oy2 = self._get_text_bounds_orig(item)
        return ox1 * self.scale, oy1 * self.scale, ox2 * self.scale, oy2 * self.scale

    def _find_clicked_text_index(self, ox: int, oy: int) -> int:
        for idx in range(len(self.texts) - 1, -1, -1):
            x1, y1, x2, y2 = self._get_text_bounds_orig(self.texts[idx])
            if x1 - 4 <= ox <= x2 + 4 and y1 - 4 <= oy <= y2 + 4:
                return idx
        return -1

    @staticmethod
    def _point_to_segment_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        vx = x2 - x1
        vy = y2 - y1
        wx = px - x1
        wy = py - y1
        seg_len_sq = vx * vx + vy * vy
        if seg_len_sq <= 1e-6:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, (wx * vx + wy * vy) / seg_len_sq))
        proj_x = x1 + t * vx
        proj_y = y1 + t * vy
        return math.hypot(px - proj_x, py - proj_y)

    def _find_clicked_arrow_index(self, ox: int, oy: int) -> int:
        threshold = max(8.0, 12.0 / max(0.1, self.scale))
        for idx in range(len(self.arrows) - 1, -1, -1):
            arr = self.arrows[idx]
            dist = self._point_to_segment_dist(ox, oy, arr.x1, arr.y1, arr.x2, arr.y2)
            if dist <= threshold:
                return idx
        return -1

    def _get_close_button_bounds(
            self, dx1: int, dy1: int, dx2: int, dy2: int
    ) -> Optional[Tuple[int, int, int, int]]:
        box_w = dx2 - dx1
        box_h = dy2 - dy1
        avail_h = box_h - self.CLOSE_V_PAD * 2
        avail_w = box_w - self.CLOSE_RIGHT_PAD * 2
        btn_size = min(self.CLOSE_BTN_MAX, avail_h, avail_w)
        if btn_size < self.CLOSE_BTN_MIN:
            return None

        bx2 = dx2 - self.CLOSE_RIGHT_PAD
        bx1 = bx2 - btn_size
        cy = (dy1 + dy2) // 2
        by1 = cy - btn_size // 2
        by2 = by1 + btn_size

        if bx1 <= dx1 + 4 or by1 < dy1 + self.CLOSE_V_PAD or by2 > dy2 - self.CLOSE_V_PAD:
            return None
        return bx1, by1, bx2, by2

    @staticmethod
    def _rects_overlap(
            a: Tuple[float, float, float, float],
            b: Tuple[float, float, float, float],
    ) -> bool:
        ax1, ay1, ax2, ay2 = a
        bx1, by1, bx2, by2 = b
        return not (ax2 <= bx1 or ax1 >= bx2 or ay2 <= by1 or ay1 >= by2)

    def _is_close_button_occluded_by_upper(
            self,
            idx: int,
            btn_bounds: Tuple[int, int, int, int],
            drawn_upper_btns: List[Tuple[int, int, int, int]],
    ) -> bool:
        bx1, by1, bx2, by2 = btn_bounds
        btn_box = (float(bx1), float(by1), float(bx2), float(by2))

        for upper_btn in drawn_upper_btns:
            ux1, uy1, ux2, uy2 = upper_btn
            if self._rects_overlap(btn_box, (float(ux1), float(uy1), float(ux2), float(uy2))):
                return True

        for upper_idx in range(idx + 1, len(self.rects)):
            udx1, udy1, udx2, udy2 = self._get_disp_rect_bounds(self.rects[upper_idx])
            if udx2 <= udx1 or udy2 <= udy1:
                continue
            if self.mask_shape in ("ellipse", "circle"):
                cx = (udx1 + udx2) / 2.0
                cy = (udy1 + udy2) / 2.0
                rx = max(1.0, (udx2 - udx1) / 2.0)
                ry = max(1.0, (udy2 - udy1) / 2.0)
                sample_pts = [
                    (bx1, by1),
                    (bx2, by1),
                    (bx1, by2),
                    (bx2, by2),
                    ((bx1 + bx2) / 2.0, (by1 + by2) / 2.0),
                ]
                if any(((px - cx) / rx) ** 2 + ((py - cy) / ry) ** 2 <= 1.0 for px, py in sample_pts):
                    return True
            else:
                if self._rects_overlap(btn_box, (float(udx1), float(udy1), float(udx2), float(udy2))):
                    return True

        return False

    def _find_clicked_close_button_index(self, cx: int, cy: int) -> int:
        for idx in range(len(self.rects) - 1, -1, -1):
            dx1, dy1, dx2, dy2 = self._get_disp_rect_bounds(self.rects[idx])
            btn_bounds = self._get_close_button_bounds(dx1, dy1, dx2, dy2)
            if btn_bounds is None:
                continue
            bx1, by1, bx2, by2 = btn_bounds
            if bx1 <= cx <= bx2 and by1 <= cy <= by2:
                return idx
        return -1

    def _find_clicked_rect_index(self, ox: int, oy: int) -> int:
        for idx in range(len(self.rects) - 1, -1, -1):
            x1, y1, x2, y2 = self.rects[idx]
            left, right = sorted((x1, x2))
            top, bottom = sorted((y1, y2))
            if self.mask_shape in ("ellipse", "circle"):
                cx = (left + right) / 2.0
                cy = (top + bottom) / 2.0
                rx = max(1.0, (right - left) / 2.0)
                ry = max(1.0, (bottom - top) / 2.0)
                if ((ox - cx) / rx) ** 2 + ((oy - cy) / ry) ** 2 <= 1.0:
                    return idx
            elif left <= ox <= right and top <= oy <= bottom:
                return idx
        return -1

    def _on_double_click(self, event: Any = None) -> None:
        if self._ocr_running or event is None:
            return
        ox, oy = self._to_orig_coords(event.x, event.y)
        t_idx = self._find_clicked_text_index(ox, oy)
        if t_idx == -1:
            return
        current = self.texts[t_idx]
        updated = simpledialog.askstring(
            "编辑文本",
            "修改文本内容：",
            initialvalue=current.text,
            parent=self.root,
        )
        if updated is None:
            return
        clean = updated.strip()
        self._push_undo()
        if not clean:
            self.texts.pop(t_idx)
            self.selected_text_idx = None
        else:
            current.text = clean
            self.selected_text_idx = t_idx
        self._render(force_image=True)

    def _on_mouse_move(self, event: Any = None) -> None:
        if (
                self._ocr_running
                or self.drag_start is not None
                or self.moving_rect_idx is not None
                or self.moving_box_idx is not None
                or self.moving_text_idx is not None
                or self.moving_arrow_idx is not None
                or self.resizing_box_idx is not None
                or self.resizing_text_idx is not None
                or self.resizing_text_edge_idx is not None
                or event is None
        ):
            return
        close_idx = self._find_clicked_close_button_index(event.x, event.y)
        new_hover = close_idx if close_idx != -1 else None
        if new_hover != self.hover_close_idx:
            self.hover_close_idx = new_hover
            self._redraw_overlays_only()
        if close_idx != -1:
            self.canvas.configure(cursor="hand2")
            return

        if self.selected_box_idx is not None and 0 <= self.selected_box_idx < len(self.boxes):
            b = self.boxes[self.selected_box_idx]
            dx1, dy1, dx2, dy2 = self._get_box_disp_bounds(b)
            corner = _find_corner_at_disp(event.x, event.y, self._rect_corners(dx1, dy1, dx2, dy2))
            if corner is not None:
                self.canvas.configure(cursor=self._corner_cursor(corner))
                return

        if self.selected_text_idx is not None and 0 <= self.selected_text_idx < len(self.texts):
            item = self.texts[self.selected_text_idx]
            dx1, dy1, dx2, dy2 = self._get_text_disp_bounds(item)
            corner = _find_corner_at_disp(
                event.x, event.y, self._rect_corners(dx1 - 3, dy1 - 3, dx2 + 3, dy2 + 3)
            )
            if corner is not None:
                self.canvas.configure(cursor=self._corner_cursor(corner))
                return
            edge = self._find_edge_at_disp(event.x, event.y, dx1, dy1, dx2, dy2)
            if edge is not None:
                self.canvas.configure(cursor=self._edge_cursor(edge))
                return

        ox, oy = self._to_orig_coords(event.x, event.y)
        if (
                self._find_clicked_text_index(ox, oy) != -1
                or self._find_clicked_arrow_index(ox, oy) != -1
                or self._find_clicked_box_index(ox, oy) != -1
        ):
            self.canvas.configure(cursor="fleur")
            return
        hit = self._find_clicked_rect_index(ox, oy)
        self.canvas.configure(cursor="fleur" if hit != -1 else "crosshair")

    def _on_mouse_down(self, event: Any = None) -> None:
        if self._ocr_running or event is None:
            return

        close_idx = self._find_clicked_close_button_index(event.x, event.y)
        if close_idx != -1:
            self.pressed_close_idx = close_idx
            self.drag_start = None
            self._clear_moving_state()
            self._clear_resizing_state()
            return

        self.pressed_close_idx = None

        # 优先检测已选中选框的四角手柄
        if self.selected_box_idx is not None and 0 <= self.selected_box_idx < len(self.boxes):
            b = self.boxes[self.selected_box_idx]
            dx1, dy1, dx2, dy2 = self._get_box_disp_bounds(b)
            corner = _find_corner_at_disp(event.x, event.y, self._rect_corners(dx1, dy1, dx2, dy2))
            if corner is not None:
                min_x, max_x = min(b.x1, b.x2), max(b.x1, b.x2)
                min_y, max_y = min(b.y1, b.y2), max(b.y1, b.y2)
                anchor_map = {
                    "nw": (max_x, max_y),
                    "ne": (min_x, max_y),
                    "se": (min_x, min_y),
                    "sw": (max_x, min_y),
                }
                self._clear_moving_state()
                self._clear_resizing_state()
                self.drag_start = None
                self.resizing_box_idx = self.selected_box_idx
                self.resizing_box_corner = corner
                self.resizing_box_anchor_orig = anchor_map[corner]
                self.resize_pushed_undo = False
                self._geom_dirty_during_drag = False
                return

        # 优先检测已选中文本的四角手柄与四条边
        if self.selected_text_idx is not None and 0 <= self.selected_text_idx < len(self.texts):
            item = self.texts[self.selected_text_idx]
            dx1, dy1, dx2, dy2 = self._get_text_disp_bounds(item)
            corner = _find_corner_at_disp(
                event.x, event.y, self._rect_corners(dx1 - 3, dy1 - 3, dx2 + 3, dy2 + 3)
            )
            if corner is not None:
                bx1, by1, bx2, by2 = self._get_text_bounds_orig(item)
                anchor_map = {
                    "nw": (bx2, by2),
                    "ne": (bx1, by2),
                    "se": (bx1, by1),
                    "sw": (bx2, by1),
                }
                self._clear_moving_state()
                self._clear_resizing_state()
                self.drag_start = None
                self.resizing_text_idx = self.selected_text_idx
                self.resizing_text_corner = corner
                self.resizing_text_anchor_orig = anchor_map[corner]
                self.resize_pushed_undo = False
                self._geom_dirty_during_drag = False
                return

            edge = self._find_edge_at_disp(event.x, event.y, dx1, dy1, dx2, dy2)
            if edge is not None:
                self._clear_moving_state()
                self._clear_resizing_state()
                self.drag_start = None
                self.resizing_text_edge_idx = self.selected_text_idx
                self.resizing_text_edge = edge
                self.resizing_text_edge_init_bounds_orig = self._get_text_bounds_orig(item)
                self.resize_pushed_undo = False
                self._geom_dirty_during_drag = False
                return

        ox, oy = self._to_orig_coords(event.x, event.y)

        text_idx = self._find_clicked_text_index(ox, oy)
        if text_idx != -1:
            self._clear_selection()
            self.selected_text_idx = text_idx
            self._clear_moving_state()
            self._clear_resizing_state()
            self.moving_text_idx = text_idx
            self.move_last_orig = (ox, oy)
            self.drag_start = None
            self._geom_dirty_during_drag = False
            self._redraw_overlays_only()
            return

        arrow_idx = self._find_clicked_arrow_index(ox, oy)
        if arrow_idx != -1:
            self._clear_selection()
            self.selected_arrow_idx = arrow_idx
            self._clear_moving_state()
            self._clear_resizing_state()
            self.moving_arrow_idx = arrow_idx
            self.move_last_orig = (ox, oy)
            self.drag_start = None
            self._geom_dirty_during_drag = False
            self._redraw_overlays_only()
            return

        box_idx = self._find_clicked_box_index(ox, oy)
        if box_idx != -1:
            self._clear_selection()
            self.selected_box_idx = box_idx
            self._clear_moving_state()
            self._clear_resizing_state()
            self.moving_box_idx = box_idx
            self.move_last_orig = (ox, oy)
            self.drag_start = None
            self._geom_dirty_during_drag = False
            self._redraw_overlays_only()
            return

        hit_idx = self._find_clicked_rect_index(ox, oy)
        if hit_idx != -1:
            self._clear_selection()
            self.selected_idx = hit_idx
            self._clear_moving_state()
            self._clear_resizing_state()
            self.moving_rect_idx = hit_idx
            self.move_last_orig = (ox, oy)
            self.drag_start = None
            self._geom_dirty_during_drag = False
            self._redraw_overlays_only()
            return

        self._clear_selection()
        self._clear_moving_state()
        self._clear_resizing_state()
        self._geom_dirty_during_drag = False

        if self.active_tool == "text":
            self.drag_start = None
            self._place_text_at(ox, oy)
            return

        self.drag_start = (event.x, event.y)
        self._clear_temp_shapes()

    def _on_mouse_drag(self, event: Any = None) -> None:
        if self._ocr_running or self.pressed_close_idx is not None or event is None:
            return

        # 缩放选框：拖动时仅更新叠加层与手柄，松开鼠标后再合成底图，避免快速拖动闪烁
        if (
                self.resizing_box_idx is not None
                and self.resizing_box_corner is not None
                and self.resizing_box_anchor_orig is not None
        ):
            idx = self.resizing_box_idx
            if 0 <= idx < len(self.boxes):
                cx_orig, cy_orig = self._to_orig_coords(event.x, event.y)
                ax, ay = self.resizing_box_anchor_orig
                corner = self.resizing_box_corner

                if corner == "nw":
                    nx1 = min(cx_orig, ax - MIN_BOX_SIZE_ORIG)
                    ny1 = min(cy_orig, ay - MIN_BOX_SIZE_ORIG)
                    nx2, ny2 = ax, ay
                elif corner == "ne":
                    nx1, ny1 = ax, min(cy_orig, ay - MIN_BOX_SIZE_ORIG)
                    nx2 = max(cx_orig, ax + MIN_BOX_SIZE_ORIG)
                    ny2 = ay
                elif corner == "se":
                    nx1, ny1 = ax, ay
                    nx2 = max(cx_orig, ax + MIN_BOX_SIZE_ORIG)
                    ny2 = max(cy_orig, ay + MIN_BOX_SIZE_ORIG)
                else:  # "sw"
                    nx1 = min(cx_orig, ax - MIN_BOX_SIZE_ORIG)
                    ny1 = ay
                    nx2 = ax
                    ny2 = max(cy_orig, ay + MIN_BOX_SIZE_ORIG)

                max_x1 = max(0, self.original_image.width - MIN_BOX_SIZE_ORIG)
                max_y1 = max(0, self.original_image.height - MIN_BOX_SIZE_ORIG)
                nx1 = max(0, min(max_x1, int(nx1)))
                ny1 = max(0, min(max_y1, int(ny1)))
                nx2 = max(nx1 + MIN_BOX_SIZE_ORIG, min(self.original_image.width, int(nx2)))
                ny2 = max(ny1 + MIN_BOX_SIZE_ORIG, min(self.original_image.height, int(ny2)))

                b = self.boxes[idx]
                if (b.x1, b.y1, b.x2, b.y2) != (nx1, ny1, nx2, ny2):
                    if not self.resize_pushed_undo:
                        self._push_undo()
                        self.resize_pushed_undo = True
                    b.x1, b.y1, b.x2, b.y2 = nx1, ny1, nx2, ny2
                    self._geom_dirty_during_drag = True
                    self._redraw_overlays_only()
            return

        # 拖动文本四角调宽高
        if (
                self.resizing_text_idx is not None
                and self.resizing_text_corner is not None
                and self.resizing_text_anchor_orig is not None
        ):
            idx = self.resizing_text_idx
            if 0 <= idx < len(self.texts):
                cx_orig, cy_orig = self._to_orig_coords(event.x, event.y)
                ax, ay = self.resizing_text_anchor_orig
                corner = self.resizing_text_corner

                if corner == "nw":
                    nx1 = min(cx_orig, ax - MIN_TEXT_BOX_W)
                    ny1 = min(cy_orig, ay - MIN_TEXT_BOX_H)
                    nx2, ny2 = ax, ay
                elif corner == "ne":
                    nx1, ny1 = ax, min(cy_orig, ay - MIN_TEXT_BOX_H)
                    nx2 = max(cx_orig, ax + MIN_TEXT_BOX_W)
                    ny2 = ay
                elif corner == "se":
                    nx1, ny1 = ax, ay
                    nx2 = max(cx_orig, ax + MIN_TEXT_BOX_W)
                    ny2 = max(cy_orig, ay + MIN_TEXT_BOX_H)
                else:  # "sw"
                    nx1 = min(cx_orig, ax - MIN_TEXT_BOX_W)
                    ny1 = ay
                    nx2 = ax
                    ny2 = max(cy_orig, ay + MIN_TEXT_BOX_H)

                max_x1 = max(0, self.original_image.width - MIN_TEXT_BOX_W)
                max_y1 = max(0, self.original_image.height - MIN_TEXT_BOX_H)
                nx1 = max(0, min(max_x1, int(nx1)))
                ny1 = max(0, min(max_y1, int(ny1)))
                nx2 = max(nx1 + MIN_TEXT_BOX_W, min(self.original_image.width, int(nx2)))
                ny2 = max(ny1 + MIN_TEXT_BOX_H, min(self.original_image.height, int(ny2)))

                new_w = max(MIN_TEXT_BOX_W, nx2 - nx1)
                new_h = max(MIN_TEXT_BOX_H, ny2 - ny1)
                item = self.texts[idx]
                if (item.x, item.y, item.custom_w, item.custom_h) != (nx1, ny1, new_w, new_h):
                    if not self.resize_pushed_undo:
                        self._push_undo()
                        self.resize_pushed_undo = True
                    item.x = nx1
                    item.y = ny1
                    item.custom_w = new_w
                    item.custom_h = new_h
                    self._geom_dirty_during_drag = True
                    self._render(force_image=True)
            return

        # 拖动文本四条边调节宽高
        if (
                self.resizing_text_edge_idx is not None
                and self.resizing_text_edge is not None
                and self.resizing_text_edge_init_bounds_orig is not None
        ):
            idx = self.resizing_text_edge_idx
            if 0 <= idx < len(self.texts):
                cx_orig, cy_orig = self._to_orig_coords(event.x, event.y)
                bx1, by1, bx2, by2 = self.resizing_text_edge_init_bounds_orig
                edge = self.resizing_text_edge

                if edge == "e":
                    nx1, ny1, nx2, ny2 = bx1, by1, max(bx1 + MIN_TEXT_BOX_W, cx_orig), by2
                elif edge == "w":
                    nx1, ny1, nx2, ny2 = min(bx2 - MIN_TEXT_BOX_W, cx_orig), by1, bx2, by2
                elif edge == "s":
                    nx1, ny1, nx2, ny2 = bx1, by1, bx2, max(by1 + MIN_TEXT_BOX_H, cy_orig)
                else:  # "n"
                    nx1, ny1, nx2, ny2 = bx1, min(by2 - MIN_TEXT_BOX_H, cy_orig), bx2, by2

                max_x1 = max(0, self.original_image.width - MIN_TEXT_BOX_W)
                max_y1 = max(0, self.original_image.height - MIN_TEXT_BOX_H)
                nx1 = max(0, min(max_x1, int(nx1)))
                ny1 = max(0, min(max_y1, int(ny1)))
                nx2 = max(nx1 + MIN_TEXT_BOX_W, min(self.original_image.width, int(nx2)))
                ny2 = max(ny1 + MIN_TEXT_BOX_H, min(self.original_image.height, int(ny2)))

                new_w = max(MIN_TEXT_BOX_W, nx2 - nx1)
                new_h = max(MIN_TEXT_BOX_H, ny2 - ny1)
                item = self.texts[idx]
                if (item.x, item.y, item.custom_w, item.custom_h) != (nx1, ny1, new_w, new_h):
                    if not self.resize_pushed_undo:
                        self._push_undo()
                        self.resize_pushed_undo = True
                    item.x = nx1
                    item.y = ny1
                    item.custom_w = new_w
                    item.custom_h = new_h
                    self._geom_dirty_during_drag = True
                    self._render(force_image=True)
            return

        # 移动选框：拖动时仅更新叠加层，松开鼠标后再合成底图
        if self.moving_box_idx is not None and self.move_last_orig is not None:
            idx = self.moving_box_idx
            if 0 <= idx < len(self.boxes):
                ox, oy = self._to_orig_coords(event.x, event.y)
                dx = ox - self.move_last_orig[0]
                dy = oy - self.move_last_orig[1]
                if dx != 0 or dy != 0:
                    if not self.move_pushed_undo:
                        self._push_undo()
                        self.move_pushed_undo = True
                    b = self.boxes[idx]
                    min_x = min(b.x1, b.x2)
                    max_x = max(b.x1, b.x2)
                    min_y = min(b.y1, b.y2)
                    max_y = max(b.y1, b.y2)
                    w = max_x - min_x
                    h = max_y - min_y
                    max_nx = max(0, self.original_image.width - w)
                    max_ny = max(0, self.original_image.height - h)
                    nx1 = max(0, min(max_nx, min_x + dx))
                    ny1 = max(0, min(max_ny, min_y + dy))
                    b.x1, b.y1, b.x2, b.y2 = nx1, ny1, nx1 + w, ny1 + h
                    self.move_last_orig = (ox, oy)
                    self._geom_dirty_during_drag = True
                    self._redraw_overlays_only()
            return

        if self.moving_arrow_idx is not None and self.move_last_orig is not None:
            idx = self.moving_arrow_idx
            if 0 <= idx < len(self.arrows):
                ox, oy = self._to_orig_coords(event.x, event.y)
                dx = ox - self.move_last_orig[0]
                dy = oy - self.move_last_orig[1]
                if dx != 0 or dy != 0:
                    if not self.move_pushed_undo:
                        self._push_undo()
                        self.move_pushed_undo = True
                    arr = self.arrows[idx]
                    arr.x1 = max(0, min(self.original_image.width, arr.x1 + dx))
                    arr.y1 = max(0, min(self.original_image.height, arr.y1 + dy))
                    arr.x2 = max(0, min(self.original_image.width, arr.x2 + dx))
                    arr.y2 = max(0, min(self.original_image.height, arr.y2 + dy))
                    self.move_last_orig = (ox, oy)
                    self._geom_dirty_during_drag = True
                    self._redraw_overlays_only()
            return

        # 移动文本区域
        if self.moving_text_idx is not None and self.move_last_orig is not None:
            idx = self.moving_text_idx
            if 0 <= idx < len(self.texts):
                ox, oy = self._to_orig_coords(event.x, event.y)
                dx = ox - self.move_last_orig[0]
                dy = oy - self.move_last_orig[1]
                if dx != 0 or dy != 0:
                    if not self.move_pushed_undo:
                        self._push_undo()
                        self.move_pushed_undo = True
                    item = self.texts[idx]
                    bx1, by1, bx2, by2 = self._get_text_bounds_orig(item)
                    bw = max(10, bx2 - bx1)
                    bh = max(10, by2 - by1)
                    max_x = max(0, self.original_image.width - bw)
                    max_y = max(0, self.original_image.height - bh)
                    item.x = max(0, min(max_x, item.x + dx))
                    item.y = max(0, min(max_y, item.y + dy))
                    self.move_last_orig = (ox, oy)
                    self._geom_dirty_during_drag = True
                    self._render(force_image=True)
            return

        if self.moving_rect_idx is not None and self.move_last_orig is not None:
            idx = self.moving_rect_idx
            if 0 <= idx < len(self.rects):
                ox, oy = self._to_orig_coords(event.x, event.y)
                dx = ox - self.move_last_orig[0]
                dy = oy - self.move_last_orig[1]
                if dx != 0 or dy != 0:
                    if not self.move_pushed_undo:
                        self._push_undo()
                        self.move_pushed_undo = True
                    x1, y1, x2, y2 = self.rects[idx]
                    w = x2 - x1
                    h = y2 - y1
                    max_nx = max(0, self.original_image.width - w)
                    max_ny = max(0, self.original_image.height - h)
                    nx1 = max(0, min(max_nx, x1 + dx))
                    ny1 = max(0, min(max_ny, y1 + dy))
                    self.rects[idx] = (nx1, ny1, nx1 + w, ny1 + h)
                    self.move_last_orig = (ox, oy)
                    self._geom_dirty_during_drag = True
                    self._redraw_overlays_only()
            return

        if not self.drag_start:
            return
        x0, y0 = self.drag_start
        x1 = max(0, min(self.disp_w, event.x))
        y1 = max(0, min(self.disp_h, event.y))

        if self.active_tool == "box":
            bx1, by1, bx2, by2 = (
                sorted((x0, x1))[0],
                sorted((y0, y1))[0],
                sorted((x0, x1))[1],
                sorted((y0, y1))[1],
            )
            if self.temp_box_id:
                self.canvas.coords(self.temp_box_id, bx1, by1, bx2, by2)
            else:
                self.temp_box_id = self.canvas.create_rectangle(
                    bx1, by1, bx2, by2, outline=self.SELECTED_BOX_COLOR, width=2, dash=(5, 3)
                )
            return

        if self.active_tool == "arrow":
            if self.temp_arrow_id:
                self.canvas.coords(self.temp_arrow_id, x0, y0, x1, y1)
            else:
                self.temp_arrow_id = self.canvas.create_line(
                    x0, y0, x1, y1, fill=self.SELECTED_BOX_COLOR, width=3, arrow=tk.LAST
                )
            return

        sx1, sy1, sx2, sy2 = _normalize_shape_rect(x0, y0, x1, y1, self.mask_shape)
        target_kind = "oval" if self.mask_shape in ("ellipse", "circle") else "rect"
        if self.temp_shape_id and self.temp_shape_kind == target_kind:
            self.canvas.coords(self.temp_shape_id, sx1, sy1, sx2, sy2)
            return

        if self.temp_shape_id:
            self.canvas.delete(self.temp_shape_id)
            self.temp_shape_id = None

        if target_kind == "oval":
            self.temp_shape_id = self.canvas.create_oval(
                sx1, sy1, sx2, sy2, outline=self.SELECTED_BOX_COLOR, width=2, dash=(5, 3)
            )
        else:
            self.temp_shape_id = self.canvas.create_rectangle(
                sx1, sy1, sx2, sy2, outline=self.SELECTED_BOX_COLOR, width=2, dash=(5, 3)
            )
        self.temp_shape_kind = target_kind

    def _on_mouse_up(self, event: Any = None) -> None:
        if self._ocr_running:
            return
        if self.pressed_close_idx is not None:
            close_idx = self.pressed_close_idx
            self.pressed_close_idx = None
            self.hover_close_idx = None
            if (
                    event is not None
                    and self._find_clicked_close_button_index(event.x, event.y) == close_idx
            ):
                if 0 <= close_idx < len(self.rects):
                    self._push_undo()
                    self.rects.pop(close_idx)
                    self.selected_idx = None
                    self._render(force_image=True)
            return

        if (
                self.resizing_box_idx is not None
                or self.resizing_text_idx is not None
                or self.resizing_text_edge_idx is not None
        ):
            dirty = self._geom_dirty_during_drag
            self._clear_resizing_state()
            self._geom_dirty_during_drag = False
            if dirty:
                self._render(force_image=True)
            return

        if (
                self.moving_box_idx is not None
                or self.moving_arrow_idx is not None
                or self.moving_text_idx is not None
                or self.moving_rect_idx is not None
        ):
            dirty = self._geom_dirty_during_drag
            self._clear_moving_state()
            self._geom_dirty_during_drag = False
            if dirty:
                self._render(force_image=True)
            return

        if not self.drag_start or event is None:
            return
        x0, y0 = self.drag_start
        x1 = max(0, min(self.disp_w, event.x))
        y1 = max(0, min(self.disp_h, event.y))
        self.drag_start = None
        self._clear_temp_shapes()

        ox1, oy1 = self._to_orig_coords(x0, y0)
        ox2, oy2 = self._to_orig_coords(x1, y1)

        if self.active_tool == "box":
            left, right = sorted((ox1, ox2))
            top, bottom = sorted((oy1, oy2))
            if right - left >= 5 and bottom - top >= 5:
                box_color = (
                    self.mask_color_var.get()
                    if self.mask_color_var.get() != DEFAULT_MASK_COLOR
                    else "#EF4444"
                )
                base_w = max(
                    2,
                    min(8, int(round(max(self.original_image.width, self.original_image.height) * 0.003))),
                )
                self._push_undo()
                self.boxes.append(
                    BoxAnnotation(
                        x1=left,
                        y1=top,
                        x2=right,
                        y2=bottom,
                        color=box_color,
                        width=base_w,
                    )
                )
                self._clear_selection()
                self.selected_box_idx = len(self.boxes) - 1
                self._render(force_image=True)
            return

        if self.active_tool == "arrow":
            if math.hypot(ox2 - ox1, oy2 - oy1) >= 8:
                arrow_color = (
                    self.mask_color_var.get()
                    if self.mask_color_var.get() != DEFAULT_MASK_COLOR
                    else "#EF4444"
                )
                base_w = max(
                    3,
                    min(10, int(round(max(self.original_image.width, self.original_image.height) * 0.004))),
                )
                self._push_undo()
                self.arrows.append(
                    ArrowAnnotation(
                        x1=ox1,
                        y1=oy1,
                        x2=ox2,
                        y2=oy2,
                        color=arrow_color,
                        width=base_w,
                    )
                )
                self._clear_selection()
                self.selected_arrow_idx = len(self.arrows) - 1
                self._render(force_image=True)
            return

        left, top, right, bottom = _normalize_shape_rect(ox1, oy1, ox2, oy2, self.mask_shape)
        if right - left >= 5 and bottom - top >= 5:
            self._push_undo()
            self.rects.append((left, top, right, bottom))
            self._clear_selection()
            self.selected_idx = len(self.rects) - 1
            self._render(force_image=True)

    def _draw_text_annotations_on_image(
            self,
            image: Image.Image,
            annotations: List[TextAnnotation],
            coord_scale: float = 1.0,
    ) -> Image.Image:
        if not annotations:
            return image
        out = image.copy()
        draw = ImageDraw.Draw(out)
        for item in annotations:
            fsize = max(10, int(round(item.font_size * coord_scale)))
            font = _load_font_cached(fsize, bold=True)
            cw = item.custom_w * coord_scale if item.custom_w is not None else None
            ch = item.custom_h * coord_scale if item.custom_h is not None else None
            bx1, by1, bx2, by2, line_items = self._compute_text_box_and_pos(
                item.x * coord_scale,
                item.y * coord_scale,
                item.text,
                fsize,
                custom_w=cw,
                custom_h=ch,
            )
            pad = self._text_padding(fsize)
            draw.rounded_rectangle(
                [bx1, by1, bx2, by2],
                radius=max(6, int(round(pad * 0.75))),
                fill="#FFFFFF",
                outline=item.color,
                width=max(1, int(round(1.5 * coord_scale)) if coord_scale else 1),
            )
            for ln, lx, ly, _ in line_items:
                if ln:
                    draw.text((lx, ly), ln, fill=item.color, font=font)
        return out

    def _get_processed_original(self) -> Image.Image:
        masked = _apply_shaped_masks(
            self.original_image,
            self.rects,
            mode=self.mode_var.get(),
            color_hex=self.mask_color_var.get(),
            shape=self.mask_shape,
        )
        with_boxes = _draw_boxes_on_image(masked, self.boxes, coord_scale=1.0)
        with_arrows = _draw_arrows_on_image(with_boxes, self.arrows, coord_scale=1.0)
        return self._draw_text_annotations_on_image(with_arrows, self.texts, coord_scale=1.0)

    def _get_display_image(self, force_image: bool = False) -> Tuple[Image.Image, bool]:
        box_key = tuple(b.as_key() for b in self.boxes)
        text_key = tuple(t.as_key() for t in self.texts)
        arrow_key = tuple(a.as_key() for a in self.arrows)
        cache_key = (
            self.mask_shape,
            self.mode_var.get(),
            self.mask_color_var.get(),
            tuple(self.rects),
            box_key,
            text_key,
            arrow_key,
            self.disp_w,
            self.disp_h,
        )
        if not force_image and cache_key == self._rendered_img_cache_key and self._cached_display_pil is not None:
            return self._cached_display_pil, False

        if not self.rects:
            masked = self._base_disp_image
        else:
            disp_rects: List[Rect] = [self._get_disp_rect_bounds(rect) for rect in self.rects]
            masked = _apply_shaped_masks(
                self._base_disp_image,
                disp_rects,
                mode=self.mode_var.get(),
                color_hex=self.mask_color_var.get(),
                shape=self.mask_shape,
            )

        with_boxes = _draw_boxes_on_image(masked, self.boxes, coord_scale=self.scale)
        with_arrows = _draw_arrows_on_image(with_boxes, self.arrows, coord_scale=self.scale)
        result = self._draw_text_annotations_on_image(with_arrows, self.texts, coord_scale=self.scale)
        self._rendered_img_cache_key = cache_key
        self._cached_display_pil = result
        return result, True

    def _draw_close_button(self, bx1: int, by1: int, bx2: int, by2: int, hover: bool = False) -> None:
        size = min(bx2 - bx1, by2 - by1)
        if size < self.CLOSE_BTN_MIN:
            return
        icon = _render_close_icon_cached(size=size, hover=hover)
        self._close_icons.append(icon)
        self.canvas.create_image(bx1, by1, anchor=tk.NW, image=icon, tags="mask_overlay")

    def _draw_corner_handles(self, dx1: float, dy1: float, dx2: float, dy2: float) -> None:
        corners = self._rect_corners(dx1, dy1, dx2, dy2)
        for hx, hy in corners.values():
            self.canvas.create_rectangle(
                hx - HANDLE_HALF_SIZE,
                hy - HANDLE_HALF_SIZE,
                hx + HANDLE_HALF_SIZE,
                hy + HANDLE_HALF_SIZE,
                fill="#FFFFFF",
                outline=self.SELECTED_BOX_COLOR,
                width=2,
                tags="mask_overlay",
            )

    def _redraw_overlays_only(self) -> None:
        self.canvas.delete("mask_overlay")
        self._close_icons.clear()

        # 打码区域默认无外部线框，仅保留未被上层遮挡且可点击删除的叉号徽标
        drawn_upper_btns: List[Tuple[int, int, int, int]] = []
        for idx in range(len(self.rects) - 1, -1, -1):
            rect = self.rects[idx]
            dx1, dy1, dx2, dy2 = self._get_disp_rect_bounds(rect)
            btn_bounds = self._get_close_button_bounds(dx1, dy1, dx2, dy2)
            if btn_bounds is None:
                continue
            if self._is_close_button_occluded_by_upper(idx, btn_bounds, drawn_upper_btns):
                continue
            self._draw_close_button(*btn_bounds, hover=(idx == self.hover_close_idx))
            drawn_upper_btns.append(btn_bounds)

        if self.selected_box_idx is not None and 0 <= self.selected_box_idx < len(self.boxes):
            b = self.boxes[self.selected_box_idx]
            dx1, dy1, dx2, dy2 = self._get_box_disp_bounds(b)
            self.canvas.create_rectangle(
                dx1 - 2, dy1 - 2, dx2 + 2, dy2 + 2,
                outline=self.SELECTED_BOX_COLOR, width=2, dash=(4, 2), tags="mask_overlay"
            )
            self._draw_corner_handles(dx1, dy1, dx2, dy2)

        if self.selected_text_idx is not None and 0 <= self.selected_text_idx < len(self.texts):
            item = self.texts[self.selected_text_idx]
            dx1, dy1, dx2, dy2 = self._get_text_disp_bounds(item)
            self.canvas.create_rectangle(
                dx1 - 3, dy1 - 3, dx2 + 3, dy2 + 3,
                outline=self.SELECTED_BOX_COLOR, width=2, tags="mask_overlay"
            )
            self._draw_corner_handles(dx1 - 3, dy1 - 3, dx2 + 3, dy2 + 3)

        if self.selected_arrow_idx is not None and 0 <= self.selected_arrow_idx < len(self.arrows):
            arr = self.arrows[self.selected_arrow_idx]
            dx1 = int(round(arr.x1 * self.scale))
            dy1 = int(round(arr.y1 * self.scale))
            dx2 = int(round(arr.x2 * self.scale))
            dy2 = int(round(arr.y2 * self.scale))
            self.canvas.create_oval(
                dx1 - 4, dy1 - 4, dx1 + 4, dy1 + 4,
                outline=self.SELECTED_BOX_COLOR, fill="#FFFFFF", width=2, tags="mask_overlay"
            )
            self.canvas.create_oval(
                dx2 - 4, dy2 - 4, dx2 + 4, dy2 + 4,
                outline=self.SELECTED_BOX_COLOR, fill="#FFFFFF", width=2, tags="mask_overlay"
            )

    def _render(self, force_image: bool = False) -> None:
        total_items = len(self.rects) + len(self.boxes) + len(self.texts) + len(self.arrows)
        self.count_badge.set_text(f"已打码 {total_items} 处")

        display_img, rebuilt = self._get_display_image(force_image=force_image)

        if rebuilt or self.tk_img is None:
            self.tk_img = ImageTk.PhotoImage(display_img)
            self.canvas.delete("base_img")
            self.canvas.create_image(0, 0, anchor=tk.NW, image=self.tk_img, tags="base_img")
            self.canvas.tag_lower("base_img")

        self._center_canvas_in_wrap()
        self._redraw_overlays_only()

    def _copy_and_close(self) -> None:
        if self._ocr_running:
            return
        final_img = self._get_processed_original()
        try:
            ok = set_image_to_clipboard(final_img)
        except RuntimeError as exc:
            messagebox.showerror("复制失败", str(exc))
            return
        if not ok:
            messagebox.showerror("复制失败", "无法生成有效的剪贴板图像数据。")
            return
        messagebox.showinfo("已完成", "打码后的图片已复制到剪贴板，去聊天框按 Ctrl+V 即可发送。")
        self.root.destroy()
