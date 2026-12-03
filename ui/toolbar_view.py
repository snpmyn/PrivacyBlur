import tkinter as tk
from typing import Any, Callable, Dict, List

from ui.theme import EditorTheme, _adjust_hex, pick_contrasting_fg_hex
from ui.widgets import RoundedPillButton, ToolbarDivider, render_rounded_card_cached


class EditorToolbar:
    """封装主编辑器的顶部工具栏、打码样式预览与锁定状态。"""

    ACTION_BUTTON_HEIGHT = 34
    ACTION_BUTTON_RADIUS = 17
    BADGE_HEIGHT = 30
    BADGE_RADIUS = 15

    def __init__(
            self,
            parent: tk.Misc,
            theme: EditorTheme,
            outer_pad: int,
            corner_radius: int,
            initial_shape: str,
            initial_shape_label: str,
            initial_mode: str,
            initial_mode_label: str,
            initial_color: str,
            callbacks: Dict[str, Callable[..., Any]],
    ) -> None:
        self.theme = theme
        self.outer_pad = outer_pad
        self.corner_radius = corner_radius
        self._toolbar_card_photo: Any = None
        self.locked_buttons: List[RoundedPillButton] = []

        t = self.theme
        btn_h = self.ACTION_BUTTON_HEIGHT
        btn_r = self.ACTION_BUTTON_RADIUS
        badge_h = self.BADGE_HEIGHT
        badge_r = self.BADGE_RADIUS

        toolbar_wrap = tk.Frame(parent, bg=t.bg_app, padx=self.outer_pad, pady=0)
        toolbar_wrap.pack(fill=tk.X, pady=(self.outer_pad, 0))

        self.bg_canvas = tk.Canvas(toolbar_wrap, height=56, bg=t.bg_app, bd=0, highlightthickness=0)
        self.bg_canvas.pack(fill=tk.X)
        self.bg_canvas.bind("<Configure>", self._on_bg_configure)

        self.frame = tk.Frame(self.bg_canvas, bg=t.bg_card)
        self.bg_canvas.create_window(12, 9, anchor=tk.NW, window=self.frame, tags="toolbar_win")

        # 1. 标注工具组（统一高度 34）
        self.mask_tool_btn = self._make_button(
            "mask", "打码", callbacks["on_mask_click"],
            width=56, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True,
        )
        self.mask_tool_btn.pack(side=tk.LEFT, padx=2)
        self.mask_tool_btn.bind("<Button-3>", callbacks["on_mask_right_click"], add="+")
        self.locked_buttons.append(self.mask_tool_btn)

        self.box_tool_btn = self._make_button(
            "box", "选框", callbacks["on_box_click"],
            width=46, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True, icon_name="box",
            icon_size=17,
        )
        self.box_tool_btn.pack(side=tk.LEFT, padx=2)
        self.locked_buttons.append(self.box_tool_btn)

        self.text_tool_btn = self._make_button(
            "text", "文本", callbacks["on_text_click"],
            width=46, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True, icon_name="text",
            icon_size=17,
        )
        self.text_tool_btn.pack(side=tk.LEFT, padx=2)
        self.locked_buttons.append(self.text_tool_btn)

        self.arrow_tool_btn = self._make_button(
            "arrow", "箭头", callbacks["on_arrow_click"],
            width=46, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True, icon_name="arrow",
            icon_size=17,
        )
        self.arrow_tool_btn.pack(side=tk.LEFT, padx=2)
        self.locked_buttons.append(self.arrow_tool_btn)

        ToolbarDivider(self.frame, t.bg_card, height=btn_h, color=t.divider_rgba).pack(side=tk.LEFT, padx=3)

        # 2. OCR 与确认覆盖（统一高度 34）
        self.ocr_btn = self._make_button(
            "ocr", "一键 OCR 打码", callbacks["on_manual_ocr"],
            width=108, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True,
        )
        self.ocr_btn.pack(side=tk.LEFT, padx=2)

        self.confirm_cover_btn = self._make_button(
            "confirm", "确认覆盖", callbacks["on_confirm_pending"],
            width=106, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True,
        )
        self.locked_buttons.append(self.confirm_cover_btn)

        ToolbarDivider(self.frame, t.bg_card, height=btn_h, color=t.divider_rgba).pack(side=tk.LEFT, padx=3)

        # 3. 图片来源组（截图 / 选择独立撞色，统一高度 34） + 右侧竖向分隔线
        self.capture_btn = self._make_button(
            "capture", "截图", callbacks["on_capture"],
            width=58, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True,
        )
        self.capture_btn.pack(side=tk.LEFT, padx=2)
        self.locked_buttons.append(self.capture_btn)

        self.select_btn = self._make_button(
            "select", "选择", callbacks["on_select_image"],
            width=58, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True,
        )
        self.select_btn.pack(side=tk.LEFT, padx=2)
        self.locked_buttons.append(self.select_btn)

        ToolbarDivider(self.frame, t.bg_card, height=btn_h, color=t.divider_rgba).pack(side=tk.LEFT, padx=3)

        # 4. 历史编辑组（撤销 / 清空，统一高度 34） + 右侧竖向分隔线 + 独立“设置”按钮（高度 34）
        self.undo_btn = self._make_button(
            "undo", "撤销", callbacks["on_undo"],
            width=58, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True,
        )
        self.undo_btn.pack(side=tk.LEFT, padx=2)
        self.locked_buttons.append(self.undo_btn)

        self.clear_btn = self._make_button(
            "clear", "清空", callbacks["on_clear_all"],
            width=58, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True,
        )
        self.clear_btn.pack(side=tk.LEFT, padx=2)
        self.locked_buttons.append(self.clear_btn)

        ToolbarDivider(self.frame, t.bg_card, height=btn_h, color=t.divider_rgba).pack(side=tk.LEFT, padx=3)

        self.settings_btn = self._make_button(
            "badge", "设置", callbacks["on_open_settings"],
            width=54, height=btn_h, radius=btn_r, border_width=2, font_size=12, bold=True,
        )
        self.settings_btn.pack(side=tk.LEFT, padx=2)
        self.locked_buttons.append(self.settings_btn)

        # 5. 右侧输出与双徽章（按钮高度统一 34，两徽章高度统一 30）
        self.copy_btn = self._make_button(
            "copy", "复制并完成", callbacks["on_copy_and_close"],
            width=110, height=btn_h, radius=btn_r, border_width=2, font_size=13, bold=True,
        )
        self.copy_btn.pack(side=tk.RIGHT, padx=2)
        self.locked_buttons.append(self.copy_btn)

        self.count_badge = self._make_button(
            "count", "已标注 0 处", lambda: None,
            width=92, height=badge_h, radius=badge_r, border_width=2, font_size=12, bold=True,
        )
        self.count_badge.configure(cursor="arrow")
        self.count_badge.unbind("<Button-1>")
        self.count_badge.pack(side=tk.RIGHT, padx=2)

        preview_text, swatch_hex, badge_bg = self._format_style_preview(
            shape_label=initial_shape_label,
            mode=initial_mode,
            mode_label=initial_mode_label,
            color_hex=initial_color,
        )
        self.style_preview_btn = RoundedPillButton(
            self.frame,
            text=preview_text,
            command=callbacks["on_open_settings"],
            width=88,
            height=badge_h,
            radius=badge_r,
            bg_hex=badge_bg,
            hover_hex=_adjust_hex(badge_bg, 22),
            fg_hex=pick_contrasting_fg_hex(badge_bg),
            border_hex=_adjust_hex(badge_bg, -55),
            border_width=2,
            font_size=12,
            bold=True,
            parent_bg=t.bg_card,
            swatch_hex=swatch_hex,
            shape_name=initial_shape,
            padding_x=10,
            auto_width=True,
            min_width=44,
        )
        self.style_preview_btn.pack(side=tk.RIGHT, padx=2)
        self.locked_buttons.append(self.style_preview_btn)

    @staticmethod
    def _format_style_preview(
            shape_label: str,
            mode: str,
            mode_label: str,
            color_hex: str,
    ) -> tuple[str, str | None, str]:
        if mode == "solid":
            clean_hex = color_hex.upper()
            return shape_label, clean_hex, clean_hex
        return f"{shape_label} · {mode_label}", "#FDE047", "#9333EA"

    def _make_button(self, key: str, text: str, command: Any, **kwargs: Any) -> RoundedPillButton:
        pal = self.theme.buttons.get(key) or self.theme.buttons["capture"]
        padding_x = kwargs.pop("padding_x", 10)
        return RoundedPillButton(
            self.frame,
            text=text,
            command=command,
            bg_hex=pal.bg,
            hover_hex=pal.hover,
            active_hex=pal.active,
            fg_hex=pal.fg,
            active_fg_hex=pal.active_fg,
            border_hex=pal.border,
            parent_bg=self.theme.bg_card,
            padding_x=padding_x,
            **kwargs,
        )

    def _on_bg_configure(self, event: Any = None) -> None:
        w = max(64, int(event.width) if event is not None else self.bg_canvas.winfo_width())
        self.frame.update_idletasks()
        content_h = max(34, self.frame.winfo_reqheight())
        pad_v = 9
        total_h = content_h + pad_v * 2
        if int(self.bg_canvas.cget("height")) != total_h:
            self.bg_canvas.configure(height=total_h)

        photo = render_rounded_card_cached(
            width=w,
            height=total_h,
            radius=self.corner_radius,
            bg_color=self.theme.toolbar_card_rgba,
            border_color=self.theme.toolbar_border_rgba,
        )
        self._toolbar_card_photo = photo
        self.bg_canvas.delete("card_bg")
        self.bg_canvas.create_image(0, 0, anchor=tk.NW, image=photo, tags="card_bg")
        self.bg_canvas.tag_lower("card_bg")

        inner_x = 12
        inner_w = max(32, w - inner_x * 2)
        self.bg_canvas.coords("toolbar_win", inner_x, pad_v)
        self.bg_canvas.itemconfigure("toolbar_win", width=inner_w, height=content_h)

    def sync_tools(self, active_tool: str) -> None:
        self.mask_tool_btn.set_active(active_tool == "mask")
        self.box_tool_btn.set_active(active_tool == "box")
        self.text_tool_btn.set_active(active_tool == "text")
        self.arrow_tool_btn.set_active(active_tool == "arrow")

    def sync_style_preview(
            self,
            shape: str,
            shape_label: str,
            mode: str,
            mode_label: str,
            color_hex: str,
    ) -> None:
        preview_text, swatch_hex, badge_bg = self._format_style_preview(
            shape_label=shape_label,
            mode=mode,
            mode_label=mode_label,
            color_hex=color_hex,
        )
        self.style_preview_btn.set_palette(
            bg_hex=badge_bg,
            hover_hex=_adjust_hex(badge_bg, 22),
            fg_hex=pick_contrasting_fg_hex(badge_bg),
            border_hex=_adjust_hex(badge_bg, -55),
        )
        self.style_preview_btn.set_style_preview(
            text=preview_text,
            shape_name=shape,
            swatch_hex=swatch_hex,
        )
        self._on_bg_configure()

    def sync_pending_and_availability(self, pending_count: int, ocr_running: bool) -> None:
        if pending_count > 0:
            self.confirm_cover_btn.set_text(f"确认覆盖 ({pending_count})")
            if not self.confirm_cover_btn.winfo_manager():
                self.confirm_cover_btn.pack(side=tk.LEFT, padx=2, after=self.ocr_btn)
        elif self.confirm_cover_btn.winfo_manager():
            self.confirm_cover_btn.pack_forget()

        not_running = not ocr_running
        self.ocr_btn.set_disabled(not not_running)
        self.copy_btn.set_disabled(not not_running)
        self.confirm_cover_btn.set_disabled(not (not_running and pending_count > 0))

    def set_locked(self, locked: bool, pending_count: int) -> None:
        for btn in self.locked_buttons:
            btn.set_disabled(locked)
        if not locked:
            self.sync_pending_and_availability(pending_count=pending_count, ocr_running=False)

    def set_ocr_button_anim(self, active: bool, text: str) -> None:
        self.ocr_btn.set_active(active)
        self.ocr_btn.set_text(text)

    def set_count_text(self, text: str) -> None:
        self.count_badge.set_text(text)
