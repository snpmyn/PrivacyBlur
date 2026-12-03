import ctypes
import sys
import tkinter as tk
import tkinter.messagebox as messagebox
from ctypes import wintypes
from typing import Optional, Tuple

from PIL import Image

from core.clipboard_win import get_image_from_clipboard
from core.preferences import load_prefs
from editor_window import PrivacyEditorWindow

SPI_GETWORKAREA = 0x0030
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


def _create_empty_canvas_image(size: Tuple[int, int] = (960, 600)) -> Image.Image:
    """剪贴板与命令行均无图片时，生成空白底图直接进入主界面"""
    return Image.new("RGB", size, "#1E293B")


def load_source_image(arg_path: Optional[str], auto_clipboard: bool = False) -> Optional[Tuple[Image.Image, bool]]:
    """优先读取命令行图片路径；按配置决定无参数时是否读取剪贴板图片；无图时返回空白底图与 has_image=False"""
    if arg_path:
        try:
            with Image.open(arg_path) as img:
                return img.convert("RGB"), True
        except (OSError, ValueError) as exc:
            messagebox.showerror("打开失败", f"无法读取图片：{exc}")
            return None

    if auto_clipboard:
        clip_img = get_image_from_clipboard()
        if clip_img is not None:
            return clip_img, True

    return _create_empty_canvas_image(), False


def _center_window_with_fixed_width(root: tk.Tk) -> None:
    """将窗口宽高均设为可用工作区的 2/3 并水平垂直居中"""
    root.update_idletasks()
    work_left, work_top, work_w, work_h = _get_work_area(root)

    win_w = min(work_w, max(640, int(work_w * 2 / 3)))
    win_h = min(work_h, max(360, int(work_h * 2 / 3)))

    pos_x = work_left + max(0, (work_w - win_w) // 2)
    pos_y = work_top + max(0, (work_h - win_h) // 2)
    root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")


def main() -> None:
    _enable_windows_dpi_awareness()

    root = tk.Tk()
    root.withdraw()

    prefs = load_prefs()
    auto_clipboard = bool(prefs.get("auto_clipboard", False))
    img_arg = sys.argv[1] if len(sys.argv) > 1 else None
    loaded = load_source_image(img_arg, auto_clipboard=auto_clipboard)

    if loaded is None:
        root.destroy()
        return

    source_image, has_image = loaded
    PrivacyEditorWindow(root, source_image, detector=None, has_image=has_image)

    _center_window_with_fixed_width(root)
    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    main()
