import logging
import threading
import tkinter as tk
from functools import partial
from typing import Callable, List, Optional

from PIL import Image

from core.canvas_renderer import Rect
from core.ocr_detector import PrivacyDetector

logger = logging.getLogger(__name__)


class OcrTaskController:
    """管理后台 OCR 识别线程、请求序列号防乱序与工具栏按钮动画状态。"""

    SPINNER_FRAMES = (
        "识别中 ·",
        "识别中 ··",
        "识别中 ···",
        "识别中 ··",
    )

    def __init__(
            self,
            root: tk.Tk,
            detector: Optional[PrivacyDetector],
            is_closed_fn: Callable[[], bool],
            on_lock_change: Callable[[bool], None],
            on_button_state: Callable[[bool, str], None],
            on_sync_availability: Callable[[], None],
            on_rects_detected: Callable[[List[Rect]], None],
    ) -> None:
        self.root = root
        self.detector = detector
        self._is_closed_fn = is_closed_fn
        self._on_lock_change = on_lock_change
        self._on_button_state = on_button_state
        self._on_sync_availability = on_sync_availability
        self._on_rects_detected = on_rects_detected

        self.running: bool = False
        self._seq: int = 0
        self._anim_after_id: Optional[str] = None
        self._anim_idx: int = 0

    def invalidate_and_reset(self) -> None:
        self._seq += 1
        self.running = False
        self.stop_animation()
        self._on_lock_change(False)

    def start(self, snapshot_img: Image.Image) -> None:
        if self._is_closed_fn() or self.running:
            return
        if self.detector is None:
            self.detector = PrivacyDetector()
        self._seq += 1
        seq = self._seq
        self.running = True
        self._on_lock_change(True)
        self.start_animation()
        threading.Thread(
            target=self._detect_worker,
            args=(seq, snapshot_img.copy()),
            daemon=True,
        ).start()

    def start_animation(self) -> None:
        self.stop_animation()
        self._anim_idx = 0
        self._on_button_state(True, self.SPINNER_FRAMES[0])
        self._tick_animation()

    def _tick_animation(self) -> None:
        self._anim_after_id = None
        if self._is_closed_fn() or not self.running:
            return
        frame = self.SPINNER_FRAMES[self._anim_idx % len(self.SPINNER_FRAMES)]
        self._anim_idx += 1
        self._on_button_state(True, frame)
        try:
            self._anim_after_id = self.root.after(220, self._tick_animation)
        except tk.TclError:
            self._anim_after_id = None

    def stop_animation(self) -> None:
        if self._anim_after_id is not None:
            try:
                self.root.after_cancel(self._anim_after_id)
            except tk.TclError:
                pass
            self._anim_after_id = None
        if not self._is_closed_fn():
            try:
                self._on_button_state(False, "一键 OCR 打码")
                self._on_sync_availability()
            except tk.TclError:
                pass

    def _detect_worker(self, seq: int, target_image: Image.Image) -> None:
        new_rects: List[Rect] = []
        try:
            if self._is_closed_fn() or seq != self._seq:
                return
            detector = self.detector or PrivacyDetector()
            if self._is_closed_fn() or seq != self._seq:
                return
            detected = detector.detect(target_image)
            new_rects = [(x1, y1, x2, y2) for (x1, y1, x2, y2, _) in detected]
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            logger.warning("OCR detection failed (seq=%s): %s", seq, exc)
            new_rects = []
        finally:
            try:
                if not self._is_closed_fn() and self.root.winfo_exists():
                    self.root.after(0, partial(self._apply_detected_rects, seq, new_rects))
            except tk.TclError:
                pass

    def _apply_detected_rects(self, seq: int, detected_rects: List[Rect]) -> None:
        if seq != self._seq:
            return
        self.running = False
        self.stop_animation()
        if self._is_closed_fn() or not self.root.winfo_exists():
            return
        self._on_lock_change(False)
        self._on_rects_detected(detected_rects)
