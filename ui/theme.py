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
    accent="#FF5A1F",
    accent_hover="#E0430B",
    box_color="#EF4444",
    selected_box_color="#F97316",
    buttons={
        # 左侧绘图工具：红橙 / 亮蓝 / 翠绿 / 深金黄（白字白图标），高亮饱和且彼此区分明确
        "mask": ButtonPalette(
            bg="#FF7A59",
            hover="#FF5E36",
            active="#E63900",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#D93800",
        ),
        "box": ButtonPalette(
            bg="#2B8CFF",
            hover="#1677FF",
            active="#0958D9",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#0958D9",
        ),
        "text": ButtonPalette(
            bg="#10B981",
            hover="#059669",
            active="#047857",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#047857",
        ),
        "arrow": ButtonPalette(
            bg="#E69500",
            hover="#CC8400",
            active="#B37300",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#996200",
        ),
        # 状态徽章：浅暖底 + 深棕字，作为只读属性提示不喧宾夺主
        "badge": ButtonPalette(
            bg="#FFF8EB",
            hover="#FFECD1",
            fg="#3B2F2F",
            border="#EED6B5",
        ),
        # 一键 OCR 打码：明亮紫罗兰，代表自动/智能识别辅助动作
        "ocr": ButtonPalette(
            bg="#8B5CF6",
            hover="#7C3AED",
            active="#6D28D9",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#5B21B6",
        ),
        # 截图 / 选择：明亮青绿/湖蓝，贴合“获取/载入图像源”语义，与右侧“撤销/清空”拉开距离
        "source": ButtonPalette(
            bg="#00A8CC",
            hover="#008FB0",
            active="#00738C",
            fg="#FFFFFF",
            active_fg="#FFFFFF",
            border="#00667D",
        ),
        # 撤销：明亮琥珀/金橙，贴合“回退/撤回操作”语义，避免与“导入/完成”混淆
        "undo": ButtonPalette(
            bg="#F59E0B",
            hover="#D97706",
            fg="#1F1600",
            border="#B45309",
        ),
        # 清空：明亮玫红/警示红，贴合“清除全部标注”风险提示，并与主完成橙色保持色相区分
        "clear": ButtonPalette(
            bg="#F43F5E",
            hover="#E11D48",
            fg="#FFFFFF",
            border="#BE123C",
        ),
        # 复制并完成：最高视觉权重的亮橙主 CTA，明确收口导出动作
        "copy": ButtonPalette(
            bg="#FF5A1F",
            hover="#E0430B",
            fg="#FFFFFF",
            border="#B83200",
        ),
        # 已标注 N 处：明亮柔和的青柠/薄荷绿或浅金黄徽章，作为数量统计指示器不过度抢占 CTA
        "count": ButtonPalette(
            bg="#FEF08A",
            hover="#FEF08A",
            fg="#422006",
            border="#EAB308",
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
