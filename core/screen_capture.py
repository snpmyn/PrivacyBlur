import ctypes
import tkinter as tk
from typing import Optional, Tuple

from PIL import Image, ImageGrab

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


def _get_virtual_screen_rect() -> Tuple[int, int, int, int]:
    """获取 Windows 虚拟屏幕范围 (left, top, width, height)，兼容多屏"""
    windll = getattr(ctypes, "windll", None)
    user32 = getattr(windll, "user32", None) if windll is not None else None
    if user32 is not None and hasattr(user32, "GetSystemMetrics"):
        try:
            x = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
            y = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
            w = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
            h = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
            if w > 0 and h > 0:
                return x, y, w, h
        except OSError:
            pass
    return 0, 0, 1920, 1080


class _RegionSelector:
    """全屏遮罩框选器：左键拖动选区，松开完成截图，Esc 或右键取消"""

    BOX_COLOR = "#F97316"

    def __init__(self, parent: tk.Misc, vx: int, vy: int, vw: int, vh: int) -> None:
        self.vx = vx
        self.vy = vy
        self.vw = vw
        self.vh = vh
        self.selected_bbox: Optional[Tuple[int, int, int, int]] = None
        self._pending_xy: Optional[Tuple[int, int]] = None
        self._drag_after_id: Optional[str] = None
        self._closed = False

        self.top = tk.Toplevel(parent)
        self.top.overrideredirect(True)
        self.top.geometry(f"{vw}x{vh}+{vx}+{vy}")
        self.top.attributes("-topmost", True)
        self.top.attributes("-alpha", 0.35)
        self.top.configure(bg="#0F172A")

        self.canvas = tk.Canvas(
            self.top,
            width=vw,
            height=vh,
            bg="#0F172A",
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.start_x: Optional[int] = None
        self.start_y: Optional[int] = None
        self.rect_id: Optional[int] = None

        self.tip_id = self.canvas.create_text(
            vw // 2,
            36,
            text="拖动鼠标框选要打码的区域  ·  按 Esc 或右键取消",
            fill="#FFFFFF",
            font=("Microsoft YaHei", 13, "bold"),
        )

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<ButtonPress-3>", lambda _e: self._cancel())
        self.top.bind("<Escape>", lambda _e: self._cancel())

    def _cancel_scheduled_drag(self) -> None:
        self._pending_xy = None
        if self._drag_after_id is not None:
            try:
                self.top.after_cancel(self._drag_after_id)
            except tk.TclError:
                pass
            self._drag_after_id = None

    def _on_press(self, event: "tk.Event[tk.Canvas]") -> None:
        self._cancel_scheduled_drag()
        self.start_x = int(event.x)
        self.start_y = int(event.y)
        if self.rect_id is not None:
            self.canvas.delete(self.rect_id)
            self.rect_id = None

    def _on_drag(self, event: "tk.Event[tk.Canvas]") -> None:
        if self._closed or self.start_x is None or self.start_y is None:
            return
        cur_x = max(0, min(self.vw, int(event.x)))
        cur_y = max(0, min(self.vh, int(event.y)))
        self._pending_xy = (cur_x, cur_y)
        if self._drag_after_id is None:
            try:
                self._drag_after_id = self.top.after_idle(self._flush_drag)
            except tk.TclError:
                self._drag_after_id = None

    def _flush_drag(self) -> None:
        self._drag_after_id = None
        if self._closed or self._pending_xy is None or self.start_x is None or self.start_y is None:
            return
        cur_x, cur_y = self._pending_xy
        self._pending_xy = None

        if self.rect_id is None:
            self.rect_id = self.canvas.create_rectangle(
                self.start_x,
                self.start_y,
                cur_x,
                cur_y,
                outline=self.BOX_COLOR,
                width=2,
            )
        else:
            self.canvas.coords(self.rect_id, self.start_x, self.start_y, cur_x, cur_y)

    def _on_release(self, event: "tk.Event[tk.Canvas]") -> None:
        self._cancel_scheduled_drag()
        if self.start_x is None or self.start_y is None:
            return
        end_x = max(0, min(self.vw, int(event.x)))
        end_y = max(0, min(self.vh, int(event.y)))

        x1, x2 = sorted((self.start_x, end_x))
        y1, y2 = sorted((self.start_y, end_y))
        self.start_x = None
        self.start_y = None

        if (x2 - x1) < 8 or (y2 - y1) < 8:
            self._cancel()
            return

        self.selected_bbox = (self.vx + x1, self.vy + y1, self.vx + x2, self.vy + y2)
        self._close()

    def _cancel(self) -> None:
        self.selected_bbox = None
        self._close()

    def _close(self) -> None:
        self._closed = True
        self._cancel_scheduled_drag()
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        try:
            self.top.destroy()
        except tk.TclError:
            pass

    def wait_for_bbox(self) -> Optional[Tuple[int, int, int, int]]:
        self.top.update_idletasks()
        try:
            self.top.grab_set()
        except tk.TclError:
            pass
        self.top.focus_force()
        self.top.wait_window(self.top)
        return self.selected_bbox


def _grab_bbox_rgb(bbox: Tuple[int, int, int, int]) -> Optional[Image.Image]:
    try:
        shot = ImageGrab.grab(bbox=bbox, all_screens=True)
    except TypeError:
        shot = ImageGrab.grab(bbox=bbox)
    except OSError:
        return None
    if shot.width <= 0 or shot.height <= 0:
        return None
    return shot.convert("RGB")


def capture_screen_region(
        root: tk.Tk, hide_window: Optional[tk.Misc] = None
) -> Optional[Image.Image]:
    """隐藏指定窗口后让用户框选屏幕区域，返回截取的 RGB 图片；取消则返回 None"""
    was_withdrawn = False
    if hide_window is not None:
        try:
            was_withdrawn = bool(hide_window.winfo_ismapped()) is False
            if not was_withdrawn:
                hide_window.withdraw()
                hide_window.update_idletasks()
        except tk.TclError:
            pass

    vx, vy, vw, vh = _get_virtual_screen_rect()
    selector = _RegionSelector(root, vx, vy, vw, vh)
    bbox = selector.wait_for_bbox()

    captured: Optional[Image.Image] = None
    if bbox is not None:
        captured = _grab_bbox_rgb(bbox)

    if hide_window is not None and not was_withdrawn:
        try:
            hide_window.deiconify()
            hide_window.update_idletasks()
        except tk.TclError:
            pass

    return captured
