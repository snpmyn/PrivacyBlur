import math
import os
import tkinter as tk
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional, Tuple, Union

from PIL import Image, ImageDraw, ImageFont, ImageTk

from ui.theme import DEFAULT_THEME, RgbaColor, hex_to_rgba

FontType = Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]


def _get_windows_fonts_dir() -> Path:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or "C:/Windows"
    return Path(windir) / "Fonts"


@lru_cache(maxsize=32)
def load_font_cached(size: int, bold: bool = False) -> FontType:
    safe_size = max(8, int(size))
    fonts_dir = _get_windows_fonts_dir()
    font_files = (
        ("msyhbd.ttc", "simhei.ttf", "msyh.ttc", "simsun.ttc", "arialbd.ttf", "arial.ttf")
        if bold
        else ("msyh.ttc", "simhei.ttf", "simsun.ttc", "arial.ttf")
    )
    for name in font_files:
        candidate = fonts_dir / name
        if not candidate.exists():
            continue
        try:
            return ImageFont.truetype(str(candidate), size=safe_size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=safe_size)
    except TypeError:
        return ImageFont.load_default()


def _draw_round_caps_line(
        draw: ImageDraw.ImageDraw,
        p1: Tuple[float, float],
        p2: Tuple[float, float],
        fill: RgbaColor,
        width: float,
) -> None:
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
        for sx, sy, a1, a2 in (
                (left, top, 180, 270),
                (right - rad * 2, top, 270, 360),
                (right - rad * 2, bottom - rad * 2, 0, 90),
                (left, bottom - rad * 2, 90, 180),
        ):
            draw.arc([sx, sy, sx + rad * 2, sy + rad * 2], start=a1, end=a2, fill=fg_color,
                     width=max(1, int(round(corner_stroke))))

        _draw_round_caps_line(draw, (left, top + arm), (left, top + rad), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (left + rad, top), (left + arm, top), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (right - arm, top), (right - rad, top), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (right, top + rad), (right, top + arm), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (right, bottom - arm), (right, bottom - rad), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (right - rad, bottom), (right - arm, bottom), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (left + arm, bottom), (left + rad, bottom), fg_color, corner_stroke)
        _draw_round_caps_line(draw, (left, bottom - rad), (left, bottom - arm), fg_color, corner_stroke)

    elif glyph == "text":
        stroke_main = max(2.2, 2.2 * scale)
        stroke_sub = max(1.4, 1.35 * scale)
        top_y = 3.2 * scale
        bot_y = w_hi - 3.4 * scale
        left_x = 3.2 * scale
        right_x = w_hi - 3.2 * scale
        mid_x = w_hi / 2.0

        _draw_round_caps_line(draw, (left_x, top_y), (right_x, top_y), fg_color, stroke_main)
        _draw_round_caps_line(draw, (left_x, top_y), (left_x, top_y + 1.5 * scale), fg_color, stroke_sub)
        _draw_round_caps_line(draw, (right_x, top_y), (right_x, top_y + 1.5 * scale), fg_color, stroke_sub)
        _draw_round_caps_line(draw, (mid_x, top_y), (mid_x, bot_y), fg_color, stroke_main)
        _draw_round_caps_line(draw, (mid_x - 2.2 * scale, bot_y), (mid_x + 2.2 * scale, bot_y), fg_color, stroke_sub)

    elif glyph == "arrow":
        arrow_color: RgbaColor = (255, 255, 255, 255)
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
        _draw_round_caps_line(draw, (start_x, start_y), (back_x, back_y), arrow_color, shaft_w)

        draw.polygon([(end_x, end_y), (hx1, hy1), (hx2, hy2)], fill=arrow_color)
        cap_r = shaft_w * 0.42
        for px, py in ((end_x, end_y), (hx1, hy1), (hx2, hy2)):
            draw.ellipse([px - cap_r, py - cap_r, px + cap_r, py + cap_r], fill=arrow_color)

    return img.resize((s, s), Image.Resampling.LANCZOS)


def _draw_shape_token(
        draw: ImageDraw.ImageDraw,
        box: Tuple[float, float, float, float],
        shape: str,
        fill_color: Optional[RgbaColor],
        outline_color: RgbaColor,
        stroke_w: int,
) -> None:
    x1, y1, x2, y2 = box
    w = x2 - x1
    h = y2 - y1
    if shape == "circle":
        side = min(w, h)
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        r = side / 2.0
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill_color, outline=outline_color, width=stroke_w)
    elif shape == "ellipse":
        draw.ellipse([x1, y1 + h * 0.14, x2, y2 - h * 0.14], fill=fill_color, outline=outline_color, width=stroke_w)
    elif shape == "round_rect":
        rad = max(2.0, min(w, h) * 0.28)
        draw.rounded_rectangle([x1, y1, x2, y2], radius=rad, fill=fill_color, outline=outline_color, width=stroke_w)
    else:
        draw.rectangle([x1, y1, x2, y2], fill=fill_color, outline=outline_color, width=stroke_w)


