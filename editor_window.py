import json
import logging
import math
import threading
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import tkinter.simpledialog as simpledialog
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageTk, UnidentifiedImageError

from core.canvas_renderer import (
    ArrowAnnotation,
    BoxAnnotation,
    Rect,
    TextAnnotation,
    apply_shaped_masks,
    compute_text_box_and_pos,
    draw_arrows_on_image,
    draw_boxes_on_image,
    draw_text_annotations_on_image,
    draw_translucent_rects_on_image,
    normalize_shape_rect,
    render_composite_image,
)
from core.clipboard_win import set_image_to_clipboard
from core.ocr_detector import PrivacyDetector
from core.screen_capture import capture_screen_region
from ui.theme import DEFAULT_THEME, EditorTheme, pick_contrasting_fg_hex
from ui.widgets import (
    RoundedPillButton,
    SettingsDialog,
    ToolbarDivider,
    render_close_icon_cached,
    render_rounded_card_cached,
)

CornerName = str  # "nw" | "ne" | "se" | "sw"
EdgeName = str  # "n" | "s" | "w" | "e"
UndoSnapshot = Tuple[List[Rect], List[BoxAnnotation], List[TextAnnotation], List[ArrowAnnotation], List[Rect]]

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


def _find_corner_at_disp(
        cx: float,
        cy: float,
        corners: Dict[CornerName, Tuple[float, float]],
) -> Optional[CornerName]:
    for name, (hx, hy) in corners.items():
        if abs(cx - hx) <= HANDLE_HIT_RADIUS and abs(cy - hy) <= HANDLE_HIT_RADIUS:
            return name
    return None


def _get_text_bounds_orig(item: TextAnnotation) -> Tuple[int, int, int, int]:
    bx1, by1, bx2, by2, _ = compute_text_box_and_pos(
        item.x, item.y, item.text, item.font_size, custom_w=item.custom_w, custom_h=item.custom_h
    )
    return int(round(bx1)), int(round(by1)), int(round(bx2)), int(round(by2))


