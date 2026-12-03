import tkinter as tk
from typing import Callable, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk


def _load_toast_font(size: int = 12) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for font_name in ("msyh.ttc", "simhei.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(font_name, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _parse_rgb(hex_color: str, fallback: Tuple[int, int, int]) -> Tuple[int, int, int]:
    s = hex_color.strip().lstrip("#")
    if len(s) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in s):
        return int(s[:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return fallback


class ToastBanner:
    """非阻塞轻提示：相对目标控件（图片区域）水平垂直居中，带圆角、投影与光晕，停留约 1~1.5 秒自动关闭。"""

    def __init__(
            self,
            parent: tk.Misc,
            anchor_widget: Optional[tk.Misc] = None,
            duration_ms: int = 1300,
            glow_hex: str = "#FF7A59",
    ) -> None:
        self.parent = parent
        self.anchor_widget = anchor_widget
        self.duration_ms = max(1000, min(1500, int(duration_ms)))
        self.glow_hex = glow_hex
        self._after_id: Optional[str] = None
        self._win: Optional[tk.Toplevel] = None
        self._canvas: Optional[tk.Canvas] = None
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._key_color: str = "#010203"

    def set_anchor_widget(self, widget: Optional[tk.Misc]) -> None:
        self.anchor_widget = widget

    def show(self, message: str, on_closed: Optional[Callable[[], None]] = None) -> None:
        self._cancel_timer()
        root = self.parent.winfo_toplevel()
        try:
            if not root.winfo_exists():
                return
            root.update_idletasks()
        except tk.TclError:
            return

        rendered_img = self._render_toast_image(message)
        if rendered_img is None:
            return

        self._ensure_widget(root, rendered_img.width, rendered_img.height)
        if self._win is None or self._canvas is None:
            return

        try:
            photo = ImageTk.PhotoImage(rendered_img)
            self._photo = photo
            w, h = rendered_img.width, rendered_img.height
            self._canvas.configure(width=w, height=h)
            self._canvas.delete("toast_img")
            self._canvas.create_image(0, 0, anchor=tk.NW, image=photo, tags="toast_img")

            x, y = self._compute_centered_xy(root, w, h)
            self._win.geometry(f"{w}x{h}+{x}+{y}")
            self._win.deiconify()
            self._win.lift()
            self._after_id = root.after(
                self.duration_ms,
                lambda: self._hide_and_finish(on_closed),
            )
        except tk.TclError:
            self._cleanup_handles()

    def _render_toast_image(self, message: str) -> Optional[Image.Image]:
        try:
            font = _load_toast_font(12)
            probe_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
            bbox = probe_draw.textbbox((0, 0), message, font=font)
            text_w: int = max(1, int(bbox[2] - bbox[0]))
            text_h: int = max(1, int(bbox[3] - bbox[1]))

            pad_x: int = 22
            pad_y: int = 12
            card_w: int = int(text_w + pad_x * 2)
            card_h: int = int(text_h + pad_y * 2)
            radius: int = int(min(14, max(8, card_h // 2)))

            # 光晕 + 阴影外扩边距
            effect_pad: int = 18
            shadow_dx: int = 0
            shadow_dy: int = 5
            canvas_w: int = int(card_w + effect_pad * 2)
            canvas_h: int = int(card_h + effect_pad * 2)

            # 1. 外侧光晕层
            glow_rgb = _parse_rgb(self.glow_hex, (255, 122, 89))
            glow_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
            glow_draw = ImageDraw.Draw(glow_layer)
            gx1: int = int(effect_pad)
            gy1: int = int(effect_pad)
            gx2: int = int(gx1 + card_w)
            gy2: int = int(gy1 + card_h)
            glow_draw.rounded_rectangle(
                [gx1 - 2, gy1 - 2, gx2 + 2, gy2 + 2],
                radius=int(radius + 2),
                fill=(glow_rgb[0], glow_rgb[1], glow_rgb[2], 125),
            )
            glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=9))

            # 2. 底部投影层
            shadow_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
            shadow_draw = ImageDraw.Draw(shadow_layer)
            shadow_draw.rounded_rectangle(
                [gx1 + shadow_dx, gy1 + shadow_dy, gx2 + shadow_dx, gy2 + shadow_dy],
                radius=radius,
                fill=(15, 23, 42, 115),
            )
            shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=6))

            # 3. 圆角主体 + 浅光晕描边 + 居中文字
            body_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
            body_draw = ImageDraw.Draw(body_layer)
            body_draw.rounded_rectangle(
                [gx1, gy1, gx2, gy2],
                radius=radius,
                fill=(30, 41, 59, 248),
                outline=(glow_rgb[0], glow_rgb[1], glow_rgb[2], 210),
                width=2,
            )

            tx = float(gx1) + (float(card_w) - float(text_w)) / 2.0 - float(bbox[0])
            ty = float(gy1) + (float(card_h) - float(text_h)) / 2.0 - float(bbox[1])
            body_draw.text((tx, ty), message, fill=(255, 255, 255, 255), font=font)

            composed = Image.alpha_composite(glow_layer, shadow_layer)
            composed = Image.alpha_composite(composed, body_layer)

            # Windows 透明色键合成，保留圆角外缘透明感
            key_rgb = _parse_rgb(self._key_color, (1, 2, 3))
            bg_opaque = Image.new("RGB", (canvas_w, canvas_h), key_rgb)
            bg_opaque.paste(composed.convert("RGB"), mask=composed.split()[3])
            return bg_opaque
        except (OSError, ValueError, TypeError):
            return None

    def _ensure_widget(self, root: tk.Misc, width: int, height: int) -> None:
        if self._win is not None:
            try:
                if self._win.winfo_exists() and self._canvas is not None and self._canvas.winfo_exists():
                    return
            except tk.TclError:
                self._win = None
                self._canvas = None

        try:
            win = tk.Toplevel(root)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg=self._key_color)
            try:
                win.wm_attributes("-transparentcolor", self._key_color)
            except tk.TclError:
                pass
            win.withdraw()

            canvas = tk.Canvas(
                win,
                width=width,
                height=height,
                bg=self._key_color,
                bd=0,
                highlightthickness=0,
            )
            canvas.pack(fill=tk.BOTH, expand=True)

            self._win = win
            self._canvas = canvas
        except tk.TclError:
            self._win = None
            self._canvas = None

    def _compute_centered_xy(self, root: tk.Misc, win_w: int, win_h: int) -> Tuple[int, int]:
        target = self.anchor_widget
        has_target_geom = False
        tx, ty, tw, th = 0, 0, 0, 0
        if target is not None:
            try:
                if target.winfo_exists():
                    target.update_idletasks()
                    tw = int(target.winfo_width())
                    th = int(target.winfo_height())
                    if tw > 1 and th > 1:
                        tx = int(target.winfo_rootx())
                        ty = int(target.winfo_rooty())
                        has_target_geom = True
            except tk.TclError:
                has_target_geom = False

        if not has_target_geom:
            tx = int(root.winfo_rootx())
            ty = int(root.winfo_rooty())
            tw = int(max(win_w, root.winfo_width()))
            th = int(max(win_h, root.winfo_height()))

        center_x: int = tx + tw // 2
        center_y: int = ty + th // 2
        return int(center_x - win_w // 2), int(center_y - win_h // 2)

    def _hide_and_finish(self, on_closed: Optional[Callable[[], None]]) -> None:
        self._after_id = None
        if self._win is not None:
            try:
                if self._win.winfo_exists():
                    self._win.withdraw()
            except tk.TclError:
                pass
        if callable(on_closed):
            on_closed()

    def _cancel_timer(self) -> None:
        if self._after_id is not None:
            root = self.parent.winfo_toplevel()
            try:
                root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _cleanup_handles(self) -> None:
        self._after_id = None
        self._photo = None
        self._win = None
        self._canvas = None

    def close(self) -> None:
        self._cancel_timer()
        if self._win is not None:
            try:
                if self._win.winfo_exists():
                    self._win.destroy()
            except tk.TclError:
                pass
        self._cleanup_handles()
