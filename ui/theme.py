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
    bg_app="#FFF6EA",
    bg_card="#FFFDF9",
    toolbar_card_rgba=(255, 253, 249, 255),
    toolbar_border_rgba=(255, 194, 136, 255),
    divider_rgba=(255, 138, 174, 210),
    canvas_border="#FFA94D",
    text_primary="#2B1E3D",
    text_muted="#5F3DC4",
    accent="#FF4D1A",
    accent_hover="#E03E0F",
    box_color="#F03E3E",
    selected_box_color="#845EF7",
    buttons={
        # 标注工具组：明亮饱满、色相分明
        "mask": ButtonPalette(
            bg="#FF6B4A",
            hover="#FF522B",
            active="#D93814",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#FFD8CC",
        ),
        "box": ButtonPalette(
            bg="#2589FF",
            hover="#0D74F0",
            active="#0055C4",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#D0EBFF",
        ),
        "text": ButtonPalette(
            bg="#12B886",
            hover="#0CA678",
            active="#087F5B",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#C3FAE8",
        ),
        "arrow": ButtonPalette(
            bg="#F59F00",
            hover="#E67700",
            active="#C26400",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#FFF3BF",
        ),
        # OCR 与确认覆盖：明亮电光紫 / 鲜活青绿
        "ocr": ButtonPalette(
            bg="#845EF7",
            hover="#7048E8",
            active="#5F3DC4",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#E5DBFF",
        ),
        "confirm": ButtonPalette(
            bg="#00B894",
            hover="#00A383",
            active="#00856B",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#C3FAE8",
        ),
        # 截图 / 选择：珊瑚红 vs 电光薄荷绿，鲜明区分
        "capture": ButtonPalette(
            bg="#FF3B5C",
            hover="#F02446",
            active="#C91432",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#FFE3E8",
        ),
        "select": ButtonPalette(
            bg="#00C49A",
            hover="#00AD87",
            active="#008A6C",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#C6F6D5",
        ),
        # 历史编辑组：活力橘 vs 鲜艳玫红
        "undo": ButtonPalette(
            bg="#FD7E14",
            hover="#F76707",
            active="#D9480F",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#FFE8CC",
        ),
        "clear": ButtonPalette(
            bg="#F03E3E",
            hover="#E03131",
            active="#C92A2A",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#FFE3E3",
        ),
        # 独立设置按钮：明亮阳光黄 + 深紫字
        "badge": ButtonPalette(
            bg="#FFE066",
            hover="#FFD43B",
            active="#FCC419",
            fg="#2B1E3D",
            active_fg="#2B1E3D",
            border="#FFF9DB",
        ),
        # 右侧输出与徽章
        "copy": ButtonPalette(
            bg="#FF4D1A",
            hover="#E03E0F",
            active="#B82E07",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#FFE8CC",
        ),
        "count": ButtonPalette(
            bg="#FFD43B",
            hover="#FFD43B",
            active="#FCC419",
            fg="#3B2000",
            active_fg="#3B2000",
            border="#FFF9DB",
        ),
    },
)

DEFAULT_THEME = WARM_VIBRANT_THEME


def hex_to_rgba(hex_str: str, alpha: int = 255) -> RgbaColor:
    h = hex_str.lstrip("#")
    return int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha


def pick_contrasting_fg_hex(bg_hex: str, light_fg: str = "#3B2F2F", dark_fg: str = "#FFFFFF") -> str:
    h = bg_hex.strip().lstrip("#")
    if len(h) != 6:
        return dark_fg
    r, g, b = int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return light_fg if luminance > 160 else dark_fg
