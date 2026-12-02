import sys
import tkinter as tk
from tkinter import messagebox
from typing import Optional

from PIL import Image

from core.clipboard_win import get_image_from_clipboard
from core.ocr_detector import PrivacyDetector
from ui.editor_window import PrivacyEditorWindow


def load_source_image(arg_path: Optional[str]) -> Optional[Image.Image]:
    if arg_path:
        try:
            return Image.open(arg_path).convert("RGB")
        except Exception as exc:
            messagebox.showerror("打开失败", f"无法读取图片：{exc}")
            return None
    return get_image_from_clipboard()


def main() -> None:
    root = tk.Tk()
    root.withdraw()

    img_arg = sys.argv[1] if len(sys.argv) > 1 else None
    source_image = load_source_image(img_arg)

    if source_image is None:
        messagebox.showwarning(
            "没有检测到图片",
            "剪贴板里暂时没有图片。\n\n请先用截图工具截一张图（或复制图片文件），再运行本程序；\n也可以在命令行传入图片路径：python main.py 图片.png",
        )
        root.destroy()
        return

    detector = PrivacyDetector()
    root.deiconify()
    PrivacyEditorWindow(root, source_image, detector=detector)
    root.mainloop()


if __name__ == "__main__":
    main()
