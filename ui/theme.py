from dataclasses import dataclass
from typing import Dict, Tuple

RgbaColor = Tuple[int, int, int, int]


@dataclass(frozen=True)
class ButtonPalette:
    bg: str
    hover: str
    fg: str
    border: str | None = None
    active: str | None = None
    active_fg: str | None = None


@dataclass(frozen=True)
class EditorTheme:
    name: str
    bg_app: str
    bg_card: str
    toolbar_card_rgba: RgbaColor
    toolbar_border_rgba: RgbaColor
    divider_rgba: RgbaColor
    canvas_border: str
    text_primary: str
    text_muted: str
    accent: str
    accent_hover: str
    box_color: str
    selected_box_color: str
    buttons: Dict[str, ButtonPalette]


WARM_VIBRANT_THEME = EditorTheme(
    name="warm_vibrant",
    bg_app="#FFF4E4",
    bg_card="#FFFDF9",
    toolbar_card_rgba=(255, 253, 249, 255),
    toolbar_border_rgba=(245, 158, 11, 255),
    divider_rgba=(219, 39, 119, 220),
    canvas_border="#F59E0B",
    text_primary="#1E1B4B",
    text_muted="#4C1D95",
    accent="#FF3B1F",
    accent_hover="#D9260E",
    box_color="#E11D48",
    selected_box_color="#7C3AED",
    buttons={
        # 标注工具组：4 个独立高饱和色相 + 厚重实心深描边
        "mask": ButtonPalette(
            bg="#FF4D2A",
            hover="#FF6A4D",
            active="#B91C1C",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#9A1B08",
        ),
        "box": ButtonPalette(
            bg="#1D7AFC",
            hover="#388BFF",
            active="#0047B3",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#003D99",
        ),
        "text": ButtonPalette(
            bg="#059669",
            hover="#10B981",
            active="#064E3B",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#065F46",
        ),
        "arrow": ButtonPalette(
            bg="#F59E0B",
            hover="#FBBF24",
            active="#B45309",
            fg="#1F1300",
            active_fg="#FFFFFF",
            border="#92400E",
        ),
        # OCR 与确认覆盖：明亮电光紫 vs 鲜活青绿
        "ocr": ButtonPalette(
            bg="#7C3AED",
            hover="#8B5CF6",
            active="#4C1D95",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#4C1D95",
        ),
        "confirm": ButtonPalette(
            bg="#0D9488",
            hover="#14B8A6",
            active="#115E59",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#134E4A",
        ),
        # 截图 vs 选择：亮珊瑚红 vs 电光薄荷绿，鲜明撞色
        "capture": ButtonPalette(
            bg="#E11D48",
            hover="#F43F5E",
            active="#881337",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#881337",
        ),
        "select": ButtonPalette(
            bg="#00A878",
            hover="#00C48C",
            active="#005C42",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#004D37",
        ),
        # 撤销 vs 清空：活力亮橙 vs 烈焰玫红
        "undo": ButtonPalette(
            bg="#EA580C",
            hover="#F97316",
            active="#7C2D12",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#7C2D12",
        ),
        "clear": ButtonPalette(
            bg="#DB2777",
            hover="#EC4899",
            active="#831843",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#831843",
        ),
        # 独立设置按钮：明艳柠檬黄 + 深紫字 + 深棕边框
        "badge": ButtonPalette(
            bg="#FACC15",
            hover="#FDE047",
            active="#CA8A04",
            fg="#1E1B4B",
            active_fg="#FFFFFF",
            border="#854D0E",
        ),
        # 右侧输出主按钮：高能亮橙红 + 深红边框
        "copy": ButtonPalette(
            bg="#FF3B1F",
            hover="#FF5A42",
            active="#991B1B",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#7F1D1D",
        ),
        # 右侧已标注徽章：亮天蓝 + 深蓝边框（与左侧打码样式徽章区分）
        "count": ButtonPalette(
            bg="#0284C7",
            hover="#0284C7",
            active="#0369A1",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#0C4A6E",
        ),
    },
)

DEFAULT_THEME = WARM_VIBRANT_THEME


def hex_to_rgba(hex_str: str, alpha: int = 255) -> RgbaColor:
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return 59, 47, 47, alpha
    return int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha


def _adjust_hex(hex_str: str, delta: int) -> str:
    h = hex_str.strip().lstrip("#")
    if len(h) != 6:
        return "#9333EA"
    parts = [max(0, min(255, int(h[i:i + 2], 16) + delta)) for i in (0, 2, 4)]
    return f"#{parts[0]:02X}{parts[1]:02X}{parts[2]:02X}"


def pick_contrasting_fg_hex(bg_hex: str, light_fg: str = "#1E1B4B", dark_fg: str = "#FFFFFF") -> str:
    h = bg_hex.strip().lstrip("#")
    if len(h) != 6:
        return dark_fg
    r, g, b = int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return light_fg if luminance > 155 else dark_fg
