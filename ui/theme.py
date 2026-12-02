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
    bg_app="#FAF4EC",
    bg_card="#FFFDF9",
    toolbar_card_rgba=(255, 253, 249, 255),
    toolbar_border_rgba=(240, 224, 200, 255),
    divider_rgba=(217, 189, 156, 255),
    canvas_border="#E6CFA8",
    text_primary="#3B2F2F",
    text_muted="#8C6D53",
    accent="#FF6B35",
    accent_hover="#F2541B",
    box_color="#EF4444",
    selected_box_color="#F97316",
    buttons={
        "mask": ButtonPalette(
            bg="#FFE4D6",
            hover="#FFD0B8",
            active="#FF4D4F",
            fg="#B42318",
            active_fg="#FFFFFF",
            border="#FFA39E",
        ),
        "box": ButtonPalette(
            bg="#E6F4FF",
            hover="#BAE0FF",
            active="#1677FF",
            fg="#0958D9",
            active_fg="#FFFFFF",
            border="#69B1FF",
        ),
        "text": ButtonPalette(
            bg="#E6FFFB",
            hover="#B5F5EC",
            active="#00A884",
            fg="#006D75",
            active_fg="#FFFFFF",
            border="#5CDBD3",
        ),
        "arrow": ButtonPalette(
            bg="#FFF4CC",
            hover="#FFE58F",
            active="#FF8A00",
            fg="#AD4E00",
            active_fg="#FFFFFF",
            border="#FFC53D",
        ),
        "badge": ButtonPalette(
            bg="#FFF8EB",
            hover="#FFECD1",
            fg="#3B2F2F",
            border="#EED6B5",
        ),
        "ocr": ButtonPalette(
            bg="#FFF1D6",
            hover="#FFE0A3",
            active="#FF7A00",
            fg="#B34700",
            active_fg="#FFFFFF",
            border="#FFB84D",
        ),
        "source": ButtonPalette(
            bg="#FFF3E0",
            hover="#FFE0B2",
            fg="#C25900",
            border="#FFBC6B",
        ),
        "undo": ButtonPalette(
            bg="#FFFDF7",
            hover="#FFF3D6",
            fg="#3B2F2F",
            border="#E6CFA8",
        ),
        "clear": ButtonPalette(
            bg="#FFE8E5",
            hover="#FFCCC7",
            fg="#CF1322",
            border="#FF9C96",
        ),
        "copy": ButtonPalette(
            bg="#FF6B35",
            hover="#F2541B",
            fg="#FFFFFF",
            border="#D9430F",
        ),
        "count": ButtonPalette(
            bg="#FFF3E0",
            hover="#FFF3E0",
            fg="#9A5B13",
            border=None,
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
