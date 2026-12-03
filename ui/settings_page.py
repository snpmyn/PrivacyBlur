import tkinter as tk
import tkinter.messagebox as messagebox
from typing import Any, Callable, Dict, Optional, Tuple

from ui.theme import DEFAULT_THEME, EditorTheme


class SettingsPage(tk.Frame):
    """与深色画布区域严格贴合的内嵌设置页面。"""

    def __init__(
            self,
            parent: tk.Misc,
            current_shape: str,
            current_mode: str,
            current_color: str,
            current_auto_ocr: bool,
            shape_labels: Dict[str, str],
            mode_labels: Dict[str, str],
            color_options: Tuple[Tuple[str, str], ...],
            defaults: Dict[str, Any],
            valid_hex_fn: Callable[[str], bool],
            on_finish: Callable[[Optional[Dict[str, Any]]], None],
            theme: EditorTheme = DEFAULT_THEME,
            current_auto_clipboard: bool = False,
    ) -> None:
        super().__init__(parent, bg=theme.bg_app, bd=0, highlightthickness=0)
        self._defaults = defaults
        self._valid_hex_fn = valid_hex_fn
        self._on_finish = on_finish
        self._theme = theme

        filtered_options = tuple(
            (label, hex_val.upper())
            for label, hex_val in color_options
            if hex_val.strip().upper() != "#FFFFFF" and label.strip() != "白色"
        )
        normalized_color = current_color.strip().upper()
        if not normalized_color.startswith("#"):
            normalized_color = f"#{normalized_color}"
        if normalized_color == "#FFFFFF":
            normalized_color = str(defaults.get("mask_color", "#EAB308")).upper()

        self._shape_var = tk.StringVar(value=current_shape)
        self._mode_var = tk.StringVar(value=current_mode)
        self._color_var = tk.StringVar(value=normalized_color)
        self._auto_ocr_var = tk.BooleanVar(value=current_auto_ocr)
        self._auto_clipboard_var = tk.BooleanVar(value=current_auto_clipboard)

        self._card = tk.Frame(
            self,
            bg=theme.bg_card,
            padx=22,
            pady=18,
            highlightthickness=1,
            highlightbackground=theme.canvas_border,
        )
        self._card.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        self._add_section_title(self._card, "打码形状")
        shape_row = tk.Frame(self._card, bg=theme.bg_card)
        shape_row.pack(fill=tk.X, pady=(0, 12))
        for key, label in shape_labels.items():
            tk.Radiobutton(
                shape_row,
                text=label,
                variable=self._shape_var,
                value=key,
                bg=theme.bg_card,
                fg=theme.text_primary,
                selectcolor="#FFF1D6",
                activebackground=theme.bg_card,
                font=("Microsoft YaHei", 10),
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 14))

        self._add_section_title(self._card, "打码方式")
        mode_row = tk.Frame(self._card, bg=theme.bg_card)
        mode_row.pack(fill=tk.X, pady=(0, 12))
        for key, label in mode_labels.items():
            tk.Radiobutton(
                mode_row,
                text=label,
                variable=self._mode_var,
                value=key,
                bg=theme.bg_card,
                fg=theme.text_primary,
                selectcolor="#FFF1D6",
                activebackground=theme.bg_card,
                font=("Microsoft YaHei", 10),
                cursor="hand2",
                command=self._sync_color_section_visibility,
            ).pack(side=tk.LEFT, padx=(0, 16))

        self._color_section = tk.Frame(self._card, bg=theme.bg_card)
        self._add_section_title(self._color_section, "打码颜色")
        color_row = tk.Frame(self._color_section, bg=theme.bg_card)
        color_row.pack(fill=tk.X, pady=(0, 6))
        for label, hex_val in filtered_options:
            tk.Radiobutton(
                color_row,
                text=f"{label} ({hex_val})",
                variable=self._color_var,
                value=hex_val,
                bg=theme.bg_card,
                fg=theme.text_primary,
                selectcolor="#FFF1D6",
                activebackground=theme.bg_card,
                font=("Microsoft YaHei", 10),
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 10))

        custom_row = tk.Frame(self._color_section, bg=theme.bg_card)
        custom_row.pack(fill=tk.X, pady=(2, 12))
        tk.Label(
            custom_row,
            text="自定义色值：",
            bg=theme.bg_card,
            fg=theme.text_muted,
            font=("Microsoft YaHei", 10),
        ).pack(side=tk.LEFT)
        tk.Entry(
            custom_row,
            textvariable=self._color_var,
            width=12,
            font=("Consolas", 10),
            relief=tk.SOLID,
            bd=1,
        ).pack(side=tk.LEFT, padx=6)

        self._ocr_section = tk.Frame(self._card, bg=theme.bg_card)
        self._ocr_section.pack(fill=tk.X)
        self._add_section_title(self._ocr_section, "隐私识别与启动")
        tk.Checkbutton(
            self._ocr_section,
            text="打开或截图后自动执行 OCR 敏感信息检测",
            variable=self._auto_ocr_var,
            bg=theme.bg_card,
            fg=theme.text_primary,
            selectcolor="#FFF1D6",
            activebackground=theme.bg_card,
            font=("Microsoft YaHei", 10),
            cursor="hand2",
        ).pack(anchor="w", pady=(0, 6))
        tk.Checkbutton(
            self._ocr_section,
            text="启动时自动读取剪贴板中的图片",
            variable=self._auto_clipboard_var,
            bg=theme.bg_card,
            fg=theme.text_primary,
            selectcolor="#FFF1D6",
            activebackground=theme.bg_card,
            font=("Microsoft YaHei", 10),
            cursor="hand2",
        ).pack(anchor="w", pady=(0, 14))

        footer = tk.Frame(self._card, bg=theme.bg_card)
        footer.pack(fill=tk.X)

        tk.Button(
            footer,
            text="恢复默认",
            bg="#FFF3E0",
            fg=theme.text_muted,
            relief=tk.FLAT,
            font=("Microsoft YaHei", 10),
            padx=12,
            pady=5,
            cursor="hand2",
            command=self._reset_defaults,
        ).pack(side=tk.LEFT)

        tk.Button(
            footer,
            text="保存",
            bg="#059669",
            activebackground="#047857",
            fg="#FFFFFF",
            activeforeground="#FFFFFF",
            relief=tk.FLAT,
            font=("Microsoft YaHei", 10, "bold"),
            padx=16,
            pady=5,
            cursor="hand2",
            command=self.save,
        ).pack(side=tk.RIGHT, padx=(8, 0))

        tk.Button(
            footer,
            text="取消",
            bg="#FFF3E0",
            fg=theme.text_muted,
            relief=tk.FLAT,
            font=("Microsoft YaHei", 10),
            padx=14,
            pady=5,
            cursor="hand2",
            command=self.cancel,
        ).pack(side=tk.RIGHT)

        self._sync_color_section_visibility()

    def _add_section_title(self, parent: tk.Misc, title: str) -> None:
        tk.Label(
            parent,
            text=title,
            bg=self._theme.bg_card,
            fg=self._theme.text_primary,
            font=("Microsoft YaHei", 10, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 4))

    def _sync_color_section_visibility(self) -> None:
        if self._mode_var.get() == "solid":
            if not self._color_section.winfo_manager():
                self._color_section.pack(fill=tk.X, before=self._ocr_section)
        elif self._color_section.winfo_manager():
            self._color_section.pack_forget()
        self.update_idletasks()

    def _reset_defaults(self) -> None:
        self._shape_var.set(self._defaults["mask_shape"])
        self._mode_var.set(self._defaults["mask_mode"])
        self._color_var.set(self._defaults["mask_color"])
        self._auto_ocr_var.set(bool(self._defaults["auto_ocr"]))
        self._auto_clipboard_var.set(bool(self._defaults.get("auto_clipboard", False)))
        self._sync_color_section_visibility()

    def cancel(self) -> None:
        self._on_finish(None)

    def save(self) -> None:
        raw_color = self._color_var.get().strip()
        if not raw_color.startswith("#"):
            raw_color = f"#{raw_color}"
        if not self._valid_hex_fn(raw_color):
            messagebox.showwarning("颜色格式无效", "请输入 6 位十六进制颜色，例如 #000000", parent=self)
            return
        self._on_finish(
            {
                "mask_shape": self._shape_var.get(),
                "mask_mode": self._mode_var.get(),
                "mask_color": raw_color.upper(),
                "auto_ocr": bool(self._auto_ocr_var.get()),
                "auto_clipboard": bool(self._auto_clipboard_var.get()),
            }
        )