def measure_pill_content_width(
        text: str,
        font_size: int,
        bold: bool = False,
        padding_x: int = 10,
        has_swatch: bool = False,
        min_width: int = 36,
) -> int:
    font = load_font_cached(max(8, int(font_size)), bold=bold)
    scratch = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    draw = ImageDraw.Draw(scratch)
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = max(0, int(math.ceil(bbox[2] - bbox[0])))
    extra_w = (13 + 6) if has_swatch else 0
    return max(min_width, padding_x * 2 + extra_w + text_w)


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
        swatch_color: Optional[RgbaColor] = None,
        shape_name: str = "rect",
        padding_x: int = 10,
        is_active: bool = False,
        scale: int = 2,
) -> Image.Image:
    w_hi, h_hi, r_hi = width * scale, height * scale, radius * scale
    img = Image.new("RGBA", (w_hi, h_hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    eff_border_w = border_width + (1 if is_active else 0)
    outline_w = max(1, int(round(eff_border_w * scale))) if border_color else 0
    draw.rounded_rectangle(
        [0, 0, w_hi - 1, h_hi - 1],
        radius=r_hi,
        fill=bg_color,
        outline=border_color,
        width=outline_w,
    )

    if is_active:
        inset = max(3, int(round(3.5 * scale)))
        inner_r = max(1, r_hi - inset)
        draw.rounded_rectangle(
            [inset, inset, w_hi - 1 - inset, h_hi - 1 - inset],
            radius=inner_r,
            outline=(255, 255, 255, 195),
            width=max(1, int(round(1.4 * scale))),
        )

    if icon_name:
        glyph_img = _render_tool_glyph_cached(glyph=icon_name, size=icon_size, fg_color=text_color)
        glyph_hi = glyph_img.resize((icon_size * scale, icon_size * scale), Image.Resampling.LANCZOS)
        gx = (w_hi - glyph_hi.width) // 2
        gy = (h_hi - glyph_hi.height) // 2
        img.alpha_composite(glyph_hi, (gx, gy))
    else:
        font = load_font_cached(font_size * scale, bold=bold)
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]

        if swatch_color is not None:
            token_w = 13 * scale
            token_h = 12 * scale
            gap = 6 * scale
            content_w = token_w + gap + tw
            pad_hi = padding_x * scale
            start_x = max(pad_hi, (w_hi - content_w) / 2.0)
            sy1 = (h_hi - token_h) / 2.0
            _draw_shape_token(
                draw=draw,
                box=(start_x, sy1, start_x + token_w, sy1 + token_h),
                shape=shape_name,
                fill_color=swatch_color,
                outline_color=(30, 41, 59, 150),
                stroke_w=max(1, scale),
            )
            tx = start_x + token_w + gap - bbox[0]
            ty = (h_hi - th) / 2.0 - bbox[1]
        else:
            tx = (w_hi - tw) / 2.0 - bbox[0]
            ty = (h_hi - th) / 2.0 - bbox[1]

        draw.text((tx, ty), text, fill=text_color, font=font)

    return img.resize((width, height), Image.Resampling.LANCZOS)


@lru_cache(maxsize=32)
def render_rounded_card_cached(
        width: int,
        height: int,
        radius: int,
        bg_color: RgbaColor,
        border_color: Optional[RgbaColor],
        scale: int = 2,
) -> ImageTk.PhotoImage:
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
def render_toolbar_divider_cached(
        height: int = 32,
        stroke_w: int = 2,
        color: RgbaColor = DEFAULT_THEME.divider_rgba,
        scale: int = 4,
) -> ImageTk.PhotoImage:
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


@lru_cache(maxsize=32)
def render_close_icon_cached(size: int, hover: bool = False, scale: int = 2) -> ImageTk.PhotoImage:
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


class ToolbarDivider(tk.Label):
    def __init__(self, parent: tk.Misc, bg_color: str, height: int = 32,
                 color: RgbaColor = DEFAULT_THEME.divider_rgba) -> None:
        super().__init__(parent, bg=bg_color, bd=0, highlightthickness=0)
        self._photo = render_toolbar_divider_cached(height=height, color=color)
        self.configure(image=self._photo)


class RoundedPillButton(tk.Label):
    def __init__(
            self,
            master: tk.Misc,
            text: str,
            command: Callable[[], None],
            width: int = 96,
            height: int = 34,
            radius: int = 17,
            bg_hex: str = "#FFFDF9",
            hover_hex: str = "#FFF3D6",
            active_hex: Optional[str] = None,
            fg_hex: str = "#3B2F2F",
            active_fg_hex: Optional[str] = None,
            border_hex: Optional[str] = "#E6CFA8",
            border_width: int = 1,
            font_size: int = 13,
            bold: bool = False,
            parent_bg: str = "#FAF4EC",
            icon_name: Optional[str] = None,
            icon_size: int = 17,
            swatch_hex: Optional[str] = None,
            shape_name: str = "rect",
            padding_x: int = 10,
            auto_width: bool = False,
            min_width: int = 36,
    ) -> None:
        super().__init__(master, bg=parent_bg, cursor="hand2", bd=0, highlightthickness=0)
        self.text = text
        self.command = command
        self.padding_x = max(4, int(padding_x))
        self.auto_width = bool(auto_width)
        self.min_width = max(16, int(min_width))
        self.radius = radius
        self.bg_rgba = hex_to_rgba(bg_hex)
        self.hover_rgba = hex_to_rgba(hover_hex)
        self.active_rgba = hex_to_rgba(active_hex) if active_hex else None
        self.fg_rgba = hex_to_rgba(fg_hex)
        self.active_fg_rgba = hex_to_rgba(active_fg_hex) if active_fg_hex else self.fg_rgba
        self.border_rgba = hex_to_rgba(border_hex) if border_hex else None
        self.border_width = max(1, int(border_width))
        self.font_size = font_size
        self.bold = bold
        self.icon_name = icon_name
        self.icon_size = icon_size
        self.swatch_rgba: Optional[RgbaColor] = hex_to_rgba(swatch_hex) if swatch_hex else None
        self.shape_name = shape_name
        self.height = height
        self.width = self._compute_target_width(width)

        self._is_hovered = False
        self._is_active = False
        self._is_disabled = False
        self._photo: Optional[ImageTk.PhotoImage] = None

        self._refresh_photo()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def _compute_target_width(self, fallback_width: int) -> int:
        if not self.auto_width or self.icon_name:
            return fallback_width
        return measure_pill_content_width(
            text=self.text,
            font_size=self.font_size,
            bold=self.bold,
            padding_x=self.padding_x,
            has_swatch=(self.swatch_rgba is not None),
            min_width=self.min_width,
        )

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
        if self.text == text and not self.auto_width:
            return
        self.text = text
        self.width = self._compute_target_width(self.width)
        self._refresh_photo()

    def set_style_preview(self, text: str, shape_name: str, swatch_hex: Optional[str]) -> None:
        new_rgba = hex_to_rgba(swatch_hex) if swatch_hex else None
        changed = (self.text != text) or (self.shape_name != shape_name) or (self.swatch_rgba != new_rgba)
        if not changed and not self.auto_width:
            return
        self.text = text
        self.shape_name = shape_name
        self.swatch_rgba = new_rgba
        self.width = self._compute_target_width(self.width)
        self._refresh_photo()

    def set_palette(
            self,
            bg_hex: str,
            hover_hex: str,
            fg_hex: str,
            border_hex: Optional[str] = None,
    ) -> None:
        self.bg_rgba = hex_to_rgba(bg_hex)
        self.hover_rgba = hex_to_rgba(hover_hex)
        self.fg_rgba = hex_to_rgba(fg_hex)
        self.border_rgba = hex_to_rgba(border_hex) if border_hex else None
        self._refresh_photo()

    def _refresh_photo(self) -> None:
        if self._is_active and self.active_rgba is not None:
            bg = self.active_rgba
            fg = self.active_fg_rgba
            border = self.border_rgba if self.border_rgba is not None else (255, 255, 255, 230)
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
            swatch_color=self.swatch_rgba,
            shape_name=self.shape_name,
            padding_x=self.padding_x,
            is_active=self._is_active,
        )
        photo = ImageTk.PhotoImage(rgba_img)
        self._photo = photo
        self.configure(image=photo)

    def _on_enter(self, _event: Any = None) -> None:
        if not self._is_disabled:
            self._is_hovered = True
            self._refresh_photo()

    def _on_leave(self, _event: Any = None) -> None:
        self._is_hovered = False
        self._refresh_photo()

    def _on_click(self, _event: Any = None) -> None:
        if not self._is_disabled:
            self.command()
