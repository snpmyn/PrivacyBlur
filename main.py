import ctypes
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional

from PIL import Image

from core.clipboard_win import get_image_from_clipboard
from core.ocr_detector import PrivacyDetector
from ui.editor_window import PrivacyEditorWindow


def _enable_windows_dpi_awareness() -> None:
    """开启 Windows DPI 感知，避免高分屏下界面与圆角控件发虚"""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return

    shcore = getattr(windll, "shcore", None)
    if shcore is not None and hasattr(shcore, "SetProcessDpiAwareness"):
        try:
            shcore.SetProcessDpiAwareness(1)
            return
        except OSError:
            pass

    user32 = getattr(windll, "user32", None)
    if user32 is not None and hasattr(user32, "SetProcessDPIAware"):
        try:
            user32.SetProcessDPIAware()
        except OSError:
            pass


def load_source_image(arg_path: Optional[str]) -> Optional[Image.Image]:
    """优先读取命令行图片路径；否则读取剪贴板图片；若无则提供本地选图兜底"""
    if arg_path:
        try:
            return Image.open(arg_path).convert("RGB")
        except (OSError, ValueError) as exc:
            messagebox.showerror("打开失败", f"无法读取图片：{exc}")
            return None

    clip_img = get_image_from_clipboard()
    if clip_img is not None:
        return clip_img

    pick = messagebox.askyesno(
        "剪贴板中没有图片",
        "当前剪贴板里没有检测到图片。\n\n是否从本地选择一个图片文件进行打码？",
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
        return Image.open(file_path).convert("RGB")
    except (OSError, ValueError) as exc:
        messagebox.showerror("打开失败", f"无法读取图片：{exc}")
        return None


def main() -> None:
    _enable_windows_dpi_awareness()

    root = tk.Tk()
    root.withdraw()

    img_arg = sys.argv[1] if len(sys.argv) > 1 else None
    source_image = load_source_image(img_arg)

    if source_image is None:
        root.destroy()
        return

    detector = PrivacyDetector()
    PrivacyEditorWindow(root, source_image, detector=detector)

    # 先完成控件布局与首帧渲染，再显示完整窗口，避免先闪现小框再变大
    root.update_idletasks()
    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    main()
