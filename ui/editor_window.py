import tkinter as tk
from tkinter import messagebox
from typing import List, Optional, Tuple

from PIL import Image, ImageTk

from core.clipboard_win import set_image_to_clipboard
from core.image_processor import apply_privacy_masks
from core.ocr_detector import PrivacyDetector

Rect = Tuple[int, int, int, int]
BoxWithLabel = Tuple[int, int, int, int, str]


class PrivacyEditorWindow:
    def __init__(
            self,
            root: tk.Tk,
            source_image: Image.Image,
            detector: Optional[PrivacyDetector] = None,
    ) -> None:
        self.root = root
        self.root.title("一键隐私打码小工具（纯本地离线 · 不上传图片）")

        self.original_image = source_image.convert("RGB")
        self.detector = detector

        max_w, max_h = 1100, 720
        scale_w = max_w / max(1, self.original_image.width)
        scale_h = max_h / max(1, self.original_image.height)
        self.scale = min(1.0, scale_w, scale_h)

        self.disp_w = max(1, int(self.original_image.width * self.scale))
        self.disp_h = max(1, int(self.original_image.height * self.scale))

        self.rects: List[Rect] = []
        self.undo_stack: List[List[Rect]] = []

        self.mode_var = tk.StringVar(value="solid")
        self.show_boxes_var = tk.BooleanVar(value=True)
        self.drag_start: Optional[Tuple[int, int]] = None
        self.temp_rect_id: Optional[int] = None
        self.tk_img: Optional[ImageTk.PhotoImage] = None

        self._build_ui()
        self._run_auto_detect()
        self._render()

    def _build_ui(self) -> None:
        toolbar = tk.Frame(self.root, padx=10, pady=8, bg="#f4f5f7")
        toolbar.pack(fill=tk.X)

        tk.Label(toolbar, text="打码样式：", bg="#f4f5f7", font=("Microsoft YaHei", 10)).pack(side=tk.LEFT)
        for text, val in [("纯色块（最稳妥）", "solid"), ("马赛克", "mosaic"), ("高斯模糊", "blur")]:
            tk.Radiobutton(
                toolbar,
                text=text,
                variable=self.mode_var,
                value=val,
                bg="#f4f5f7",
                font=("Microsoft YaHei", 9),
                command=self._render,
            ).pack(side=tk.LEFT, padx=4)

        tk.Checkbutton(
            toolbar,
            text="显示识别框",
            variable=self.show_boxes_var,
            bg="#f4f5f7",
            font=("Microsoft YaHei", 9),
            command=self._render,
        ).pack(side=tk.LEFT, padx=(12, 4))

        tk.Button(
            toolbar,
            text="撤销",
            font=("Microsoft YaHei", 9),
            command=self._undo,
        ).pack(side=tk.LEFT, padx=4)

        tk.Button(
            toolbar,
            text="清空全部",
            font=("Microsoft YaHei", 9),
            command=self._clear_all,
        ).pack(side=tk.LEFT, padx=4)

        tk.Button(
            toolbar,
            text="一键复制到剪贴板",
            bg="#1677ff",
            fg="white",
            font=("Microsoft YaHei", 10, "bold"),
            padx=12,
            command=self._copy_and_close,
        ).pack(side=tk.RIGHT)

        tip = tk.Label(
            self.root,
            text="操作提示：鼠标按住拖动可手动补打码框；单击红色识别框可移除误标；完成后点右上角直接复制发给别人。",
            fg="#555555",
            font=("Microsoft YaHei", 9),
            pady=4,
        )
        tip.pack(fill=tk.X)

        self.canvas = tk.Canvas(
            self.root,
            width=self.disp_w,
            height=self.disp_h,
            bg="#222222",
            highlightthickness=0,
        )
        self.canvas.pack(padx=10, pady=(0, 10))

        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)

    def _run_auto_detect(self) -> None:
        if not self.detector:
            return
        detected: List[BoxWithLabel] = self.detector.detect(self.original_image)
        self.rects = [(x1, y1, x2, y2) for (x1, y1, x2, y2, _) in detected]

    def _push_undo(self) -> None:
        self.undo_stack.append(list(self.rects))

    def _undo(self) -> None:
        if not self.undo_stack:
            return
        self.rects = self.undo_stack.pop()
        self._render()

    def _clear_all(self) -> None:
        if not self.rects:
            return
        self._push_undo()
        self.rects = []
        self._render()

    def _to_orig_coords(self, cx: int, cy: int) -> Tuple[int, int]:
        ox = int(max(0, min(self.original_image.width, cx / self.scale)))
        oy = int(max(0, min(self.original_image.height, cy / self.scale)))
        return ox, oy

    def _find_clicked_rect_index(self, ox: int, oy: int) -> int:
        for idx in range(len(self.rects) - 1, -1, -1):
            x1, y1, x2, y2 = self.rects[idx]
            left, right = sorted((x1, x2))
            top, bottom = sorted((y1, y2))
            if left <= ox <= right and top <= oy <= bottom:
                return idx
        return -1

    def _on_mouse_down(self, event: "tk.Event[tk.Canvas]") -> None:
        self.drag_start = (event.x, event.y)
        if self.temp_rect_id:
            self.canvas.delete(self.temp_rect_id)
            self.temp_rect_id = None

    def _on_mouse_drag(self, event: "tk.Event[tk.Canvas]") -> None:
        if not self.drag_start:
            return
        x0, y0 = self.drag_start
        x1 = max(0, min(self.disp_w, event.x))
        y1 = max(0, min(self.disp_h, event.y))
        if self.temp_rect_id:
            self.canvas.coords(self.temp_rect_id, x0, y0, x1, y1)
        else:
            self.temp_rect_id = self.canvas.create_rectangle(
                x0, y0, x1, y1, outline="#ff4d4f", width=2, dash=(4, 2)
            )

    def _on_mouse_up(self, event: "tk.Event[tk.Canvas]") -> None:
        if not self.drag_start:
            return
        x0, y0 = self.drag_start
        x1 = max(0, min(self.disp_w, event.x))
        y1 = max(0, min(self.disp_h, event.y))
        self.drag_start = None

        if self.temp_rect_id:
            self.canvas.delete(self.temp_rect_id)
            self.temp_rect_id = None

        if abs(x1 - x0) < 6 and abs(y1 - y0) < 6:
            ox, oy = self._to_orig_coords(x0, y0)
            hit_idx = self._find_clicked_rect_index(ox, oy)
            if hit_idx != -1:
                self._push_undo()
                self.rects.pop(hit_idx)
                self._render()
            return

        ox1, oy1 = self._to_orig_coords(x0, y0)
        ox2, oy2 = self._to_orig_coords(x1, y1)
        left, right = sorted((ox1, ox2))
        top, bottom = sorted((oy1, oy2))
        if right - left >= 5 and bottom - top >= 5:
            self._push_undo()
            self.rects.append((left, top, right, bottom))
            self._render()

    def _get_processed_original(self) -> Image.Image:
        return apply_privacy_masks(
            self.original_image,
            self.rects,
            mode=self.mode_var.get(),
        )

    def _render(self) -> None:
        processed = self._get_processed_original()
        display_img = processed.resize((self.disp_w, self.disp_h), Image.Resampling.BILINEAR)
        self.tk_img = ImageTk.PhotoImage(display_img)

        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor=tk.NW, image=self.tk_img)

        if self.show_boxes_var.get():
            for (x1, y1, x2, y2) in self.rects:
                dx1 = int(min(x1, x2) * self.scale)
                dy1 = int(min(y1, y2) * self.scale)
                dx2 = int(max(x1, x2) * self.scale)
                dy2 = int(max(y1, y2) * self.scale)
                self.canvas.create_rectangle(dx1, dy1, dx2, dy2, outline="#ff4d4f", width=2)

    def _copy_and_close(self) -> None:
        final_img = self._get_processed_original()
        set_image_to_clipboard(final_img)
        messagebox.showinfo("已完成", "打码后的图片已复制到剪贴板，去聊天框按 Ctrl+V 即可发送。")
        self.root.destroy()
