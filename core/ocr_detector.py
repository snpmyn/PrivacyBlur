import re
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

# 矩形坐标类型: (x1, y1, x2, y2, 标签)
BoxInfo = Tuple[int, int, int, int, str]
Points = List[List[float]]


def _normalize_card_digits(raw: str) -> str:
    return re.sub(r"[\s\-—.]", "", raw)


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
        self.ocr = RapidOCR()
        self.expand_px = expand_px

        self.patterns: Dict[str, re.Pattern[str]] = {
            "手机号": re.compile(r"(?<!\d)1[3-9]\d[\s\-—.]?\d{4}[\s\-—.]?\d{4}(?!\d)"),
            "身份证号": re.compile(
                r"(?<!\d)\d{6}[\s\-—.]?\d{8}[\s\-—.]?\d{3}[\s\-—.]?[\dXx](?![\dXx])"
            ),
            "邮箱": re.compile(
                r"(?<![a-zA-Z0-9._%+-])[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(?![a-zA-Z0-9._%+-])"
            ),
            "微信号/单号关键词": re.compile(
                r"(微信号|订单号|快递单号|收货人|地址|住址|身份证|银行卡)[:：\s]*\S+"
            ),
            "车牌号": re.compile(
                r"(?<![A-Z0-9])[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵青藏川宁琼使领][A-Z][A-HJ-NP-Z0-9]{4,6}[A-HJ-NP-Z0-9挂学警港澳](?![A-Z0-9])"
            ),
            "统一社会信用代码": re.compile(
                r"(?<![0-9A-Z])[0-9A-HJ-NP-RTUWXY]{2}\d{6}[0-9A-HJ-NP-RTUWXY]{10}(?![0-9A-Z])"
            ),
        }
        self.card_pattern = re.compile(r"(?<!\d)(?:\d[\s\-—.]?){15,18}\d(?!\d)")
        self.card_context_keywords = ("卡号", "银行", "储蓄", "借记", "信用", "账户", "尾号")

        self.region_keywords = ("省", "市", "区", "县", "镇", "乡", "村")
        self.street_or_building_keywords = (
            "路", "街", "巷", "胡同", "大道", "小区", "花园", "广场", "大厦", "苑",
            "幢", "栋", "单元", "号楼", "室", "户",
        )
        self.address_prefix_keywords = ("地址", "住址", "收货", "配送", "详址")
        self.number_pattern = re.compile(r"\d+")

    def _is_sensitive(self, text: str) -> str:
        clean_text = text.strip()
        if not clean_text:
            return ""

        for label, pattern in self.patterns.items():
            if pattern.search(clean_text):
                return label

        for match in self.card_pattern.finditer(clean_text):
            digits = _normalize_card_digits(match.group(0))
            if _passes_luhn(digits):
                if any(k in clean_text for k in ("订单", "快递", "单号", "运单")):
                    continue
                if any(k in clean_text for k in self.card_context_keywords):
                    return "银行卡号"

        has_region = any(kw in clean_text for kw in self.region_keywords)
        has_street = any(kw in clean_text for kw in self.street_or_building_keywords)
        has_number = bool(self.number_pattern.search(clean_text))
        has_addr_prefix = any(pk in clean_text for pk in self.address_prefix_keywords)

        # 降低误报：需命中地址前缀，或命中区划+街道/楼宇，或命中街道/楼宇+门牌数字
        if (
                (has_addr_prefix and (has_region or has_street or has_number))
                or (has_region and has_street)
                or (has_street and has_number)
        ):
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

    @staticmethod
    def _can_merge_vertical(pts_a: Points, pts_b: Points) -> bool:
        x_left_a = min(p[0] for p in pts_a)
        x_right_a = max(p[0] for p in pts_a)
        x_left_b = min(p[0] for p in pts_b)
        x_right_b = max(p[0] for p in pts_b)

        overlap_w = min(x_right_a, x_right_b) - max(x_left_a, x_left_b)
        min_w = min(max(1.0, x_right_a - x_left_a), max(1.0, x_right_b - x_left_b))
        if overlap_w < min_w * 0.25:
            return False

        y_top_a = min(p[1] for p in pts_a)
        y_bottom_a = max(p[1] for p in pts_a)
        y_top_b = min(p[1] for p in pts_b)
        h_a = max(1.0, y_bottom_a - y_top_a)

        gap = y_top_b - y_bottom_a
        return -h_a * 0.3 <= gap <= h_a * 1.5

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
                box_info: BoxInfo = (x1, y1, x2, y2, label)
                if box_info not in boxes:
                    boxes.append(box_info)

        sorted_parsed = sorted(
            parsed, key=lambda entry: sum(p[1] for p in entry[0]) / max(1, len(entry[0]))
        )

        # 多行连续窗口合并（最多连续 3 行）
        n = len(sorted_parsed)
        for start in range(n):
            group_pts: List[Points] = [sorted_parsed[start][0]]
            group_texts: List[str] = [sorted_parsed[start][1].strip()]
            for nxt in range(start + 1, min(n, start + 3)):
                prev_pts = group_pts[-1]
                cur_pts = sorted_parsed[nxt][0]
                if not self._can_merge_vertical(prev_pts, cur_pts):
                    break
                group_pts.append(cur_pts)
                group_texts.append(sorted_parsed[nxt][1].strip())
                if len(group_pts) >= 2:
                    combined_text = "".join(group_texts)
                    label = self._is_sensitive(combined_text)
                    if label:
                        for pts in group_pts:
                            x1, y1, x2, y2 = self._to_expanded_box(pts, image.width, image.height)
                            candidate: BoxInfo = (x1, y1, x2, y2, label)
                            if candidate not in boxes:
                                boxes.append(candidate)

        return boxes
