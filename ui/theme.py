"""Theme palette helper supporting Light, Dark, and Windows Auto modes."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from core.config import config


@dataclass(frozen=True)
class ThemePalette:
    is_dark: bool
    hub_bg: tuple[int, int, int, int]
    hub_border: tuple[int, int, int, int]
    wedge_bg: tuple[int, int, int, int]
    wedge_hover_bg: tuple[int, int, int, int]
    wedge_dim_bg: tuple[int, int, int, int]
    wedge_border: tuple[int, int, int, int]
    accent: str
    accent_rgb: tuple[int, int, int]
    text_primary: str
    text_muted: str
    surface_css: str
    panel_bg_css: str
    border_css: str
    button_css: str
    input_css: str


LIGHT_PALETTE = ThemePalette(
    is_dark=False,
    hub_bg=(255, 255, 255, 205),
    hub_border=(226, 232, 240, 220),
    wedge_bg=(255, 255, 255, 218),
    wedge_hover_bg=(255, 255, 255, 252),
    wedge_dim_bg=(241, 245, 249, 170),
    wedge_border=(203, 213, 225, 160),
    accent="#2563EB",
    accent_rgb=(37, 99, 235),
    text_primary="#0F172A",
    text_muted="#64748B",
    surface_css="rgba(255, 255, 255, 238)",
    panel_bg_css="rgba(248, 250, 252, 245)",
    border_css="rgba(148, 163, 184, 110)",
    button_css=(
        "QPushButton { background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1; "
        "border-radius: 8px; padding: 6px 12px; font-weight: 600; }"
        "QPushButton:hover { background: #E2E8F0; }"
        "QPushButton#primary { background: #2563EB; color: white; border: none; }"
        "QPushButton#primary:hover { background: #1D4ED8; }"
        "QPushButton#danger { background: #FEE2E2; color: #B91C1C; border: 1px solid #FCA5A5; }"
        "QPushButton#danger:hover { background: #FECACA; }"
    ),
    input_css=(
        "QComboBox, QLineEdit, QSpinBox { background: white; color: #0F172A; "
        "border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px 8px; }"
    ),
)

DARK_PALETTE = ThemePalette(
    is_dark=True,
    hub_bg=(30, 32, 38, 222),
    hub_border=(71, 85, 105, 190),
    wedge_bg=(38, 41, 48, 228),
    wedge_hover_bg=(52, 57, 68, 252),
    wedge_dim_bg=(30, 32, 38, 155),
    wedge_border=(100, 116, 139, 130),
    accent="#60A5FA",
    accent_rgb=(96, 165, 250),
    text_primary="#F8FAFC",
    text_muted="#94A3B8",
    surface_css="rgba(28, 31, 38, 240)",
    panel_bg_css="rgba(38, 41, 50, 245)",
    border_css="rgba(100, 116, 139, 120)",
    button_css=(
        "QPushButton { background: #334155; color: #F8FAFC; border: 1px solid #475569; "
        "border-radius: 8px; padding: 6px 12px; font-weight: 600; }"
        "QPushButton:hover { background: #475569; }"
        "QPushButton#primary { background: #3B82F6; color: white; border: none; }"
        "QPushButton#primary:hover { background: #2563EB; }"
        "QPushButton#danger { background: rgba(185, 28, 28, 0.25); color: #FCA5A5; "
        "border: 1px solid #B91C1C; }"
        "QPushButton#danger:hover { background: rgba(185, 28, 28, 0.40); }"
    ),
    input_css=(
        "QComboBox, QLineEdit, QSpinBox { background: #1E293B; color: #F8FAFC; "
        "border: 1px solid #475569; border-radius: 6px; padding: 4px 8px; }"
    ),
)


def detect_windows_dark_mode() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return val == 0
    except OSError:
        return False


def get_theme(override: str | None = None) -> ThemePalette:
    mode = (override or str(config.get("theme", "auto"))).lower()
    if mode == "dark":
        return DARK_PALETTE
    if mode == "light":
        return LIGHT_PALETTE
    return DARK_PALETTE if detect_windows_dark_mode() else LIGHT_PALETTE
