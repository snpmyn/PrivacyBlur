import re
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

# 矩形坐标类型: (x1, y1, x2, y2, 标签)
BoxInfo = Tuple[int, int, int, int, str]
Points = List[List[float]]


def _passes_luhn(digits: str) -> bool:
    """校验银行卡号等数字串是否符合 Luhn 算法"""
    if not digits.isdigit() or not (16 <= len(digits) <= 19):
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        num = int(ch)
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


class PrivacyDetector:
    def __init__(self, expand_px: int = 3) -> None:
        # 首次实例化会加载本地内置 ONNX 模型，完全离线
        self.ocr = RapidOCR()
        self.expand_px = expand_px

        # 常见敏感信息正则规则
        self.patterns: Dict[str, re.Pattern[str]] = {
            "手机号": re.compile(r"(?<!\d)1[3-9]\d[\s\-—.]?\d{4}[\s\-—.]?\d{4}(?!\d)"),
            "身份证号": re.compile(
                r"(?<!\d)\d{6}[\s\-—.]?\d{8}[\s\-—.]?\d{3}[\s\-—.]?[\dXx](?![\dXx])"
            ),
            "邮箱": re.compile(
                r"(?<![a-zA-Z0-9._%+-])[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(?![a-zA-Z0-9._%+-])"
            ),
            "微信号/单号关键词": re.compile(
                r"(微信号|订单号|快递单号|收货人|地址)[:：]\s*\S+"
            ),
        }
        self.card_pattern = re.compile(r"(?<!\d)\d{16,19}(?!\d)")

        # 常见住址关键词（跨行拆分的住址单行也可能只带 1 个词 + 数字）
        self.address_keywords = (
            "省", "市", "区", "县", "镇", "乡", "村",
            "路", "街", "巷", "胡同", "小区", "单元", "号楼", "号", "室",
        )
        self.number_pattern = re.compile(r"\d+")

    def _is_sensitive(self, text: str) -> str:
        clean_text = text.strip()
        if not clean_text:
            return ""

        for label, pattern in self.patterns.items():
            if pattern.search(clean_text):
                return label

        for match in self.card_pattern.finditer(clean_text):
            if _passes_luhn(match.group(0)):
                return "银行卡号"

        # 含数字且包含至少 1 个地址词时判定为疑似地址（兼顾跨行拆分片段）
        if self.number_pattern.search(clean_text):
            if any(kw in clean_text for kw in self.address_keywords):
                return "疑似地址"

        return ""

    def _to_expanded_box(
            self, points: Points, width: int, height: int
    ) -> Tuple[int, int, int, int]:
        xs = [int(p[0]) for p in points]
        ys = [int(p[1]) for p in points]
        x1 = max(0, min(xs) - self.expand_px)
        y1 = max(0, min(ys) - self.expand_px)
        x2 = min(width, max(xs) + self.expand_px)
        y2 = min(height, max(ys) + self.expand_px)
        return x1, y1, x2, y2

    def detect(self, image: Image.Image) -> List[BoxInfo]:
        """识别图片中的隐私区域，返回 [(x1, y1, x2, y2, label), ...]"""
        img_np = np.array(image.convert("RGB"))
        result, _ = self.ocr(img_np)

        boxes: List[BoxInfo] = []
        if not result:
            return boxes

        parsed: List[Tuple[Points, str]] = []
        for item in result:
            raw_points, raw_text, _ = item
            points: Points = [[float(p[0]), float(p[1])] for p in raw_points]
            text = str(raw_text)
            parsed.append((points, text))
            label = self._is_sensitive(text)
            if label:
                x1, y1, x2, y2 = self._to_expanded_box(points, image.width, image.height)
                boxes.append((x1, y1, x2, y2, label))

        # 合并相邻上下行文本，处理跨行拆分的住址或长字段
        for i in range(len(parsed) - 1):
            pts_a, txt_a = parsed[i]
            pts_b, txt_b = parsed[i + 1]
            y_bottom_a = max(p[1] for p in pts_a)
            y_top_b = min(p[1] for p in pts_b)
            h_a = max(1.0, max(p[1] for p in pts_a) - min(p[1] for p in pts_a))
            if 0 <= (y_top_b - y_bottom_a) <= h_a * 1.2:
                combined_text = f"{txt_a.strip()}{txt_b.strip()}"
                label = self._is_sensitive(combined_text)
                if label:
                    for pts in (pts_a, pts_b):
                        x1, y1, x2, y2 = self._to_expanded_box(pts, image.width, image.height)
                        candidate = (x1, y1, x2, y2, label)
                        if candidate not in boxes:
                            boxes.append(candidate)

        return boxes
