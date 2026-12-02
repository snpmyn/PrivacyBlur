import ctypes
import sys
import tkinter as tk
from ctypes import wintypes
from tkinter import filedialog, messagebox
from typing import Optional, Tuple

from PIL import Image

from core.clipboard_win import get_image_from_clipboard
from core.ocr_detector import PrivacyDetector
from core.screen_capture import capture_screen_region
from ui.editor_window import PrivacyEditorWindow

SPI_GETWORKAREA = 0x0030
# DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


def _enable_windows_dpi_awareness() -> None:
    """启用 Windows Per-Monitor v2 DPI 感知，回退到传统 DPI 感知"""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return

    user32 = getattr(windll, "user32", None)
    if user32 is not None and hasattr(user32, "SetProcessDpiAwarenessContext"):
        try:
            if user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
                return
        except (OSError, ValueError):
            pass

    shcore = getattr(windll, "shcore", None)
    if shcore is not None and hasattr(shcore, "SetProcessDpiAwareness"):
        try:
            shcore.SetProcessDpiAwareness(2)
            return
        except OSError:
            pass

    if user32 is not None and hasattr(user32, "SetProcessDPIAware"):
        try:
            user32.SetProcessDPIAware()
        except OSError:
            pass


def _get_work_area(root: tk.Tk) -> Tuple[int, int, int, int]:
    """返回可用工作区 (left, top, width, height)，自动避开任务栏"""
    windll = getattr(ctypes, "windll", None)
    user32 = getattr(windll, "user32", None) if windll is not None else None
    if user32 is not None and hasattr(user32, "SystemParametersInfoW"):
        rect = wintypes.RECT()
        ok = user32.SystemParametersInfoW(
            SPI_GETWORKAREA,
            0,
            ctypes.byref(rect),
            0,
        )
        if ok:
            work_w = max(1, rect.right - rect.left)
            work_h = max(1, rect.bottom - rect.top)
            return rect.left, rect.top, work_w, work_h

    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def load_source_image(root: tk.Tk, arg_path: Optional[str]) -> Optional[Image.Image]:
    """优先读取命令行图片路径；否则读取剪贴板图片；若无则提供截图或本地选图"""
    if arg_path:
        try:
            with Image.open(arg_path) as img:
                return img.convert("RGB")
        except (OSError, ValueError) as exc:
            messagebox.showerror("打开失败", f"无法读取图片：{exc}")
            return None

    clip_img = get_image_from_clipboard()
    if clip_img is not None:
        return clip_img

    capture_now = messagebox.askyesno(
        "剪贴板中没有图片",
        "当前剪贴板里没有检测到图片\n\n是否现在框选屏幕截图进行打码？",
    )
    if capture_now:
        captured = capture_screen_region(root)
        if captured is not None:
            return captured

    pick = messagebox.askyesno(
        "选择本地图片",
        "是否从本地选择一个图片文件进行打码？",
    )
    if not pick:
        return None

    file_path = filedialog.askopenfilename(
        title="选择要打码的图片",
        filetypes=[
            ("图片文件", "*.png *.jpg *.jpeg *.webp *.bmp"),
            ("所有文件", "*.*"),
        ],
    )
    if not file_path:
        return None

    try:
        with Image.open(file_path) as img:
            return img.convert("RGB")
    except (OSError, ValueError) as exc:
        messagebox.showerror("打开失败", f"无法读取图片：{exc}")
        return None


def _center_window_with_fixed_width(root: tk.Tk) -> None:
    """将窗口宽度设为可用工作区的 2/3，高度自适应内容并水平垂直居中"""
    root.update_idletasks()
    work_left, work_top, work_w, work_h = _get_work_area(root)

    win_w = min(work_w, max(640, int(work_w * 2 / 3)))
    root.geometry(f"{win_w}x1")
    root.update_idletasks()
    win_h = min(work_h, max(360, root.winfo_reqheight()))

    pos_x = work_left + max(0, (work_w - win_w) // 2)
    pos_y = work_top + max(0, (work_h - win_h) // 2)
    root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")


def main() -> None:
    _enable_windows_dpi_awareness()

    root = tk.Tk()
    root.withdraw()

    img_arg = sys.argv[1] if len(sys.argv) > 1 else None
    source_image = load_source_image(root, img_arg)

    if source_image is None:
        root.destroy()
        return

    detector = PrivacyDetector()
    PrivacyEditorWindow(root, source_image, detector=detector)

    _center_window_with_fixed_width(root)
    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    main()