def _load_sample_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for font_name in ("msyh.ttc", "simhei.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(font_name, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _create_opaque_sample_image(width: int = 960, height: int = 580) -> Image.Image:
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


class PrivacyEditorWindow:
    CLOSE_BTN_MAX = 16
    CLOSE_BTN_MIN = 8
    CLOSE_RIGHT_PAD = 2
    CLOSE_V_PAD = 2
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
            source_image: Optional[Image.Image],
            detector: Optional[PrivacyDetector] = None,
            theme: EditorTheme = DEFAULT_THEME,
            has_image: bool = True,
    ) -> None:
        self.root = root
        self.theme = theme
        self.root.title("隐私打码工具 · 本地离线处理")
        self.root.configure(bg=self.theme.bg_app)

        real_image = bool(has_image) and source_image is not None
        self.has_image: bool = real_image
        if source_image is not None and real_image:
            self.original_image = source_image.convert("RGB")
        else:
            self.original_image = _create_opaque_sample_image()
        self.detector = detector

        prefs = _load_prefs()
        self.auto_ocr_enabled: bool = bool(prefs["auto_ocr"])
        self.mask_shape: str = str(prefs["mask_shape"])
        self.mode_var = tk.StringVar(value=str(prefs["mask_mode"]))
        self.mask_color_var = tk.StringVar(value=str(prefs["mask_color"]))
        self.active_tool: str = DEFAULT_ACTIVE_TOOL

        self.scale: float = 1.0
        self.disp_w: int = 1
        self.disp_h: int = 1
        self._base_disp_image: Image.Image = self.original_image
        self._rendered_img_cache_key: Optional[Tuple[Any, ...]] = None
        self._cached_display_pil: Optional[Image.Image] = None

        # rects: 已确认正式打码的区域；pending_rects: 初次覆盖/识别的半透明待确认区域
        self.rects: List[Rect] = []
        self.pending_rects: List[Rect] = []
        self.boxes: List[BoxAnnotation] = []
        self.texts: List[TextAnnotation] = []
        self.arrows: List[ArrowAnnotation] = []
        self.undo_stack: List[UndoSnapshot] = []
        self.selected_idx: Optional[int] = None
        self.selected_pending_idx: Optional[int] = None
        self.selected_box_idx: Optional[int] = None
        self.selected_text_idx: Optional[int] = None
        self.selected_arrow_idx: Optional[int] = None

        self.drag_start: Optional[Tuple[int, int]] = None
        self.moving_rect_idx: Optional[int] = None
        self.moving_pending_idx: Optional[int] = None
        self.moving_box_idx: Optional[int] = None
        self.moving_text_idx: Optional[int] = None
        self.moving_arrow_idx: Optional[int] = None
        self.move_last_orig: Optional[Tuple[int, int]] = None
        self.move_pushed_undo: bool = False
        self._geom_dirty_during_drag: bool = False

        self.resizing_box_idx: Optional[int] = None
        self.resizing_box_corner: Optional[CornerName] = None
        self.resizing_box_anchor_orig: Optional[Tuple[int, int]] = None

        self.resizing_text_idx: Optional[int] = None
        self.resizing_text_corner: Optional[CornerName] = None
        self.resizing_text_anchor_orig: Optional[Tuple[int, int]] = None
        self.resizing_text_edge_idx: Optional[int] = None
        self.resizing_text_edge: Optional[EdgeName] = None
        self.resizing_text_edge_init_bounds_orig: Optional[Tuple[int, int, int, int]] = None
        self.resize_pushed_undo: bool = False

        self.pressed_close_idx: Optional[int] = None
        self.hover_close_idx: Optional[int] = None
        self.pressed_pending_close_idx: Optional[int] = None
        self.hover_pending_close_idx: Optional[int] = None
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
        self._sync_pending_ui()
        self._sync_image_availability_state()
        self._recompute_display_geometry(avail_w=1120, avail_h=700)
        self._render(force_image=True)

        if self.has_image and self.auto_ocr_enabled:
            self._start_ocr_detection()

    def _has_any_annotation(self) -> bool:
        return bool(self.rects or self.pending_rects or self.boxes or self.texts or self.arrows)

    def _sync_image_availability_state(self) -> None:
        if self._is_closed:
            return
        not_running = not self._ocr_running
        self.ocr_btn.set_disabled(not not_running)
        self.copy_btn.set_disabled(not not_running)
        self.confirm_cover_btn.set_disabled(not (not_running and bool(self.pending_rects)))

    def _sync_pending_ui(self) -> None:
        if self._is_closed:
            return
        count = len(self.pending_rects)
        if count > 0:
            self.confirm_cover_btn.set_text(f"确认覆盖 ({count})")
            if not self.confirm_cover_btn.winfo_manager():
                self.confirm_cover_btn.pack(side=tk.LEFT, padx=2, after=self.ocr_btn)
        elif self.confirm_cover_btn.winfo_manager():
            self.confirm_cover_btn.pack_forget()
        self._sync_image_availability_state()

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
            self._redraw_overlays_only()

    def _center_canvas_in_wrap(self) -> None:
        self.canvas.place(relx=0.5, rely=0.5, anchor=tk.CENTER, width=self.disp_w, height=self.disp_h)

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

        photo = render_rounded_card_cached(
            width=w,
            height=total_h,
            radius=self.TOOLBAR_CORNER_RADIUS,
            bg_color=self.theme.toolbar_card_rgba,
            border_color=self.theme.toolbar_border_rgba,
        )
        self._toolbar_card_photo = photo
        self.toolbar_bg_canvas.delete("card_bg")
        self.toolbar_bg_canvas.create_image(0, 0, anchor=tk.NW, image=photo, tags="card_bg")
        self.toolbar_bg_canvas.tag_lower("card_bg")

        inner_x = 12
        inner_w = max(32, w - inner_x * 2)
        self.toolbar_bg_canvas.coords("toolbar_win", inner_x, pad_v)
        self.toolbar_bg_canvas.itemconfigure("toolbar_win", width=inner_w, height=content_h)

    def _make_button(self, parent: tk.Misc, key: str, text: str, command: Any, **kwargs: Any) -> RoundedPillButton:
        pal = self.theme.buttons[key]
        return RoundedPillButton(
            parent,
            text=text,
            command=command,
            bg_hex=pal.bg,
            hover_hex=pal.hover,
            active_hex=pal.active,
            fg_hex=pal.fg,
            active_fg_hex=pal.active_fg,
            border_hex=pal.border,
            parent_bg=self.theme.bg_card,
            **kwargs,
        )

    def _build_ui(self) -> None:
        t = self.theme
        toolbar_wrap = tk.Frame(self.root, bg=t.bg_app, padx=self.TOOLBAR_OUTER_PAD, pady=0)
        toolbar_wrap.pack(fill=tk.X, pady=(self.TOOLBAR_OUTER_PAD, 0))

        self.toolbar_bg_canvas = tk.Canvas(toolbar_wrap, height=54, bg=t.bg_app, bd=0, highlightthickness=0)
        self.toolbar_bg_canvas.pack(fill=tk.X)
        self.toolbar_bg_canvas.bind("<Configure>", self._on_toolbar_bg_configure)

        toolbar = tk.Frame(self.toolbar_bg_canvas, bg=t.bg_card)
        self._toolbar_frame = toolbar
        self.toolbar_bg_canvas.create_window(12, 9, anchor=tk.NW, window=toolbar, tags="toolbar_win")

        self.mask_tool_btn = self._make_button(
            toolbar, "mask", "打码", self._on_mask_tool_click,
            width=54, height=32, radius=15, border_width=2, font_size=12, bold=True,
        )
        self.mask_tool_btn.pack(side=tk.LEFT, padx=2)
        self.mask_tool_btn.bind("<Button-3>", self._on_mask_button_right_click, add="+")
        self._locked_buttons.append(self.mask_tool_btn)

        self.box_tool_btn = self._make_button(
            toolbar, "box", "选框", self._on_box_tool_click,
            width=44, height=32, radius=15, border_width=2, font_size=12, bold=True, icon_name="box", icon_size=17,
        )
        self.box_tool_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.box_tool_btn)

        self.text_tool_btn = self._make_button(
            toolbar, "text", "文本", self._on_text_tool_click,
            width=44, height=32, radius=15, border_width=2, font_size=12, bold=True, icon_name="text", icon_size=17,
        )
        self.text_tool_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.text_tool_btn)

        self.arrow_tool_btn = self._make_button(
            toolbar, "arrow", "箭头", self._on_arrow_tool_click,
            width=44, height=32, radius=15, border_width=2, font_size=12, bold=True, icon_name="arrow", icon_size=17,
        )
        self.arrow_tool_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.arrow_tool_btn)

        ToolbarDivider(toolbar, t.bg_card, height=32, color=t.divider_rgba).pack(side=tk.LEFT, padx=2)

        self.shape_badge = self._make_button(
            toolbar, "badge", MASK_SHAPE_LABELS[self.mask_shape], self._open_settings_dialog,
            width=64, height=28, radius=14, border_width=1, font_size=11, bold=True,
        )
        self.shape_badge.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.shape_badge)

        self.mode_badge = self._make_button(
            toolbar, "badge", MASK_MODE_LABELS[self.mode_var.get()], self._open_settings_dialog,
            width=64, height=28, radius=14, border_width=1, font_size=11, bold=True,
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
            fg_hex=pick_contrasting_fg_hex(init_col, t.text_primary, "#FFFFFF"),
            border_hex="#EED6B5",
            border_width=1,
            font_size=11,
            bold=True,
            parent_bg=t.bg_card,
        )
        self._locked_buttons.append(self.color_badge)

        self._toolbar_sep_after_badges = ToolbarDivider(toolbar, t.bg_card, height=32, color=t.divider_rgba)
        self._toolbar_sep_after_badges.pack(side=tk.LEFT, padx=2)

        self.ocr_btn = self._make_button(
            toolbar, "ocr", "一键 OCR 打码", self._on_manual_ocr_click,
            width=106, height=32, radius=16, border_width=2, font_size=12, bold=True,
        )
        self.ocr_btn.pack(side=tk.LEFT, padx=2)

        self.confirm_cover_btn = self._make_button(
            toolbar, "copy", "确认覆盖", self._confirm_pending_rects,
            width=104, height=32, radius=16, border_width=2, font_size=12, bold=True,
        )
        self._locked_buttons.append(self.confirm_cover_btn)

        ToolbarDivider(toolbar, t.bg_card, height=32, color=t.divider_rgba).pack(side=tk.LEFT, padx=2)

        self.capture_btn = self._make_button(
            toolbar, "source", "截图", self._capture_new_region,
            width=56, height=32, radius=16, border_width=2, font_size=12, bold=True,
        )
        self.capture_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.capture_btn)

        self.select_btn = self._make_button(
            toolbar, "source", "选择", self._select_local_image,
            width=56, height=32, radius=16, border_width=2, font_size=12, bold=True,
        )
        self.select_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.select_btn)

        self.undo_btn = self._make_button(
            toolbar, "undo", "撤销", self._undo,
            width=56, height=32, radius=16, border_width=2, font_size=12,
        )
        self.undo_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.undo_btn)

        self.clear_btn = self._make_button(
            toolbar, "clear", "清空", self._clear_all,
            width=56, height=32, radius=16, border_width=2, font_size=12,
        )
        self.clear_btn.pack(side=tk.LEFT, padx=2)
        self._locked_buttons.append(self.clear_btn)

        self.copy_btn = self._make_button(
            toolbar, "copy", "复制并完成", self._copy_and_close,
            width=108, height=34, radius=17, border_width=2, font_size=13, bold=True,
        )
        self.copy_btn.pack(side=tk.RIGHT, padx=2)
        self._locked_buttons.append(self.copy_btn)

        self.count_badge = self._make_button(
            toolbar, "count", "已标注 0 处", lambda: None,
            width=88, height=30, radius=15, border_width=1, font_size=12, bold=True,
        )
        self.count_badge.configure(cursor="arrow")
        self.count_badge.unbind("<Button-1>")
        self.count_badge.pack(side=tk.RIGHT, padx=2)

        self.canvas_wrap = tk.Frame(self.root, bg=t.bg_app, padx=self.TOOLBAR_OUTER_PAD, pady=self.TOOLBAR_OUTER_PAD)
        self.canvas_wrap.pack(fill=tk.BOTH, expand=True)
        self.canvas_wrap.bind("<Configure>", lambda _e: self._center_canvas_in_wrap(), add="+")

        self.canvas = tk.Canvas(
            self.canvas_wrap,
            width=self.disp_w,
            height=self.disp_h,
            bg="#0F172A",
            highlightthickness=1,
            highlightbackground=t.canvas_border,
        )
        self._center_canvas_in_wrap()

        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<Motion>", self._on_mouse_move)

    def _clear_selection(self) -> None:
        self.selected_idx = None
        self.selected_pending_idx = None
        self.selected_box_idx = None
        self.selected_text_idx = None
        self.selected_arrow_idx = None

    def _clear_moving_state(self) -> None:
        self.moving_rect_idx = None
        self.moving_pending_idx = None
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
        for attr in ("temp_shape_id", "temp_box_id", "temp_arrow_id"):
            item_id = getattr(self, attr)
            if item_id:
                self.canvas.delete(item_id)
                setattr(self, attr, None)
        self.temp_shape_kind = None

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
        if not self._ocr_running:
            self._set_active_tool("mask")

    def _on_mask_button_right_click(self, _event: Any = None) -> None:
        if not self._ocr_running:
            self._set_active_tool("mask")
            self._open_settings_dialog()

    def _on_box_tool_click(self) -> None:
        if not self._ocr_running:
            self._set_active_tool("box")

    def _on_text_tool_click(self) -> None:
        if not self._ocr_running:
            self._set_active_tool("text")

    def _on_arrow_tool_click(self) -> None:
        if not self._ocr_running:
            self._set_active_tool("arrow")

    def _open_settings_dialog(self) -> None:
        if self._ocr_running:
            return
        dlg = SettingsDialog(
            self.root,
            current_shape=self.mask_shape,
            current_mode=self.mode_var.get(),
            current_color=self.mask_color_var.get(),
            current_auto_ocr=self.auto_ocr_enabled,
            shape_labels=MASK_SHAPE_LABELS,
            mode_labels=MASK_MODE_LABELS,
            color_options=MASK_COLOR_OPTIONS,
            defaults={
                "auto_ocr": False,
                "mask_mode": DEFAULT_MASK_MODE,
                "mask_color": DEFAULT_MASK_COLOR,
                "mask_shape": DEFAULT_MASK_SHAPE,
            },
            valid_hex_fn=_is_valid_hex_color,
            theme=self.theme,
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

        if (
                self.has_image
                and self.auto_ocr_enabled
                and not prev_auto_ocr
                and not self.rects
                and not self.pending_rects
        ):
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
                fg_hex=pick_contrasting_fg_hex(col, self.theme.text_primary, "#FFFFFF"),
                border_hex="#EED6B5",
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
        if not self._ocr_running:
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
        if self.selected_pending_idx is not None and 0 <= self.selected_pending_idx < len(self.pending_rects):
            self._push_undo()
            self.pending_rects.pop(self.selected_pending_idx)
            self.selected_pending_idx = None
            self._sync_pending_ui()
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
        if not self._ocr_running:
            if self.pending_rects:
                self._confirm_pending_rects()
            else:
                self._copy_and_close()

    def _on_escape_shortcut(self, _event: Any = None) -> None:
        if self.drag_start is not None:
            self.drag_start = None
            self._clear_temp_shapes()
        if (
                self.moving_rect_idx is not None
                or self.moving_pending_idx is not None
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
                self.rects, self.boxes, self.texts, self.arrows, self.pending_rects = self.undo_stack.pop()
                self._sync_pending_ui()
                self._render(force_image=True)
                return
        if self.pending_rects and self.selected_pending_idx is None:
            self._push_undo()
            self.pending_rects = []
            self.hover_pending_close_idx = None
            self.pressed_pending_close_idx = None
            self._sync_pending_ui()
            self._render(force_image=True)
            return
        self._clear_selection()
        self._render(force_image=False)

    def _set_ocr_lock_state(self, locked: bool) -> None:
        for btn in self._locked_buttons:
            btn.set_disabled(locked)
        if not locked:
            self._sync_image_availability_state()
        if locked:
            self.drag_start = None
            self._clear_moving_state()
            self._clear_resizing_state()
            self._geom_dirty_during_drag = False
            self.pressed_close_idx = None
            self.hover_close_idx = None
            self.pressed_pending_close_idx = None
            self.hover_pending_close_idx = None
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
                self.ocr_btn.set_text("一键 OCR 打码")
                self._sync_image_availability_state()
            except tk.TclError:
                pass

    def _on_manual_ocr_click(self) -> None:
        if not self._ocr_running:
            self._start_ocr_detection()

    def _start_ocr_detection(self) -> None:
        if self._is_closed or self._ocr_running:
            return
        if self.detector is None:
            self.detector = PrivacyDetector()
        self._detect_seq += 1
        seq = self._detect_seq
        snapshot_img = self.original_image.copy()
        self._ocr_running = True
        self._set_ocr_lock_state(True)
        self._start_ocr_button_animation()
        threading.Thread(target=self._detect_worker, args=(seq, snapshot_img), daemon=True).start()

    def _load_source_image(self, image: Image.Image, has_image: bool = True) -> None:
        self._detect_seq += 1
        self._ocr_running = False
        self.has_image = bool(has_image)
        self._stop_ocr_button_animation()
        self._set_ocr_lock_state(False)

        self.original_image = image.convert("RGB")
        self.rects = []
        self.pending_rects = []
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
        self.pressed_pending_close_idx = None
        self.hover_pending_close_idx = None
        self._clear_temp_shapes()
        self._sync_pending_ui()

        avail_w = max(200,
                      self.canvas_wrap.winfo_width() - self.TOOLBAR_OUTER_PAD * 2) if self.canvas_wrap.winfo_width() > 1 else 1120
        avail_h = max(160,
                      self.canvas_wrap.winfo_height() - self.TOOLBAR_OUTER_PAD * 2) if self.canvas_wrap.winfo_height() > 1 else 700
        self._recompute_display_geometry(avail_w=avail_w, avail_h=avail_h)
        self._render(force_image=True)

        if self.has_image and self.auto_ocr_enabled:
            self._start_ocr_detection()

    def _capture_new_region(self) -> None:
        if self._is_closed or self._ocr_running:
            return
        captured = capture_screen_region(self.root, hide_window=self.root)
        if captured is not None and not self._is_closed:
            self._load_source_image(captured, has_image=True)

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
        self._load_source_image(loaded, has_image=True)

    def _place_text_at(self, tx: int, ty: int) -> None:
        if self._ocr_running:
            return
        content = simpledialog.askstring("添加文本", "输入要添加到图片上的文本：", parent=self.root)
        if content is None:
            return
        clean = content.strip()
        if not clean:
            return

        clamped_x = max(4, min(max(4, self.original_image.width - 20), tx))
        clamped_y = max(4, min(max(4, self.original_image.height - 20), ty))
        base_font_size = max(16,
                             min(48, int(round(max(self.original_image.width, self.original_image.height) * 0.022))))
        self._push_undo()
        self.texts.append(
            TextAnnotation(
                x=clamped_x,
                y=clamped_y,
                text=clean,
                color=self.mask_color_var.get() if self.mask_color_var.get() != DEFAULT_MASK_COLOR else self.theme.box_color,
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
            detected = detector.detect(target_image)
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
            merged = list(self.pending_rects)
            existing_set = set(self.rects) | set(merged)
            added = False
            for r in detected_rects:
                if r not in existing_set:
                    merged.append(r)
                    existing_set.add(r)
                    added = True
            if added:
                self.pending_rects = merged
                self.hover_pending_close_idx = None
                self.pressed_pending_close_idx = None
                self._sync_pending_ui()
            elif self.undo_stack:
                self.undo_stack.pop()
        self._render(force_image=True)

    def _confirm_pending_rects(self) -> None:
        if self._ocr_running or not self.pending_rects:
            return
        self._push_undo()
        merged = list(self.rects)
        existing_set = set(merged)
        for r in self.pending_rects:
            if r not in existing_set:
                merged.append(r)
                existing_set.add(r)
        self.rects = merged
        self.pending_rects = []
        self.hover_pending_close_idx = None
        self.pressed_pending_close_idx = None
        self._clear_selection()
        if self.rects:
            self.selected_idx = len(self.rects) - 1
        self._sync_pending_ui()
        self._render(force_image=True)

    def _push_undo(self) -> None:
        self.undo_stack.append(
            (
                list(self.rects),
                [BoxAnnotation(b.x1, b.y1, b.x2, b.y2, b.color, b.width) for b in self.boxes],
                [TextAnnotation(t.x, t.y, t.text, t.color, t.font_size, t.custom_w, t.custom_h) for t in self.texts],
                [ArrowAnnotation(a.x1, a.y1, a.x2, a.y2, a.color, a.width) for a in self.arrows],
                list(self.pending_rects),
            )
        )

    def _undo(self) -> None:
        if self._ocr_running or not self.undo_stack:
            return
        self.rects, self.boxes, self.texts, self.arrows, self.pending_rects = self.undo_stack.pop()
        self.hover_pending_close_idx = None
        self.pressed_pending_close_idx = None
        self._clear_selection()
        self._sync_pending_ui()
        self._render(force_image=True)

    def _clear_all(self) -> None:
        if self._ocr_running or not self._has_any_annotation():
            return
        self._push_undo()
        self.rects = []
        self.pending_rects = []
        self.boxes = []
        self.texts = []
        self.arrows = []
        self.hover_pending_close_idx = None
        self.pressed_pending_close_idx = None
        self._clear_selection()
        self._sync_pending_ui()
        self._render(force_image=True)

    def _to_orig_coords(self, cx: int, cy: int) -> Tuple[int, int]:
        max_x = max(0, self.original_image.width - 1)
        max_y = max(0, self.original_image.height - 1)
        return int(max(0, min(max_x, cx / self.scale))), int(max(0, min(max_y, cy / self.scale)))

    def _get_disp_rect_bounds(self, rect: Rect) -> Tuple[int, int, int, int]:
        x1, y1, x2, y2 = rect
        return (
            max(0, min(self.disp_w, int(min(x1, x2) * self.scale))),
            max(0, min(self.disp_h, int(min(y1, y2) * self.scale))),
            max(0, min(self.disp_w, int(max(x1, x2) * self.scale))),
            max(0, min(self.disp_h, int(max(y1, y2) * self.scale))),
        )

    @staticmethod
    def _rect_corners(x1: float, y1: float, x2: float, y2: float) -> Dict[CornerName, Tuple[float, float]]:
        return {"nw": (x1, y1), "ne": (x2, y1), "se": (x2, y2), "sw": (x1, y2)}

    @staticmethod
    def _find_edge_at_disp(
            cx: float, cy: float, x1: float, y1: float, x2: float, y2: float, tol: float = EDGE_HIT_TOLERANCE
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

    @staticmethod
    def _compute_corner_resized_rect(
            cx_orig: int,
            cy_orig: int,
            anchor_orig: Tuple[int, int],
            corner: CornerName,
            min_w: int,
            min_h: int,
            img_w: int,
            img_h: int,
    ) -> Tuple[int, int, int, int]:
        ax, ay = anchor_orig
        if corner == "nw":
            nx1, ny1, nx2, ny2 = min(cx_orig, ax - min_w), min(cy_orig, ay - min_h), ax, ay
        elif corner == "ne":
            nx1, ny1, nx2, ny2 = ax, min(cy_orig, ay - min_h), max(cx_orig, ax + min_w), ay
        elif corner == "se":
            nx1, ny1, nx2, ny2 = ax, ay, max(cx_orig, ax + min_w), max(cy_orig, ay + min_h)
        else:
            nx1, ny1, nx2, ny2 = min(cx_orig, ax - min_w), ay, ax, max(cy_orig, ay + min_h)

        max_x1 = max(0, img_w - min_w)
        max_y1 = max(0, img_h - min_h)
        nx1 = max(0, min(max_x1, int(nx1)))
        ny1 = max(0, min(max_y1, int(ny1)))
        nx2 = max(nx1 + min_w, min(img_w, int(nx2)))
        ny2 = max(ny1 + min_h, min(img_h, int(ny2)))
        return nx1, ny1, nx2, ny2

    @staticmethod
    def _find_reverse_match(items: List[Any], predicate: Callable[[int, Any], bool]) -> int:
        for idx in range(len(items) - 1, -1, -1):
            if predicate(idx, items[idx]):
                return idx
        return -1

    def _point_in_shaped_rect(self, ox: int, oy: int, rect: Rect) -> bool:
        x1, y1, x2, y2 = rect
        left, right = sorted((x1, x2))
        top, bottom = sorted((y1, y2))
        if self.mask_shape in ("ellipse", "circle"):
            cx, cy = (left + right) / 2.0, (top + bottom) / 2.0
            rx, ry = max(1.0, (right - left) / 2.0), max(1.0, (bottom - top) / 2.0)
            return ((ox - cx) / rx) ** 2 + ((oy - cy) / ry) ** 2 <= 1.0
        return left <= ox <= right and top <= oy <= bottom

    def _find_button_at_disp(
            self,
            cx: int,
            cy: int,
            items: List[Rect],
            bounds_getter: Callable[[int, int, int, int], Optional[Tuple[int, int, int, int]]],
    ) -> int:
        def _hit(_idx: int, rect: Rect) -> bool:
            btn_bounds = bounds_getter(*self._get_disp_rect_bounds(rect))
            return bool(btn_bounds and btn_bounds[0] <= cx <= btn_bounds[2] and btn_bounds[1] <= cy <= btn_bounds[3])

        return self._find_reverse_match(items, _hit)

    def _get_box_disp_bounds(self, b: BoxAnnotation) -> Tuple[float, float, float, float]:
        return min(b.x1, b.x2) * self.scale, min(b.y1, b.y2) * self.scale, max(b.x1, b.x2) * self.scale, max(b.y1,
                                                                                                             b.y2) * self.scale

    def _find_clicked_box_index(self, ox: int, oy: int) -> int:
        return self._find_reverse_match(
            self.boxes,
            lambda _idx, b: (
                    min(b.x1, b.x2) <= ox <= max(b.x1, b.x2) and min(b.y1, b.y2) <= oy <= max(b.y1, b.y2)
            ),
        )

    def _get_text_disp_bounds(self, item: TextAnnotation) -> Tuple[float, float, float, float]:
        ox1, oy1, ox2, oy2 = _get_text_bounds_orig(item)
        return ox1 * self.scale, oy1 * self.scale, ox2 * self.scale, oy2 * self.scale

    def _find_clicked_text_index(self, ox: int, oy: int) -> int:
        def _hit(_idx: int, item: TextAnnotation) -> bool:
            x1, y1, x2, y2 = _get_text_bounds_orig(item)
            return x1 - 4 <= ox <= x2 + 4 and y1 - 4 <= oy <= y2 + 4

        return self._find_reverse_match(self.texts, _hit)

    @staticmethod
    def _point_to_segment_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        vx, vy = x2 - x1, y2 - y1
        wx, wy = px - x1, py - y1
        seg_len_sq = vx * vx + vy * vy
        if seg_len_sq <= 1e-6:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, (wx * vx + wy * vy) / seg_len_sq))
        return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))

    def _find_clicked_arrow_index(self, ox: int, oy: int) -> int:
        threshold = max(8.0, 12.0 / max(0.1, self.scale))
        return self._find_reverse_match(
            self.arrows,
            lambda _idx, arr: self._point_to_segment_dist(ox, oy, arr.x1, arr.y1, arr.x2, arr.y2) <= threshold,
        )

    def _get_close_button_bounds(self, dx1: int, dy1: int, dx2: int, dy2: int) -> Optional[Tuple[int, int, int, int]]:
        btn_size = min(self.CLOSE_BTN_MAX, (dy2 - dy1) - self.CLOSE_V_PAD * 2, (dx2 - dx1) - self.CLOSE_RIGHT_PAD * 2)
        if btn_size < self.CLOSE_BTN_MIN:
            return None
        bx2 = dx2 - self.CLOSE_RIGHT_PAD
        bx1 = bx2 - btn_size
        cy = (dy1 + dy2) // 2
        by1 = cy - btn_size // 2
        by2 = by1 + btn_size
        if bx1 < dx1 or by1 < dy1 + self.CLOSE_V_PAD or by2 > dy2 - self.CLOSE_V_PAD:
            return None
        return bx1, by1, bx2, by2

    @staticmethod
    def _rects_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> bool:
        return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])

    def _is_close_button_occluded_by_upper(
            self,
            idx: int,
            btn_bounds: Tuple[int, int, int, int],
            drawn_upper_btns: List[Tuple[int, int, int, int]],
    ) -> bool:
        bx1, by1, bx2, by2 = btn_bounds
        btn_box = (float(bx1), float(by1), float(bx2), float(by2))
        if any(self._rects_overlap(btn_box, tuple(map(float, u))) for u in drawn_upper_btns):
            return True
        for upper_idx in range(idx + 1, len(self.rects)):
            udx1, udy1, udx2, udy2 = self._get_disp_rect_bounds(self.rects[upper_idx])
            if udx2 <= udx1 or udy2 <= udy1:
                continue
            if self.mask_shape in ("ellipse", "circle"):
                cx, cy = (udx1 + udx2) / 2.0, (udy1 + udy2) / 2.0
                rx, ry = max(1.0, (udx2 - udx1) / 2.0), max(1.0, (udy2 - udy1) / 2.0)
                pts = [(bx1, by1), (bx2, by1), (bx1, by2), (bx2, by2), ((bx1 + bx2) / 2.0, (by1 + by2) / 2.0)]
                if any(((px - cx) / rx) ** 2 + ((py - cy) / ry) ** 2 <= 1.0 for px, py in pts):
                    return True
            elif self._rects_overlap(btn_box, (float(udx1), float(udy1), float(udx2), float(udy2))):
                return True
        return False

    def _find_clicked_close_button_index(self, cx: int, cy: int) -> int:
        return self._find_button_at_disp(cx, cy, self.rects, self._get_close_button_bounds)

    def _get_pending_close_button_bounds(self, dx1: int, dy1: int, dx2: int, dy2: int) -> Optional[
        Tuple[int, int, int, int]]:
        btn_size = min(
            self.CLOSE_BTN_MAX,
            (dy2 - dy1) - self.CLOSE_V_PAD * 2,
            (dx2 - dx1) - self.CLOSE_RIGHT_PAD * 2,
        )
        if btn_size < self.CLOSE_BTN_MIN:
            return None
        bx2 = dx2 - self.CLOSE_RIGHT_PAD
        bx1 = bx2 - btn_size
        cy = (dy1 + dy2) // 2
        by1 = cy - btn_size // 2
        by2 = by1 + btn_size
        if bx1 < dx1 or by1 < dy1 + self.CLOSE_V_PAD or by2 > dy2 - self.CLOSE_V_PAD:
            return None
        return bx1, by1, bx2, by2

    def _find_clicked_pending_close_button_index(self, cx: int, cy: int) -> int:
        return self._find_button_at_disp(cx, cy, self.pending_rects, self._get_pending_close_button_bounds)

    def _find_clicked_pending_rect_index(self, ox: int, oy: int) -> int:
        return self._find_reverse_match(self.pending_rects, lambda _idx, r: self._point_in_shaped_rect(ox, oy, r))

    def _find_clicked_rect_index(self, ox: int, oy: int) -> int:
        return self._find_reverse_match(self.rects, lambda _idx, r: self._point_in_shaped_rect(ox, oy, r))

    def _on_double_click(self, event: Any = None) -> None:
        if self._ocr_running or event is None:
            return
        ox, oy = self._to_orig_coords(event.x, event.y)
        t_idx = self._find_clicked_text_index(ox, oy)
        if t_idx == -1:
            return
        current = self.texts[t_idx]
        updated = simpledialog.askstring("编辑文本", "修改文本内容：", initialvalue=current.text, parent=self.root)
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
                or any(x is not None for x in (
                self.moving_rect_idx, self.moving_pending_idx, self.moving_box_idx, self.moving_text_idx,
                self.moving_arrow_idx,
                self.resizing_box_idx, self.resizing_text_idx, self.resizing_text_edge_idx
        ))
                or event is None
        ):
            return
        pending_close_idx = self._find_clicked_pending_close_button_index(event.x, event.y)
        new_pending_hover = pending_close_idx if pending_close_idx != -1 else None

        close_idx = self._find_clicked_close_button_index(event.x, event.y)
        new_hover = close_idx if close_idx != -1 else None

        if new_hover != self.hover_close_idx or new_pending_hover != self.hover_pending_close_idx:
            self.hover_close_idx = new_hover
            self.hover_pending_close_idx = new_pending_hover
            self._redraw_overlays_only()

        if pending_close_idx != -1 or close_idx != -1:
            self.canvas.configure(cursor="hand2")
            return

        if self.selected_box_idx is not None and 0 <= self.selected_box_idx < len(self.boxes):
            dx1, dy1, dx2, dy2 = self._get_box_disp_bounds(self.boxes[self.selected_box_idx])
            corner = _find_corner_at_disp(event.x, event.y, self._rect_corners(dx1, dy1, dx2, dy2))
            if corner is not None:
                self.canvas.configure(cursor=self._corner_cursor(corner))
                return

        if self.selected_text_idx is not None and 0 <= self.selected_text_idx < len(self.texts):
            dx1, dy1, dx2, dy2 = self._get_text_disp_bounds(self.texts[self.selected_text_idx])
            corner = _find_corner_at_disp(event.x, event.y, self._rect_corners(dx1 - 3, dy1 - 3, dx2 + 3, dy2 + 3))
            if corner is not None:
                self.canvas.configure(cursor=self._corner_cursor(corner))
                return
            edge = self._find_edge_at_disp(event.x, event.y, dx1, dy1, dx2, dy2)
            if edge is not None:
                self.canvas.configure(cursor=self._edge_cursor(edge))
                return

        ox, oy = self._to_orig_coords(event.x, event.y)
        if any(fn(ox, oy) != -1 for fn in (
                self._find_clicked_text_index,
                self._find_clicked_arrow_index,
                self._find_clicked_box_index,
                self._find_clicked_pending_rect_index,
        )):
            self.canvas.configure(cursor="fleur")
            return
        hit = self._find_clicked_rect_index(ox, oy)
        self.canvas.configure(cursor="fleur" if hit != -1 else "crosshair")

    def _on_mouse_down(self, event: Any = None) -> None:
        if self._ocr_running or event is None:
            return

        pending_close_idx = self._find_clicked_pending_close_button_index(event.x, event.y)
        if pending_close_idx != -1:
            self.pressed_pending_close_idx = pending_close_idx
            self.pressed_close_idx = None
            self.drag_start = None
            self._clear_moving_state()
            self._clear_resizing_state()
            return
        self.pressed_pending_close_idx = None

        close_idx = self._find_clicked_close_button_index(event.x, event.y)
        if close_idx != -1:
            self.pressed_close_idx = close_idx
            self.drag_start = None
            self._clear_moving_state()
            self._clear_resizing_state()
            return
        self.pressed_close_idx = None

        if self.selected_box_idx is not None and 0 <= self.selected_box_idx < len(self.boxes):
            b = self.boxes[self.selected_box_idx]
            dx1, dy1, dx2, dy2 = self._get_box_disp_bounds(b)
            corner = _find_corner_at_disp(event.x, event.y, self._rect_corners(dx1, dy1, dx2, dy2))
            if corner is not None:
                min_x, max_x = min(b.x1, b.x2), max(b.x1, b.x2)
                min_y, max_y = min(b.y1, b.y2), max(b.y1, b.y2)
                anchor_map = {"nw": (max_x, max_y), "ne": (min_x, max_y), "se": (min_x, min_y), "sw": (max_x, min_y)}
                self._clear_moving_state()
                self._clear_resizing_state()
                self.drag_start = None
                self.resizing_box_idx = self.selected_box_idx
                self.resizing_box_corner = corner
                self.resizing_box_anchor_orig = anchor_map[corner]
                self.resize_pushed_undo = False
                self._geom_dirty_during_drag = False
                return

        if self.selected_text_idx is not None and 0 <= self.selected_text_idx < len(self.texts):
            item = self.texts[self.selected_text_idx]
            dx1, dy1, dx2, dy2 = self._get_text_disp_bounds(item)
            corner = _find_corner_at_disp(event.x, event.y, self._rect_corners(dx1 - 3, dy1 - 3, dx2 + 3, dy2 + 3))
            if corner is not None:
                bx1, by1, bx2, by2 = _get_text_bounds_orig(item)
                anchor_map = {"nw": (bx2, by2), "ne": (bx1, by2), "se": (bx1, by1), "sw": (bx2, by1)}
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
                self.resizing_text_edge_init_bounds_orig = _get_text_bounds_orig(item)
                self.resize_pushed_undo = False
                self._geom_dirty_during_drag = False
                return

        ox, oy = self._to_orig_coords(event.x, event.y)

        for finder, sel_attr, mov_attr in (
                (self._find_clicked_text_index, "selected_text_idx", "moving_text_idx"),
                (self._find_clicked_arrow_index, "selected_arrow_idx", "moving_arrow_idx"),
                (self._find_clicked_box_index, "selected_box_idx", "moving_box_idx"),
                (self._find_clicked_pending_rect_index, "selected_pending_idx", "moving_pending_idx"),
                (self._find_clicked_rect_index, "selected_idx", "moving_rect_idx"),
        ):
            idx = finder(ox, oy)
            if idx != -1:
                self._clear_selection()
                setattr(self, sel_attr, idx)
                self._clear_moving_state()
                self._clear_resizing_state()
                setattr(self, mov_attr, idx)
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

    def _move_rect_in_list(self, rects: List[Rect], idx: int, ox: int, oy: int) -> bool:
        if self.move_last_orig is None or not (0 <= idx < len(rects)):
            return False
        dx, dy = ox - self.move_last_orig[0], oy - self.move_last_orig[1]
        if not (dx or dy):
            return False
        if not self.move_pushed_undo:
            self._push_undo()
            self.move_pushed_undo = True
        x1, y1, x2, y2 = rects[idx]
        w, h = x2 - x1, y2 - y1
        nx1 = max(0, min(max(0, self.original_image.width - w), x1 + dx))
        ny1 = max(0, min(max(0, self.original_image.height - h), y1 + dy))
        rects[idx] = (nx1, ny1, nx1 + w, ny1 + h)
        self.move_last_orig = (ox, oy)
        self._geom_dirty_during_drag = True
        self._render(force_image=True)
        return True

    def _on_mouse_drag(self, event: Any = None) -> None:
        if (
                self._ocr_running
                or self.pressed_close_idx is not None
                or self.pressed_pending_close_idx is not None
                or event is None
        ):
            return

        if self.resizing_box_idx is not None and self.resizing_box_corner is not None and self.resizing_box_anchor_orig is not None:
            idx = self.resizing_box_idx
            if 0 <= idx < len(self.boxes):
                cx_orig, cy_orig = self._to_orig_coords(event.x, event.y)
                nx1, ny1, nx2, ny2 = self._compute_corner_resized_rect(
                    cx_orig=cx_orig,
                    cy_orig=cy_orig,
                    anchor_orig=self.resizing_box_anchor_orig,
                    corner=self.resizing_box_corner,
                    min_w=MIN_BOX_SIZE_ORIG,
                    min_h=MIN_BOX_SIZE_ORIG,
                    img_w=self.original_image.width,
                    img_h=self.original_image.height,
                )
                b = self.boxes[idx]
                if (b.x1, b.y1, b.x2, b.y2) != (nx1, ny1, nx2, ny2):
                    if not self.resize_pushed_undo:
                        self._push_undo()
                        self.resize_pushed_undo = True
                    b.x1, b.y1, b.x2, b.y2 = nx1, ny1, nx2, ny2
                    self._geom_dirty_during_drag = True
                    self._render(force_image=True)
            return

        if self.resizing_text_idx is not None and self.resizing_text_corner is not None and self.resizing_text_anchor_orig is not None:
            idx = self.resizing_text_idx
            if 0 <= idx < len(self.texts):
                cx_orig, cy_orig = self._to_orig_coords(event.x, event.y)
                nx1, ny1, nx2, ny2 = self._compute_corner_resized_rect(
                    cx_orig=cx_orig,
                    cy_orig=cy_orig,
                    anchor_orig=self.resizing_text_anchor_orig,
                    corner=self.resizing_text_corner,
                    min_w=MIN_TEXT_BOX_W,
                    min_h=MIN_TEXT_BOX_H,
                    img_w=self.original_image.width,
                    img_h=self.original_image.height,
                )
                self._apply_text_resize_bounds(idx, nx1, ny1, nx2, ny2)
            return

        if self.resizing_text_edge_idx is not None and self.resizing_text_edge is not None and self.resizing_text_edge_init_bounds_orig is not None:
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
                else:
                    nx1, ny1, nx2, ny2 = bx1, min(by2 - MIN_TEXT_BOX_H, cy_orig), bx2, by2

                self._apply_text_resize_bounds(idx, nx1, ny1, nx2, ny2)
            return

        if self.moving_box_idx is not None and self.move_last_orig is not None:
            idx = self.moving_box_idx
            if 0 <= idx < len(self.boxes):
                ox, oy = self._to_orig_coords(event.x, event.y)
                dx, dy = ox - self.move_last_orig[0], oy - self.move_last_orig[1]
                if dx or dy:
                    if not self.move_pushed_undo:
                        self._push_undo()
                        self.move_pushed_undo = True
                    b = self.boxes[idx]
                    min_x, max_x = min(b.x1, b.x2), max(b.x1, b.x2)
                    min_y, max_y = min(b.y1, b.y2), max(b.y1, b.y2)
                    w, h = max_x - min_x, max_y - min_y
                    nx1 = max(0, min(max(0, self.original_image.width - w), min_x + dx))
                    ny1 = max(0, min(max(0, self.original_image.height - h), min_y + dy))
                    b.x1, b.y1, b.x2, b.y2 = nx1, ny1, nx1 + w, ny1 + h
                    self.move_last_orig = (ox, oy)
                    self._geom_dirty_during_drag = True
                    self._render(force_image=True)
            return

        if self.moving_arrow_idx is not None and self.move_last_orig is not None:
            idx = self.moving_arrow_idx
            if 0 <= idx < len(self.arrows):
                ox, oy = self._to_orig_coords(event.x, event.y)
                dx, dy = ox - self.move_last_orig[0], oy - self.move_last_orig[1]
                if dx or dy:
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

        if self.moving_text_idx is not None and self.move_last_orig is not None:
            idx = self.moving_text_idx
            if 0 <= idx < len(self.texts):
                ox, oy = self._to_orig_coords(event.x, event.y)
                dx, dy = ox - self.move_last_orig[0], oy - self.move_last_orig[1]
                if dx or dy:
                    if not self.move_pushed_undo:
                        self._push_undo()
                        self.move_pushed_undo = True
                    item = self.texts[idx]
                    bx1, by1, bx2, by2 = _get_text_bounds_orig(item)
                    bw, bh = max(10, bx2 - bx1), max(10, by2 - by1)
                    item.x = max(0, min(max(0, self.original_image.width - bw), item.x + dx))
                    item.y = max(0, min(max(0, self.original_image.height - bh), item.y + dy))
                    self.move_last_orig = (ox, oy)
                    self._geom_dirty_during_drag = True
                    self._render(force_image=True)
            return

        if self.moving_pending_idx is not None and self.move_last_orig is not None:
            ox, oy = self._to_orig_coords(event.x, event.y)
            if self._move_rect_in_list(self.pending_rects, self.moving_pending_idx, ox, oy):
                return

        if self.moving_rect_idx is not None and self.move_last_orig is not None:
            ox, oy = self._to_orig_coords(event.x, event.y)
            if self._move_rect_in_list(self.rects, self.moving_rect_idx, ox, oy):
                return

        if not self.drag_start:
            return
        x0, y0 = self.drag_start
        x1 = max(0, min(self.disp_w, event.x))
        y1 = max(0, min(self.disp_h, event.y))

        if self.active_tool == "box":
            bx1, by1, bx2, by2 = sorted((x0, x1))[0], sorted((y0, y1))[0], sorted((x0, x1))[1], sorted((y0, y1))[1]
            if self.temp_box_id:
                self.canvas.coords(self.temp_box_id, bx1, by1, bx2, by2)
            else:
                self.temp_box_id = self.canvas.create_rectangle(
                    bx1, by1, bx2, by2, outline=self.theme.selected_box_color, width=2, dash=(5, 3)
                )
            return

        if self.active_tool == "arrow":
            if self.temp_arrow_id:
                self.canvas.coords(self.temp_arrow_id, x0, y0, x1, y1)
            else:
                self.temp_arrow_id = self.canvas.create_line(
                    x0, y0, x1, y1, fill=self.theme.selected_box_color, width=3, arrow=tk.LAST
                )
            return

        sx1, sy1, sx2, sy2 = normalize_shape_rect(x0, y0, x1, y1, self.mask_shape)
        target_kind = "oval" if self.mask_shape in ("ellipse", "circle") else "rect"
        if self.temp_shape_id and self.temp_shape_kind == target_kind:
            self.canvas.coords(self.temp_shape_id, sx1, sy1, sx2, sy2)
            return
        if self.temp_shape_id:
            self.canvas.delete(self.temp_shape_id)
            self.temp_shape_id = None
        creator = self.canvas.create_oval if target_kind == "oval" else self.canvas.create_rectangle
        self.temp_shape_id = creator(sx1, sy1, sx2, sy2, outline=self.theme.selected_box_color, width=2, dash=(5, 3))
        self.temp_shape_kind = target_kind

    def _apply_text_resize_bounds(self, idx: int, nx1: int, ny1: int, nx2: int, ny2: int) -> None:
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
            item.x, item.y, item.custom_w, item.custom_h = nx1, ny1, new_w, new_h
            self._geom_dirty_during_drag = True
            self._render(force_image=True)

    def _on_mouse_up(self, event: Any = None) -> None:
        if self._ocr_running:
            return
        if self.pressed_pending_close_idx is not None:
            p_idx = self.pressed_pending_close_idx
            self.pressed_pending_close_idx = None
            self.hover_pending_close_idx = None
            if event is not None and self._find_clicked_pending_close_button_index(event.x, event.y) == p_idx:
                if 0 <= p_idx < len(self.pending_rects):
                    self._push_undo()
                    self.pending_rects.pop(p_idx)
                    if self.selected_pending_idx == p_idx:
                        self.selected_pending_idx = None
                    elif self.selected_pending_idx is not None and self.selected_pending_idx > p_idx:
                        self.selected_pending_idx -= 1
                    self._sync_pending_ui()
                    self._render(force_image=True)
            return

        if self.pressed_close_idx is not None:
            close_idx = self.pressed_close_idx
            self.pressed_close_idx = None
            self.hover_close_idx = None
            if event is not None and self._find_clicked_close_button_index(event.x, event.y) == close_idx:
                if 0 <= close_idx < len(self.rects):
                    self._push_undo()
                    self.rects.pop(close_idx)
                    self.selected_idx = None
                    self._render(force_image=True)
            return

        if any(x is not None for x in (self.resizing_box_idx, self.resizing_text_idx, self.resizing_text_edge_idx)):
            dirty = self._geom_dirty_during_drag
            self._clear_resizing_state()
            self._geom_dirty_during_drag = False
            if dirty:
                self._render(force_image=True)
            return

        if any(x is not None for x in (
                self.moving_box_idx,
                self.moving_arrow_idx,
                self.moving_text_idx,
                self.moving_pending_idx,
                self.moving_rect_idx,
        )):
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
                box_color = self.mask_color_var.get() if self.mask_color_var.get() != DEFAULT_MASK_COLOR else self.theme.box_color
                base_w = max(2, min(8, int(round(max(self.original_image.width, self.original_image.height) * 0.003))))
                self._push_undo()
                self.boxes.append(BoxAnnotation(x1=left, y1=top, x2=right, y2=bottom, color=box_color, width=base_w))
                self._clear_selection()
                self.selected_box_idx = len(self.boxes) - 1
                self._render(force_image=True)
            return

        if self.active_tool == "arrow":
            if math.hypot(ox2 - ox1, oy2 - oy1) >= 8:
                arrow_color = self.mask_color_var.get() if self.mask_color_var.get() != DEFAULT_MASK_COLOR else self.theme.box_color
                base_w = max(3, min(10, int(round(max(self.original_image.width, self.original_image.height) * 0.004))))
                self._push_undo()
                self.arrows.append(ArrowAnnotation(x1=ox1, y1=oy1, x2=ox2, y2=oy2, color=arrow_color, width=base_w))
                self._clear_selection()
                self.selected_arrow_idx = len(self.arrows) - 1
                self._render(force_image=True)
            return

        # 打码工具初次框选：先放入 pending_rects 做半透明预览，确认后再变成正式打码
        left, top, right, bottom = normalize_shape_rect(ox1, oy1, ox2, oy2, self.mask_shape)
        if right - left >= 5 and bottom - top >= 5:
            self._push_undo()
            self.pending_rects.append((left, top, right, bottom))
            self._clear_selection()
            self.selected_pending_idx = len(self.pending_rects) - 1
            self._sync_pending_ui()
            self._render(force_image=True)

    def _get_processed_original(self) -> Image.Image:
        return render_composite_image(
            base_image=self.original_image,
            rects=self.rects,
            boxes=self.boxes,
            arrows=self.arrows,
            texts=self.texts,
            mode=self.mode_var.get(),
            color_hex=self.mask_color_var.get(),
            shape=self.mask_shape,
            coord_scale=1.0,
        )

    def _get_display_image(self, force_image: bool = False) -> Tuple[Image.Image, bool]:
        active_box_idx = (
            self.resizing_box_idx if self.resizing_box_idx is not None else self.moving_box_idx
        )
        cache_key = (
            self.mask_shape,
            self.mode_var.get(),
            self.mask_color_var.get(),
            tuple(self.rects),
            tuple(self.pending_rects),
            tuple(b.as_key() for b in self.boxes),
            active_box_idx,
            tuple(t.as_key() for t in self.texts),
            tuple(a.as_key() for a in self.arrows),
            self.disp_w,
            self.disp_h,
        )
        if not force_image and cache_key == self._rendered_img_cache_key and self._cached_display_pil is not None:
            return self._cached_display_pil, False

        disp_rects: List[Rect] = [self._get_disp_rect_bounds(rect) for rect in self.rects]
        masked = apply_shaped_masks(
            self._base_disp_image,
            disp_rects,
            mode=self.mode_var.get(),
            color_hex=self.mask_color_var.get(),
            shape=self.mask_shape,
        )
        with_boxes = draw_boxes_on_image(masked, self.boxes, coord_scale=self.scale)
        with_arrows = draw_arrows_on_image(with_boxes, self.arrows, coord_scale=self.scale)
        with_texts = draw_text_annotations_on_image(with_arrows, self.texts, coord_scale=self.scale)
        result = draw_translucent_rects_on_image(
            with_texts,
            self.pending_rects,
            shape=self.mask_shape,
            coord_scale=self.scale,
        )
        self._rendered_img_cache_key = cache_key
        self._cached_display_pil = result
        return result, True

    def _draw_close_button(self, bx1: int, by1: int, bx2: int, by2: int, hover: bool = False) -> None:
        size = min(bx2 - bx1, by2 - by1)
        if size < self.CLOSE_BTN_MIN:
            return
        icon = render_close_icon_cached(size=size, hover=hover)
        self._close_icons.append(icon)
        self.canvas.create_image(bx1, by1, anchor=tk.NW, image=icon, tags="mask_overlay")

    def _draw_corner_handles(self, dx1: float, dy1: float, dx2: float, dy2: float) -> None:
        for hx, hy in self._rect_corners(dx1, dy1, dx2, dy2).values():
            self.canvas.create_rectangle(
                hx - HANDLE_HALF_SIZE,
                hy - HANDLE_HALF_SIZE,
                hx + HANDLE_HALF_SIZE,
                hy + HANDLE_HALF_SIZE,
                fill="#FFFFFF",
                outline=self.theme.selected_box_color,
                width=2,
                tags="mask_overlay",
            )

    def _draw_empty_canvas_hint(self) -> None:
        return

    def _draw_pending_overlay_item(self, idx: int, rect: Rect) -> None:
        pdx1, pdy1, pdx2, pdy2 = self._get_disp_rect_bounds(rect)
        if idx == self.selected_pending_idx:
            self.canvas.create_rectangle(
                pdx1, pdy1, pdx2, pdy2,
                outline="#FFFFFF", width=2, dash=(4, 2), tags="mask_overlay"
            )
        p_bounds = self._get_pending_close_button_bounds(pdx1, pdy1, pdx2, pdy2)
        if p_bounds:
            self._draw_close_button(*p_bounds, hover=(idx == self.hover_pending_close_idx))

    def _redraw_overlays_only(self) -> None:
        self.canvas.delete("mask_overlay")
        self._close_icons.clear()
        self._draw_empty_canvas_hint()

        drawn_upper_btns: List[Tuple[int, int, int, int]] = []
        for idx in range(len(self.rects) - 1, -1, -1):
            btn_bounds = self._get_close_button_bounds(*self._get_disp_rect_bounds(self.rects[idx]))
            if btn_bounds and not self._is_close_button_occluded_by_upper(idx, btn_bounds, drawn_upper_btns):
                self._draw_close_button(*btn_bounds, hover=(idx == self.hover_close_idx))
                drawn_upper_btns.append(btn_bounds)

        for idx in range(len(self.pending_rects) - 1, -1, -1):
            self._draw_pending_overlay_item(idx, self.pending_rects[idx])

        if self.selected_box_idx is not None and 0 <= self.selected_box_idx < len(self.boxes):
            dx1, dy1, dx2, dy2 = self._get_box_disp_bounds(self.boxes[self.selected_box_idx])
            self.canvas.create_rectangle(
                dx1 - 2, dy1 - 2, dx2 + 2, dy2 + 2,
                outline=self.theme.selected_box_color, width=2, dash=(4, 2), tags="mask_overlay"
            )
            self._draw_corner_handles(dx1, dy1, dx2, dy2)

        if self.selected_text_idx is not None and 0 <= self.selected_text_idx < len(self.texts):
            dx1, dy1, dx2, dy2 = self._get_text_disp_bounds(self.texts[self.selected_text_idx])
            self.canvas.create_rectangle(
                dx1 - 3, dy1 - 3, dx2 + 3, dy2 + 3,
                outline=self.theme.selected_box_color, width=2, tags="mask_overlay"
            )
            self._draw_corner_handles(dx1 - 3, dy1 - 3, dx2 + 3, dy2 + 3)

        if self.selected_arrow_idx is not None and 0 <= self.selected_arrow_idx < len(self.arrows):
            arr = self.arrows[self.selected_arrow_idx]
            dx1, dy1 = int(round(arr.x1 * self.scale)), int(round(arr.y1 * self.scale))
            dx2, dy2 = int(round(arr.x2 * self.scale)), int(round(arr.y2 * self.scale))
            for px, py in ((dx1, dy1), (dx2, dy2)):
                self.canvas.create_oval(
                    px - 4, py - 4, px + 4, py + 4,
                    outline=self.theme.selected_box_color, fill="#FFFFFF", width=2, tags="mask_overlay"
                )

        self.canvas.tag_raise("mask_overlay")

    def _render(self, force_image: bool = False) -> None:
        total_items = len(self.rects) + len(self.boxes) + len(self.texts) + len(self.arrows)
        self.count_badge.set_text(f"已标注 {total_items} 处")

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
        if self.pending_rects:
            confirm = messagebox.askyesno(
                "仍有待确认的覆盖区域",
                f"当前还有 {len(self.pending_rects)} 处半透明区域未确认覆盖，是否先全部转为正式打码再复制？",
                parent=self.root,
            )
            if confirm:
                self._confirm_pending_rects()
        final_img = self._get_processed_original()
        try:
            ok = set_image_to_clipboard(final_img)
        except RuntimeError as exc:
            messagebox.showerror("复制失败", str(exc))
            return
        if not ok:
            messagebox.showerror("复制失败", "无法生成有效的剪贴板图像数据。")
            return
        tip = "打码后的图片已复制到剪贴板，去聊天框按 Ctrl+V 即可发送。"
        if not self.has_image:
            tip = "当前为示例样张，已复制到剪贴板，去聊天框按 Ctrl+V 即可发送。"
        messagebox.showinfo("已完成", tip)
        self.root.destroy()
