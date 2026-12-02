import re
from typing import List, Tuple, Dict

import numpy as np
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

# 矩形坐标类型: (x1, y1, x2, y2, 标签)
BoxInfo = Tuple[int, int, int, int, str]


class PrivacyDetector:
    def __init__(self):
        # 首次实例化会加载本地内置 ONNX 模型，完全离线
        self.ocr = RapidOCR()

        # 常见敏感信息正则规则
        self.patterns: Dict[str, re.Pattern] = {
            "手机号": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
            "身份证号": re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
            "银行卡/长数字": re.compile(r"(?<!\d)\d{16,19}(?!\d)"),
            "邮箱": re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"),
            "微信号/单号关键词": re.compile(r"(微信号|订单号|快递单号|收货人|地址)[:：]\s*\S+"),
        }

        # 常见住址关键词（命中整行打码，防漏细节）
        self.address_keywords = ("省", "市", "区", "县", "路", "街", "小区", "单元", "号楼", "室")

    def _is_sensitive(self, text: str) -> str:
        clean_text = text.strip()
        if not clean_text:
            return ""

        for label, pattern in self.patterns.items():
            if pattern.search(clean_text):
                return label

        # 含门牌号且包含至少 2 个地址行政/建筑词时判定为地址
        if re.search(r"\d+", clean_text):
            hit_count = sum(1 for kw in self.address_keywords if kw in clean_text)
            if hit_count >= 2:
                return "疑似地址"

        return ""

    def detect(self, image: Image.Image) -> List[BoxInfo]:
        """识别图片中的隐私区域，返回 [(x1, y1, x2, y2, label), ...]"""
        img_np = np.array(image.convert("RGB"))
        result, _ = self.ocr(img_np)

        boxes: List[BoxInfo] = []
        if not result:
            return boxes

        for item in result:
            # item 结构: [四点坐标 [[x1,y1],[x2,y2],[x3,y3],[x4,y4]], 文本, 置信度]
            points, text, _ = item
            label = self._is_sensitive(text)
            if label:
                xs = [int(p[0]) for p in points]
                ys = [int(p[1]) for p in points]
                # 稍微向外扩 3 像素，避免文字边缘露出来
                x1 = max(0, min(xs) - 3)
                y1 = max(0, min(ys) - 3)
                x2 = min(image.width, max(xs) + 3)
                y2 = min(image.height, max(ys) + 3)
                boxes.append((x1, y1, x2, y2, label))

        return boxes
