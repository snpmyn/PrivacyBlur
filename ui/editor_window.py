import json
import threading
import tkinter as tk
from functools import lru_cache, partial
from pathlib import Path
from tkinter import messagebox
from typing import Any, Callable, List, Optional, Tuple, Union

from PIL import Image, ImageDraw, ImageFont, ImageTk

from core.clipboard_win import set_image_to_clipboard
from core.image_processor import apply_privacy_masks
from core.ocr_detector import PrivacyDetector
from core.screen_capture import capture_screen_region

Rect = Tuple[int, int, int, int]
BoxWithLabel = Tuple[int, int, int, int, str]
FontType = Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
RgbaColor = Tuple[int, int, int, int]

_PREFS_PATH = Path.home() / ".privacy_masker_prefs.json"


def _load_auto_ocr_pref(default: bool = False) -> bool:
    try:
        if not _PREFS_PATH.exists():
            return default
        data = json.loads(_PREFS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("auto_ocr"), bool):
            return data["auto_ocr"]
    except (OSError, ValueError, TypeError):
        pass
    return default


def _save_auto_ocr_pref(auto_ocr: bool) -> None:
    try:
        payload = {"auto_ocr": bool(auto_ocr)}
        _PREFS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


@lru_cache(maxsize=16)
def _load_font_cached(size: int, bold: bool = False) -> FontType:
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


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
        scale: int = 2,
) -> Image.Image:
    """超采样绘制抗锯齿圆角胶囊底图（缓存 RGBA 图）"""
    w_hi, h_hi, r_hi = width * scale, height * scale, radius * scale
    img = Image.new("RGBA", (w_hi, h_hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle(
        [0, 0, w_hi - 1, h_hi - 1],
        radius=r_hi,
        fill=bg_color,
        outline=border_color,
        width=max(1, scale) if border_color else 0,
    )

    font = _load_font_cached(font_size * scale, bold=bold)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (w_hi - tw) // 2 - bbox[0]
    ty = (h_hi - th) // 2 - bbox[1]
    draw.text((tx, ty), text, fill=text_color, font=font)

    return img.resize((width, height), Image.Resampling.LANCZOS)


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

    pad = max(3, int(size * 0.28)) * scale
    stroke_w = max(2, int(round(size * 0.12)) * scale)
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
    """圆角胶囊按钮组件"""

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
            font_size: int = 13,
            bold: bool = False,
            parent_bg: str = "#F5F7FA",
    ) -> None:
        super().__init__(master, bg=parent_bg, cursor="hand2", bd=0, highlightthickness=0)
        self.text = text
        self.command = command
        self.width = width
        self.height = height
        self.radius = radius
        self.bg_rgba = self._hex_to_rgba(bg_hex)
        self.hover_rgba = self._hex_to_rgba(hover_hex)
        self.active_rgba = self._hex_to_rgba(active_hex) if active_hex else None
        self.fg_rgba = self._hex_to_rgba(fg_hex)
        self.active_fg_rgba = self._hex_to_rgba(active_fg_hex) if active_fg_hex else self.fg_rgba
        self.border_rgba = self._hex_to_rgba(border_hex) if border_hex else None
        self.font_size = font_size
        self.bold = bold

        self._is_hovered = False
        self._is_active = False
        self._is_disabled = False
        self._photo: Optional[ImageTk.PhotoImage] = None

        self._refresh_photo()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    @staticmethod
    def _hex_to_rgba(hex_str: str) -> RgbaColor:
        h = hex_str.lstrip("#")
        return int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255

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
        self.bg_rgba = self._hex_to_rgba(bg_hex)
        self.hover_rgba = self._hex_to_rgba(hover_hex)
        self.fg_rgba = self._hex_to_rgba(fg_hex)
        self.border_rgba = self._hex_to_rgba(border_hex) if border_hex else None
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

        self.scale: float = 1.0
        self.disp_w: int = 1
        self.disp_h: int = 1
        self._base_disp_image: Image.Image = self.original_image
        self._rendered_img_cache_key: Optional[Tuple[str, Tuple[Rect, ...], int, int]] = None
        self._cached_display_pil: Optional[Image.Image] = None

        self.rects: List[Rect] = []
        self.undo_stack: List[List[Rect]] = []
        self.selected_idx: Optional[int] = None

        self.mode_var = tk.StringVar(value="solid")
        self.show_boxes_var = tk.BooleanVar(value=True)
        self.auto_ocr_enabled = _load_auto_ocr_pref(default=False)

        self.drag_start: Optional[Tuple[int, int]] = None
        self.moving_rect_idx: Optional[int] = None
        self.move_last_orig: Optional[Tuple[int, int]] = None
        self.move_pushed_undo: bool = False
        self.pressed_close_idx: Optional[int] = None
        self.hover_close_idx: Optional[int] = None
        self.temp_rect_id: Optional[int] = None
        self.tk_img: Optional[ImageTk.PhotoImage] = None
        self._close_icons: List[ImageTk.PhotoImage] = []
        self.mode_buttons: dict[str, RoundedPillButton] = {}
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
        self._sync_mode_buttons()
        self._sync_auto_ocr_button()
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
        avail_w = max(200, self.canvas_wrap.winfo_width() - 8)
        avail_h = max(160, self.canvas_wrap.winfo_height() - 8)
        old_w, old_h = self.disp_w, self.disp_h
        self._recompute_display_geometry(avail_w=avail_w, avail_h=avail_h)
        if (self.disp_w, self.disp_h) != (old_w, old_h):
            self._render(force_image=True)

    def _recompute_display_geometry(self, avail_w: int, avail_h: int) -> None:
        img_w = max(1, self.original_image.width)
        img_h = max(1, self.original_image.height)
        scale_w = avail_w / img_w
        scale_h = avail_h / img_h
        # 小图适度放大（最高 1.5 倍）避免过小，大图不超过 1.0 倍避免过度放大失真
        self.scale = max(0.05, min(1.5 if img_w < 480 and img_h < 320 else 1.0, scale_w, scale_h))

        self.disp_w = max(1, int(round(img_w * self.scale)))
        self.disp_h = max(1, int(round(img_h * self.scale)))

        resample = Image.Resampling.BICUBIC if self.scale > 1.0 else Image.Resampling.BILINEAR
        self._base_disp_image = self.original_image.resize((self.disp_w, self.disp_h), resample)
        self._rendered_img_cache_key = None
        self._cached_display_pil = None

        self.canvas.configure(width=self.disp_w, height=self.disp_h)
        self.canvas.place(relx=0.5, rely=0.5, anchor=tk.CENTER, width=self.disp_w, height=self.disp_h)

    def _build_ui(self) -> None:
        toolbar_wrap = tk.Frame(self.root, bg=self.BG_APP, padx=16, pady=12)
        toolbar_wrap.pack(fill=tk.X)

        toolbar = tk.Frame(
            toolbar_wrap,
            bg=self.BG_CARD,
            padx=14,
            pady=10,
            highlightthickness=1,
            highlightbackground="#E2E8F0",
        )
        toolbar.pack(fill=tk.X)

        tk.Label(
            toolbar,
            text="打码方式",
            bg=self.BG_CARD,
            fg=self.TEXT_MUTED,
            font=("Microsoft YaHei", 10, "bold"),
        ).pack(side=tk.LEFT, padx=(2, 10))

        modes = [
            ("纯色块", "solid", 76),
            ("马赛克", "mosaic", 76),
            ("高斯模糊", "blur", 88),
        ]
        for label, val, w in modes:
            btn = RoundedPillButton(
                toolbar,
                text=label,
                command=lambda m=val: self._set_mode(m),
                width=w,
                height=32,
                radius=16,
                bg_hex="#F8FAFC",
                hover_hex="#E2E8F0",
                active_hex=self.ACCENT,
                fg_hex=self.TEXT_PRIMARY,
                active_fg_hex="#FFFFFF",
                border_hex="#E2E8F0",
                font_size=12,
                bold=True,
                parent_bg=self.BG_CARD,
            )
            btn.pack(side=tk.LEFT, padx=3)
            self.mode_buttons[val] = btn
            self._locked_buttons.append(btn)

        tk.Frame(toolbar, bg="#E2E8F0", width=1, height=22).pack(side=tk.LEFT, padx=10)

        self.ocr_btn = RoundedPillButton(
            toolbar,
            text="一键 OCR 打码",
            command=self._on_manual_ocr_click,
            width=114,
            height=32,
            radius=16,
            bg_hex="#EFF6FF",
            hover_hex="#DBEAFE",
            active_hex=self.ACCENT,
            fg_hex=self.ACCENT,
            active_fg_hex="#FFFFFF",
            border_hex="#BFDBFE",
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.ocr_btn.pack(side=tk.LEFT, padx=3)

        self.auto_ocr_btn = RoundedPillButton(
            toolbar,
            text="自动 OCR：关",
            command=self._toggle_auto_ocr,
            width=106,
            height=32,
            radius=16,
            bg_hex="#F8FAFC",
            hover_hex="#E2E8F0",
            fg_hex=self.TEXT_MUTED,
            border_hex="#CBD5E1",
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.auto_ocr_btn.pack(side=tk.LEFT, padx=3)
        self._locked_buttons.append(self.auto_ocr_btn)

        self.box_toggle_btn = RoundedPillButton(
            toolbar,
            text="隐藏框线",
            command=self._toggle_boxes,
            width=82,
            height=32,
            radius=16,
            bg_hex="#F8FAFC",
            hover_hex="#E2E8F0",
            fg_hex=self.TEXT_PRIMARY,
            border_hex="#CBD5E1",
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.box_toggle_btn.pack(side=tk.LEFT, padx=3)
        self._locked_buttons.append(self.box_toggle_btn)

        tk.Frame(toolbar, bg="#E2E8F0", width=1, height=22).pack(side=tk.LEFT, padx=10)

        self.capture_btn = RoundedPillButton(
            toolbar,
            text="截图",
            command=self._capture_new_region,
            width=64,
            height=32,
            radius=16,
            bg_hex="#F0FDF4",
            hover_hex="#DCFCE7",
            fg_hex="#15803D",
            border_hex="#BBF7D0",
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.capture_btn.pack(side=tk.LEFT, padx=3)
        self._locked_buttons.append(self.capture_btn)

        self.undo_btn = RoundedPillButton(
            toolbar,
            text="撤销",
            command=self._undo,
            width=62,
            height=32,
            radius=16,
            bg_hex="#FFFFFF",
            hover_hex="#F1F5F9",
            fg_hex=self.TEXT_PRIMARY,
            border_hex="#CBD5E1",
            font_size=12,
            parent_bg=self.BG_CARD,
        )
        self.undo_btn.pack(side=tk.LEFT, padx=3)
        self._locked_buttons.append(self.undo_btn)

        self.clear_btn = RoundedPillButton(
            toolbar,
            text="清空",
            command=self._clear_all,
            width=62,
            height=32,
            radius=16,
            bg_hex="#FFF5F5",
            hover_hex="#FEE2E2",
            fg_hex="#DC2626",
            border_hex="#FECACA",
            font_size=12,
            parent_bg=self.BG_CARD,
        )
        self.clear_btn.pack(side=tk.LEFT, padx=3)
        self._locked_buttons.append(self.clear_btn)

        self.copy_btn = RoundedPillButton(
            toolbar,
            text="复制并完成",
            command=self._copy_and_close,
            width=114,
            height=34,
            radius=17,
            bg_hex=self.ACCENT,
            hover_hex=self.ACCENT_HOVER,
            fg_hex="#FFFFFF",
            border_hex=None,
            font_size=13,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.copy_btn.pack(side=tk.RIGHT)
        self._locked_buttons.append(self.copy_btn)

        self.count_badge = RoundedPillButton(
            toolbar,
            text="已打码 0 处",
            command=lambda: None,
            width=94,
            height=30,
            radius=15,
            bg_hex="#F1F5F9",
            hover_hex="#F1F5F9",
            fg_hex=self.TEXT_MUTED,
            border_hex=None,
            font_size=12,
            bold=True,
            parent_bg=self.BG_CARD,
        )
        self.count_badge.configure(cursor="arrow")
        self.count_badge.unbind("<Button-1>")
        self.count_badge.pack(side=tk.RIGHT, padx=(0, 8))

        tk.Label(
            self.root,
            text="拖动新建框  ·  拖动框内移动位置  ·  点 × 或 Delete 删除框  ·  Ctrl+Z 撤销  ·  Enter 复制完成",
            bg=self.BG_APP,
            fg=self.TEXT_MUTED,
            font=("Microsoft YaHei", 9),
            pady=8,
        ).pack(side=tk.BOTTOM, fill=tk.X)

        self.canvas_wrap = tk.Frame(self.root, bg=self.BG_APP, padx=16)
        self.canvas_wrap.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(
            self.canvas_wrap,
            width=self.disp_w,
            height=self.disp_h,
            bg="#0F172A",
            highlightthickness=1,
            highlightbackground="#CBD5E1",
        )
        self.canvas.place(relx=0.5, rely=0.5, anchor=tk.CENTER, width=self.disp_w, height=self.disp_h)

        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<Motion>", self._on_mouse_move)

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
        if self._ocr_running or not self.rects:
            return
        idx = self.selected_idx if self.selected_idx is not None and 0 <= self.selected_idx < len(self.rects) else len(
            self.rects) - 1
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
            if self.temp_rect_id is not None:
                self.canvas.delete(self.temp_rect_id)
                self.temp_rect_id = None
        if self.moving_rect_idx is not None:
            self.moving_rect_idx = None
            self.move_last_orig = None
            if self.move_pushed_undo and self.undo_stack:
                self.rects = self.undo_stack.pop()
                self.move_pushed_undo = False
                self._render(force_image=True)
        self.selected_idx = None
        self._render(force_image=False)

    def _set_ocr_lock_state(self, locked: bool) -> None:
        for btn in self._locked_buttons:
            btn.set_disabled(locked)
        if locked:
            self.drag_start = None
            self.moving_rect_idx = None
            self.move_last_orig = None
            self.move_pushed_undo = False
            self.pressed_close_idx = None
            self.hover_close_idx = None
            if self.temp_rect_id:
                self.canvas.delete(self.temp_rect_id)
                self.temp_rect_id = None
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

    def _sync_auto_ocr_button(self) -> None:
        if self.auto_ocr_enabled:
            self.auto_ocr_btn.set_text("自动 OCR：开")
            self.auto_ocr_btn.set_palette(
                bg_hex="#ECFDF5",
                hover_hex="#D1FAE5",
                fg_hex="#047857",
                border_hex="#A7F3D0",
            )
        else:
            self.auto_ocr_btn.set_text("自动 OCR：关")
            self.auto_ocr_btn.set_palette(
                bg_hex="#F8FAFC",
                hover_hex="#E2E8F0",
                fg_hex=self.TEXT_MUTED,
                border_hex="#CBD5E1",
            )

    def _toggle_auto_ocr(self) -> None:
        if self._ocr_running:
            return
        self.auto_ocr_enabled = not self.auto_ocr_enabled
        _save_auto_ocr_pref(self.auto_ocr_enabled)
        self._sync_auto_ocr_button()
        if self.auto_ocr_enabled and not self.rects:
            self._start_ocr_detection()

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

    def _capture_new_region(self) -> None:
        if self._is_closed or self._ocr_running:
            return
        captured = capture_screen_region(self.root, hide_window=self.root)
        if captured is None or self._is_closed:
            return

        self._detect_seq += 1
        self._ocr_running = False
        self._stop_ocr_button_animation()
        self._set_ocr_lock_state(False)

        self.original_image = captured.convert("RGB")
        self.rects = []
        self.undo_stack = []
        self.selected_idx = None
        self.drag_start = None
        self.moving_rect_idx = None
        self.move_last_orig = None
        self.move_pushed_undo = False
        self.pressed_close_idx = None
        self.hover_close_idx = None
        self.temp_rect_id = None

        avail_w = max(200, self.canvas_wrap.winfo_width() - 8) if self.canvas_wrap.winfo_width() > 1 else 1120
        avail_h = max(160, self.canvas_wrap.winfo_height() - 8) if self.canvas_wrap.winfo_height() > 1 else 700
        self._recompute_display_geometry(avail_w=avail_w, avail_h=avail_h)
        self._render(force_image=True)

        if self.auto_ocr_enabled:
            self._start_ocr_detection()

    def _set_mode(self, mode: str) -> None:
        if self._ocr_running:
            return
        self.mode_var.set(mode)
        self._sync_mode_buttons()
        self._render(force_image=True)

    def _sync_mode_buttons(self) -> None:
        current = self.mode_var.get()
        for val, btn in self.mode_buttons.items():
            btn.set_active(val == current)

    def _toggle_boxes(self) -> None:
        if self._ocr_running:
            return
        next_state = not self.show_boxes_var.get()
        self.show_boxes_var.set(next_state)
        self.box_toggle_btn.set_text("隐藏框线" if next_state else "显示框线")
        self._render(force_image=False)

    def _detect_worker(self, seq: int, target_image: Image.Image) -> None:
        if self._is_closed or seq != self._detect_seq:
            return
        detector = self.detector or PrivacyDetector()
        if self._is_closed or seq != self._detect_seq:
            return
        detected: List[BoxWithLabel] = detector.detect(target_image)
        new_rects = [(x1, y1, x2, y2) for (x1, y1, x2, y2, _) in detected]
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
            self.selected_idx = len(self.rects) - 1
        self._render(force_image=True)

    def _push_undo(self) -> None:
        self.undo_stack.append(list(self.rects))

    def _undo(self) -> None:
        if self._ocr_running or not self.undo_stack:
            return
        self.rects = self.undo_stack.pop()
        self.selected_idx = None
        self._render(force_image=True)

    def _clear_all(self) -> None:
        if self._ocr_running or not self.rects:
            return
        self._push_undo()
        self.rects = []
        self.selected_idx = None
        self._render(force_image=True)

    def _to_orig_coords(self, cx: int, cy: int) -> Tuple[int, int]:
        ox = int(max(0, min(self.original_image.width, cx / self.scale)))
        oy = int(max(0, min(self.original_image.height, cy / self.scale)))
        return ox, oy

    def _get_disp_rect_bounds(self, rect: Rect) -> Tuple[int, int, int, int]:
        x1, y1, x2, y2 = rect
        dx1 = max(0, min(self.disp_w, int(min(x1, x2) * self.scale)))
        dy1 = max(0, min(self.disp_h, int(min(y1, y2) * self.scale)))
        dx2 = max(0, min(self.disp_w, int(max(x1, x2) * self.scale)))
        dy2 = max(0, min(self.disp_h, int(max(y1, y2) * self.scale)))
        return dx1, dy1, dx2, dy2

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

    def _find_clicked_close_button_index(self, cx: int, cy: int) -> int:
        if not self.show_boxes_var.get():
            return -1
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
            if left <= ox <= right and top <= oy <= bottom:
                return idx
        return -1

    def _on_mouse_move(self, event: Any = None) -> None:
        if self._ocr_running or self.drag_start is not None or self.moving_rect_idx is not None or event is None:
            return
        close_idx = self._find_clicked_close_button_index(event.x, event.y)
        new_hover = close_idx if close_idx != -1 else None
        if new_hover != self.hover_close_idx:
            self.hover_close_idx = new_hover
            if self.show_boxes_var.get():
                self._redraw_overlays_only()
        if close_idx != -1:
            self.canvas.configure(cursor="hand2")
            return
        ox, oy = self._to_orig_coords(event.x, event.y)
        hit = self._find_clicked_rect_index(ox, oy)
        self.canvas.configure(cursor="fleur" if hit != -1 else "crosshair")

    def _on_mouse_down(self, event: Any = None) -> None:
        if self._ocr_running or event is None:
            return
        close_idx = self._find_clicked_close_button_index(event.x, event.y)
        if close_idx != -1:
            self.pressed_close_idx = close_idx
            self.drag_start = None
            self.moving_rect_idx = None
            return

        self.pressed_close_idx = None
        ox, oy = self._to_orig_coords(event.x, event.y)
        hit_idx = self._find_clicked_rect_index(ox, oy)
        if hit_idx != -1:
            self.selected_idx = hit_idx
            self.moving_rect_idx = hit_idx
            self.move_last_orig = (ox, oy)
            self.move_pushed_undo = False
            self.drag_start = None
            self._redraw_overlays_only()
            return

        self.selected_idx = None
        self.moving_rect_idx = None
        self.move_last_orig = None
        self.move_pushed_undo = False
        self.drag_start = (event.x, event.y)
        if self.temp_rect_id:
            self.canvas.delete(self.temp_rect_id)
            self.temp_rect_id = None

    def _on_mouse_drag(self, event: Any = None) -> None:
        if self._ocr_running or self.pressed_close_idx is not None or event is None:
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
                    nx1 = max(0, min(self.original_image.width - w, x1 + dx))
                    ny1 = max(0, min(self.original_image.height - h, y1 + dy))
                    self.rects[idx] = (nx1, ny1, nx1 + w, ny1 + h)
                    self.move_last_orig = (ox, oy)
                    self._render(force_image=True)
            return

        if not self.drag_start:
            return
        x0, y0 = self.drag_start
        x1 = max(0, min(self.disp_w, event.x))
        y1 = max(0, min(self.disp_h, event.y))
        if self.temp_rect_id:
            self.canvas.coords(self.temp_rect_id, x0, y0, x1, y1)
        else:
            self.temp_rect_id = self.canvas.create_rectangle(
                x0, y0, x1, y1, outline="#F97316", width=2, dash=(5, 3)
            )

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

        if self.moving_rect_idx is not None:
            self.moving_rect_idx = None
            self.move_last_orig = None
            self.move_pushed_undo = False
            return

        if not self.drag_start or event is None:
            return
        x0, y0 = self.drag_start
        x1 = max(0, min(self.disp_w, event.x))
        y1 = max(0, min(self.disp_h, event.y))
        self.drag_start = None

        if self.temp_rect_id:
            self.canvas.delete(self.temp_rect_id)
            self.temp_rect_id = None

        ox1, oy1 = self._to_orig_coords(x0, y0)
        ox2, oy2 = self._to_orig_coords(x1, y1)
        left, right = sorted((ox1, ox2))
        top, bottom = sorted((oy1, oy2))
        if right - left >= 5 and bottom - top >= 5:
            self._push_undo()
            self.rects.append((left, top, right, bottom))
            self.selected_idx = len(self.rects) - 1
            self._render(force_image=True)

    def _get_processed_original(self) -> Image.Image:
        return apply_privacy_masks(
            self.original_image,
            self.rects,
            mode=self.mode_var.get(),
        )

    def _get_display_image(self, force_image: bool = False) -> Tuple[Image.Image, bool]:
        cache_key = (self.mode_var.get(), tuple(self.rects), self.disp_w, self.disp_h)
        if not force_image and cache_key == self._rendered_img_cache_key and self._cached_display_pil is not None:
            return self._cached_display_pil, False

        if not self.rects:
            result = self._base_disp_image
        else:
            disp_rects: List[Rect] = [
                self._get_disp_rect_bounds(rect) for rect in self.rects
            ]
            result = apply_privacy_masks(
                self._base_disp_image,
                disp_rects,
                mode=self.mode_var.get(),
            )

        self._rendered_img_cache_key = cache_key
        self._cached_display_pil = result
        return result, True

    def _draw_rounded_canvas_rect(
            self, x1: int, y1: int, x2: int, y2: int, r: int = 6, color: str = "#EF4444", width: int = 2
    ) -> None:
        w, h = x2 - x1, y2 - y1
        if w <= 2 or h <= 2:
            return
        r = min(r, w // 2, h // 2)
        if r <= 1:
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=width, tags="mask_overlay")
            return
        pts = [
            x1 + r, y1,
            x2 - r, y1,
            x2, y1, x2, y1 + r,
            x2, y2 - r,
            x2, y2, x2 - r, y2,
            x1 + r, y2,
            x1, y2, x1, y2 - r,
            x1, y1 + r,
            x1, y1,
        ]
        self.canvas.create_polygon(pts, smooth=True, outline=color, fill="", width=width, tags="mask_overlay")

    def _draw_close_button(self, bx1: int, by1: int, bx2: int, by2: int, hover: bool = False) -> None:
        size = min(bx2 - bx1, by2 - by1)
        if size < self.CLOSE_BTN_MIN:
            return
        icon = _render_close_icon_cached(size=size, hover=hover)
        self._close_icons.append(icon)
        self.canvas.create_image(bx1, by1, anchor=tk.NW, image=icon, tags="mask_overlay")

    def _redraw_overlays_only(self) -> None:
        self.canvas.delete("mask_overlay")
        self._close_icons.clear()

        if self.show_boxes_var.get():
            for idx, rect in enumerate(self.rects):
                dx1, dy1, dx2, dy2 = self._get_disp_rect_bounds(rect)
                is_selected = idx == self.selected_idx
                color = self.SELECTED_BOX_COLOR if is_selected else self.BOX_COLOR
                line_w = 3 if is_selected else 2
                self._draw_rounded_canvas_rect(dx1, dy1, dx2, dy2, r=6, color=color, width=line_w)
                btn_bounds = self._get_close_button_bounds(dx1, dy1, dx2, dy2)
                if btn_bounds is not None:
                    self._draw_close_button(*btn_bounds, hover=(idx == self.hover_close_idx))

    def _render(self, force_image: bool = False) -> None:
        self.count_badge.set_text(f"已打码 {len(self.rects)} 处")

        display_img, rebuilt = self._get_display_image(force_image=force_image)

        if rebuilt or self.tk_img is None:
            self.tk_img = ImageTk.PhotoImage(display_img)
            self.canvas.delete("base_img")
            self.canvas.create_image(0, 0, anchor=tk.NW, image=self.tk_img, tags="base_img")
            self.canvas.tag_lower("base_img")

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
