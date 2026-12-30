import tempfile
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw

THEMES = {
    "cyber_nebula": {
        "label": "Cyber Nebula (Tím Xanh)",
        "bg": "#090B14",
        "sidebar": "#0F1322",
        "surface": "#151B30",
        "card": "#1A223B",
        "card_hover": "#232D4E",
        "border": "#263152",
        "border_strong": "#3B4A78",
        "text_primary": "#F8FAFC",
        "text_secondary": "#A8B3CF",
        "text_muted": "#7A88A8",
        "accent": "#38BDF8",
        "accent2": "#8B5CF6",
        "accent_hover": "#0EA5E9",
        "accent_fg": "#06111F",
        "nav_active_bg": "#1B2542",
        "play": "#10B981",
        "play2": "#059669",
        "play_hover": "#34D399",
        "warning": "#F59E0B",
        "danger": "#EF4444",
    },
    "obsidian_gold": {
        "label": "Obsidian Gold (Vàng Đen)",
        "bg": "#0B0A09",
        "sidebar": "#12100E",
        "surface": "#1A1714",
        "card": "#221E1A",
        "card_hover": "#2D2722",
        "border": "#362E26",
        "border_strong": "#524436",
        "text_primary": "#FAF7F2",
        "text_secondary": "#C4B7A6",
        "text_muted": "#8F806E",
        "accent": "#F59E0B",
        "accent2": "#FBBF24",
        "accent_hover": "#D97706",
        "accent_fg": "#171107",
        "nav_active_bg": "#2B2217",
        "play": "#10B981",
        "play2": "#059669",
        "play_hover": "#34D399",
        "warning": "#FBBF24",
        "danger": "#EF4444",
    },
    "rog_crimson": {
        "label": "ROG Crimson (Đỏ Đen)",
        "bg": "#0C090C",
        "sidebar": "#140E13",
        "surface": "#1C131A",
        "card": "#251923",
        "card_hover": "#332230",
        "border": "#3D2638",
        "border_strong": "#5B3651",
        "text_primary": "#FFF5F7",
        "text_secondary": "#C9AEC0",
        "text_muted": "#92758A",
        "accent": "#F43F5E",
        "accent2": "#FB7185",
        "accent_hover": "#E11D48",
        "accent_fg": "#FFFFFF",
        "nav_active_bg": "#321926",
        "play": "#10B981",
        "play2": "#059669",
        "play_hover": "#34D399",
        "warning": "#F59E0B",
        "danger": "#EF4444",
    },
    "emerald_pro": {
        "label": "Emerald Gaming (Xanh Lá)",
        "bg": "#080E0C",
        "sidebar": "#0E1815",
        "surface": "#14231E",
        "card": "#1A2D27",
        "card_hover": "#233C34",
        "border": "#26443A",
        "border_strong": "#376254",
        "text_primary": "#F2FBF8",
        "text_secondary": "#A1C3B7",
        "text_muted": "#6F9487",
        "accent": "#10B981",
        "accent2": "#34D399",
        "accent_hover": "#059669",
        "accent_fg": "#041610",
        "nav_active_bg": "#153228",
        "play": "#22C55E",
        "play2": "#16A34A",
        "play_hover": "#4ADE80",
        "warning": "#F59E0B",
        "danger": "#EF4444",
    },
    "nord_comfort": {
        "label": "Nord Dịu Mắt (Xanh Xám)",
        "bg": "#121822",
        "sidebar": "#171F2C",
        "surface": "#1D2737",
        "card": "#243044",
        "card_hover": "#2D3C54",
        "border": "#30405A",
        "border_strong": "#43587A",
        "text_primary": "#F1F5F9",
        "text_secondary": "#B2C2DA",
        "text_muted": "#7D91B0",
        "accent": "#60A5FA",
        "accent2": "#818CF8",
        "accent_hover": "#3B82F6",
        "accent_fg": "#0A1424",
        "nav_active_bg": "#21324D",
        "play": "#10B981",
        "play2": "#059669",
        "play_hover": "#34D399",
        "warning": "#F59E0B",
        "danger": "#EF4444",
    },
}

CUSTOM_THEME_KEY = "custom"
DEFAULT_CUSTOM_THEME_COLORS = {
    "bg": "#0A0E1A",
    "surface": "#141B2E",
    "accent": "#EC4899",
    "accent2": "#8B5CF6",
    "play": "#10B981",
}


def _normalize_hex(val: object, fallback: str) -> str:
    s = str(val or "").strip()
    if s and not s.startswith("#"):
        s = "#" + s
    if len(s) == 4 and all(c in "0123456789abcdefABCDEF" for c in s[1:]):
        s = "#" + "".join(ch * 2 for ch in s[1:])
    if len(s) == 7 and all(c in "0123456789abcdefABCDEF" for c in s[1:]):
        return s.upper()
    return fallback.upper()


def _hex_to_rgb(hex_c: str) -> tuple[int, int, int]:
    h = _normalize_hex(hex_c, "#000000")
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, int(r))):02X}{max(0, min(255, int(g))):02X}{max(0, min(255, int(b))):02X}"


def _blend(c1: str, c2: str, ratio: float) -> str:
    t = max(0.0, min(1.0, float(ratio)))
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return _rgb_to_hex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def _contrast_fg(bg_hex: str) -> str:
    r, g, b = _hex_to_rgb(bg_hex)
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return "#06111F" if lum >= 0.58 else "#FFFFFF"


def build_custom_theme(colors: Optional[dict] = None) -> dict:
    src = colors if isinstance(colors, dict) else {}
    bg = _normalize_hex(src.get("bg"), DEFAULT_CUSTOM_THEME_COLORS["bg"])
    surface = _normalize_hex(src.get("surface"), DEFAULT_CUSTOM_THEME_COLORS["surface"])
    accent = _normalize_hex(src.get("accent"), DEFAULT_CUSTOM_THEME_COLORS["accent"])
    accent2 = _normalize_hex(src.get("accent2"), DEFAULT_CUSTOM_THEME_COLORS["accent2"])
    play = _normalize_hex(src.get("play"), DEFAULT_CUSTOM_THEME_COLORS["play"])

    sidebar = _blend(bg, surface, 0.45)
    card = _blend(surface, "#FFFFFF", 0.06)
    card_hover = _blend(surface, accent, 0.14)
    border = _blend(surface, "#FFFFFF", 0.14)
    border_strong = _blend(surface, accent, 0.34)
    nav_active_bg = _blend(sidebar, accent, 0.18)

    r_bg, g_bg, b_bg = _hex_to_rgb(bg)
    is_light = ((0.299 * r_bg + 0.587 * g_bg + 0.114 * b_bg) / 255.0) >= 0.60
    text_primary = "#0F172A" if is_light else "#F8FAFC"
    text_secondary = "#334155" if is_light else _blend(bg, "#E2E8F0", 0.72)
    text_muted = "#64748B" if is_light else _blend(bg, "#CBD5E1", 0.52)

    return {
        "label": "Tùy chỉnh (Của bạn)",
        "bg": bg,
        "sidebar": sidebar,
        "surface": surface,
        "card": card,
        "card_hover": card_hover,
        "border": border,
        "border_strong": border_strong,
        "text_primary": text_primary,
        "text_secondary": text_secondary,
        "text_muted": text_muted,
        "accent": accent,
        "accent2": accent2,
        "accent_hover": _blend(accent, "#FFFFFF", 0.16),
        "accent_fg": _contrast_fg(accent),
        "nav_active_bg": nav_active_bg,
        "play": play,
        "play2": _blend(play, "#000000", 0.22),
        "play_hover": _blend(play, "#FFFFFF", 0.18),
        "warning": "#F59E0B",
        "danger": "#EF4444",
    }


DEFAULT_THEME = "cyber_nebula"
_custom_theme_colors: dict[str, str] = dict(DEFAULT_CUSTOM_THEME_COLORS)
_custom_theme: dict = build_custom_theme(_custom_theme_colors)
_current_theme_name = DEFAULT_THEME
PALETTE = dict(THEMES[DEFAULT_THEME])


def set_custom_theme_colors(colors: Optional[dict]) -> dict:
    global _custom_theme_colors, _custom_theme, PALETTE
    merged = dict(DEFAULT_CUSTOM_THEME_COLORS)
    if isinstance(colors, dict):
        for k in DEFAULT_CUSTOM_THEME_COLORS:
            if k in colors:
                merged[k] = _normalize_hex(colors.get(k), DEFAULT_CUSTOM_THEME_COLORS[k])
    _custom_theme_colors = merged
    _custom_theme = build_custom_theme(_custom_theme_colors)
    if _current_theme_name == CUSTOM_THEME_KEY:
        PALETTE = dict(_custom_theme)
    return dict(_custom_theme)


def get_custom_theme_colors() -> dict[str, str]:
    return dict(_custom_theme_colors)


def get_all_themes() -> dict:
    out = dict(THEMES)
    out[CUSTOM_THEME_KEY] = dict(_custom_theme)
    return out


def get_theme(name: Optional[str] = None) -> dict:
    key = name if name is not None else _current_theme_name
    if key == CUSTOM_THEME_KEY:
        return _custom_theme
    if key in THEMES:
        return THEMES[key]
    return _custom_theme if _current_theme_name == CUSTOM_THEME_KEY else THEMES.get(_current_theme_name, THEMES[DEFAULT_THEME])


def set_current_theme(name: str) -> dict:
    global _current_theme_name, PALETTE
    if name == CUSTOM_THEME_KEY:
        _current_theme_name = CUSTOM_THEME_KEY
        PALETTE = dict(_custom_theme)
    else:
        _current_theme_name = name if name in THEMES else DEFAULT_THEME
        PALETTE = dict(THEMES[_current_theme_name])
    return PALETTE


def get_current_theme() -> dict:
    if _current_theme_name == CUSTOM_THEME_KEY:
        return _custom_theme
    return THEMES.get(_current_theme_name, THEMES[DEFAULT_THEME])


def get_current_theme_name() -> str:
    return _current_theme_name


_GLYPH_CACHE: dict[str, str] = {}


def get_ui_glyph_url(name: str) -> str:
    """Return POSIX file path of a crisp Pillow-rendered PNG glyph (zero QtSvg dependency)."""
    if name in _GLYPH_CACHE and Path(_GLYPH_CACHE[name]).is_file():
        return _GLYPH_CACHE[name]

    out_dir = Path(tempfile.gettempdir()) / "nexus_ui_glyphs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{name}.png"
    if not out_path.is_file():
        if name.startswith("check_"):
            color = "#06111F" if name.endswith("dark") else "#FFFFFF"
            size = 64
            im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.line([(14, 34), (27, 47), (51, 18)], fill=color, width=9, joint="curve")
            im = im.resize((16, 16), Image.Resampling.LANCZOS)
            im.save(out_path, "PNG")
        else:
            color = "#334155" if name.endswith("dark") else "#CBD5E1"
            size = 48
            im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.line([(8, 16), (24, 33), (40, 16)], fill=color, width=7, joint="curve")
            im = im.resize((12, 12), Image.Resampling.LANCZOS)
            im.save(out_path, "PNG")

    posix = out_path.resolve().as_posix()
    _GLYPH_CACHE[name] = posix
    return posix


def get_stylesheet(theme_name: Optional[str] = None) -> str:
    if theme_name:
        set_current_theme(theme_name)
    p = get_current_theme()
    check_key = "check_dark" if _contrast_fg(p["accent"]) == "#06111F" else "check_light"
    chev_key = "chevron_dark" if _contrast_fg(p["surface"]) == "#06111F" else "chevron_light"
    check_url = get_ui_glyph_url(check_key)
    chev_url = get_ui_glyph_url(chev_key)
    return f"""
    QWidget {{
        font-family: "Segoe UI", "Arial", sans-serif;
        color: {p["text_primary"]};
        font-size: 13px;
    }}

    QMainWindow, QDialog {{
        background-color: {p["bg"]};
    }}

    QScrollArea {{
        background-color: transparent;
        border: none;
    }}

    QScrollArea > QWidget > QWidget {{
        background-color: transparent;
    }}

    /* Thin modern scrollbars */
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px 1px 2px 1px;
    }}
    QScrollBar::handle:vertical {{
        background: {p["border_strong"]};
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {p["accent"]};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
        background: none;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
    }}

    QScrollBar:horizontal {{
        background: transparent;
        height: 6px;
        margin: 1px 2px 1px 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {p["border_strong"]};
        border-radius: 3px;
        min-width: 24px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {p["accent"]};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: none;
    }}

    /* Sidebar */
    #Sidebar {{
        background-color: {p["sidebar"]};
        border-right: 1px solid {p["border"]};
    }}

    QPushButton#NavItem {{
        background-color: transparent;
        color: {p["text_secondary"]};
        border: none;
        border-left: 3px solid transparent;
        border-radius: 9px;
        padding: 8px 10px 8px 9px;
        text-align: left;
        font-size: 13px;
        font-weight: 500;
    }}
    QPushButton#NavItem:hover {{
        background-color: {p["card"]};
        color: {p["text_primary"]};
    }}
    QPushButton#NavItem:checked {{
        background-color: {p["nav_active_bg"]};
        border-left: 3px solid {p["accent"]};
        color: {p["accent"]};
        font-weight: 700;
    }}

    #SectionLabel {{
        color: {p["text_muted"]};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.7px;
        padding: 4px 12px 2px 12px;
    }}

    #MonitorCard {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 12px;
    }}

    /* TopBar */
    #TopBar {{
        background-color: {p["bg"]};
        border-bottom: 1px solid {p["border"]};
    }}

    /* Launcher Dock */
    #LauncherDock {{
        background-color: {p["sidebar"]};
        border-bottom: 1px solid {p["border"]};
    }}

    QFrame#LauncherCard {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 14px;
    }}
    QFrame#LauncherCard:hover {{
        background-color: {p["card"]};
        border: 1px solid {p["accent"]};
    }}

    /* Inputs */
    QLineEdit, QPlainTextEdit, QTextEdit {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 10px;
        padding: 6px 12px;
        color: {p["text_primary"]};
        selection-background-color: {p["accent"]};
        selection-color: {p["accent_fg"]};
    }}
    QLineEdit {{
        min-height: 22px;
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{
        border: 1.5px solid {p["accent"]};
        background-color: {p["card"]};
    }}
    QLineEdit#SearchInput {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 11px;
        padding: 7px 12px;
        font-size: 13px;
    }}
    QLineEdit#SearchInput:focus {{
        border: 1.5px solid {p["accent"]};
        background-color: {p["card"]};
    }}

    /* ComboBox */
    QComboBox {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 10px;
        padding: 6px 12px;
        color: {p["text_primary"]};
        min-height: 20px;
    }}
    QComboBox:hover {{
        border-color: {p["border_strong"]};
        background-color: {p["card"]};
    }}
    QComboBox:focus {{
        border-color: {p["accent"]};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 22px;
    }}
    QComboBox::down-arrow {{
        image: url("{chev_url}");
        width: 10px;
        height: 10px;
        margin-right: 6px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {p["surface"]};
        border: 1px solid {p["border_strong"]};
        border-radius: 10px;
        selection-background-color: {p["nav_active_bg"]};
        selection-color: {p["accent"]};
        color: {p["text_primary"]};
        padding: 4px;
        outline: none;
    }}

    /* Buttons */
    QPushButton {{
        background-color: {p["card"]};
        border: 1px solid {p["border"]};
        border-radius: 9px;
        padding: 6px 13px;
        min-height: 20px;
        color: {p["text_primary"]};
        font-weight: 500;
    }}
    QPushButton:hover {{
        background-color: {p["card_hover"]};
        border-color: {p["border_strong"]};
    }}
    QPushButton:pressed {{
        background-color: {p["surface"]};
    }}
    QPushButton:disabled {{
        color: {p["text_muted"]};
        background-color: {p["sidebar"]};
        border-color: {p["border"]};
    }}

    QPushButton#PlayButton {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {p["play"]}, stop:1 {p["play2"]});
        border: none;
        border-radius: 10px;
        color: #FFFFFF;
        font-weight: 700;
        padding: 10px 18px;
        font-size: 14px;
    }}
    QPushButton#PlayButton:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {p["play_hover"]}, stop:1 {p["play"]});
    }}
    QPushButton#PlayButton:pressed {{
        background-color: {p["play2"]};
    }}

    QPushButton#StopTrackButton {{
        background-color: #0F2E24;
        border: 1.5px solid {p["play"]};
        border-radius: 10px;
        color: #34D399;
        font-weight: 700;
        padding: 10px 14px;
        font-size: 13px;
    }}
    QPushButton#StopTrackButton:hover {{
        background-color: #3A151A;
        border-color: {p["danger"]};
        color: #FCA5A5;
    }}

    QPushButton#AccentButton {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {p["accent"]}, stop:1 {p["accent2"]});
        border: none;
        border-radius: 9px;
        color: {p["accent_fg"]};
        font-weight: 700;
        padding: 7px 14px;
    }}
    QPushButton#AccentButton:hover {{
        background-color: {p["accent_hover"]};
        color: {p["accent_fg"]};
    }}

    QPushButton#SecondaryButton {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 9px;
        color: {p["text_primary"]};
        font-weight: 600;
        padding: 7px 12px;
    }}
    QPushButton#SecondaryButton:hover {{
        background-color: {p["card_hover"]};
        border-color: {p["accent"]};
    }}

    QPushButton#DangerButton {{
        background-color: #2E1418;
        border: 1px solid #5C2229;
        border-radius: 9px;
        color: #FCA5A5;
        font-weight: 600;
        padding: 7px 12px;
    }}
    QPushButton#DangerButton:hover {{
        background-color: {p["danger"]};
        border-color: {p["danger"]};
        color: #FFFFFF;
    }}

    QPushButton#GhostButton {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        color: {p["text_secondary"]};
        padding: 6px 10px;
    }}
    QPushButton#GhostButton:hover {{
        background-color: {p["card"]};
        color: {p["text_primary"]};
    }}

    QPushButton#SegmentButton {{
        background-color: transparent;
        border: none;
        border-radius: 7px;
        color: {p["text_secondary"]};
        padding: 5px 10px;
        font-weight: 600;
        font-size: 12px;
    }}
    QPushButton#SegmentButton:hover {{
        color: {p["text_primary"]};
    }}
    QPushButton#SegmentButton:checked {{
        background-color: {p["nav_active_bg"]};
        color: {p["accent"]};
    }}

    QPushButton#ChipButton {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 13px;
        color: {p["text_secondary"]};
        padding: 4px 12px;
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#ChipButton:hover {{
        border-color: {p["accent"]};
        color: {p["text_primary"]};
    }}
    QPushButton#ChipButton:checked {{
        background-color: {p["nav_active_bg"]};
        border-color: {p["accent"]};
        color: {p["accent"]};
        font-weight: 700;
    }}

    QFrame#SegmentGroup {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 9px;
    }}

    /* Detail Panel */
    #DetailPanel {{
        background-color: {p["sidebar"]};
        border-left: 1px solid {p["border"]};
    }}

    QFrame#StatBox {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 10px;
    }}

    /* List Row */
    QFrame#GameListRow {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 12px;
    }}
    QFrame#GameListRow:hover {{
        background-color: {p["card"]};
        border-color: {p["border_strong"]};
    }}
    QFrame#GameListRow[selected="true"] {{
        background-color: {p["nav_active_bg"]};
        border: 1.5px solid {p["accent"]};
    }}
    QFrame#GameListRow[running="true"] {{
        border: 1.5px solid {p["play"]};
    }}

    /* ProgressBar */
    QProgressBar {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 6px;
        text-align: center;
        color: {p["text_primary"]};
        height: 10px;
        font-size: 11px;
    }}
    QProgressBar::chunk {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {p["accent"]}, stop:1 {p["accent2"]});
        border-radius: 5px;
    }}

    /* CheckBox */
    QCheckBox {{
        spacing: 8px;
        color: {p["text_primary"]};
    }}
    QCheckBox::indicator {{
        width: 17px;
        height: 17px;
        border-radius: 5px;
        border: 1.5px solid {p["border_strong"]};
        background-color: {p["surface"]};
    }}
    QCheckBox::indicator:hover {{
        border-color: {p["accent"]};
    }}
    QCheckBox::indicator:checked {{
        background-color: {p["accent"]};
        border-color: {p["accent"]};
        image: url("{check_url}");
    }}

    /* Gaming Sliders */
    QSlider::groove:horizontal {{
        height: 6px;
        border-radius: 3px;
        background-color: {p["bg"]};
        border: 1px solid {p["border"]};
    }}
    QSlider::sub-page:horizontal {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {p["accent"]}, stop:1 {p["accent2"]});
        border-radius: 3px;
    }}
    QSlider::add-page:horizontal {{
        background-color: {p["surface"]};
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        width: 16px;
        height: 16px;
        margin: -6px 0px;
        border-radius: 8px;
        background-color: {p["text_primary"]};
        border: 2.5px solid {p["accent"]};
    }}
    QSlider::handle:horizontal:hover {{
        background-color: {p["accent"]};
        border-color: {p["text_primary"]};
    }}

    /* Context Menu */
    QMenu {{
        background-color: {p["surface"]};
        border: 1px solid {p["border_strong"]};
        border-radius: 10px;
        padding: 5px;
        color: {p["text_primary"]};
    }}
    QMenu::item {{
        padding: 7px 18px 7px 12px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background-color: {p["nav_active_bg"]};
        color: {p["accent"]};
    }}
    QMenu::separator {{
        height: 1px;
        background-color: {p["border"]};
        margin: 4px 8px;
    }}

    /* ListWidget & TableWidget */
    QListWidget, QTableWidget {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 10px;
        outline: none;
        gridline-color: {p["border"]};
    }}
    QListWidget::item {{
        padding: 6px 10px;
        border-radius: 6px;
    }}
    QListWidget::item:selected {{
        background-color: {p["nav_active_bg"]};
        color: {p["accent"]};
    }}
    QListWidget::indicator:checked {{
        background-color: {p["accent"]};
        border-color: {p["accent"]};
        image: url("{check_url}");
    }}
    QHeaderView::section {{
        background-color: {p["card"]};
        color: {p["text_secondary"]};
        padding: 7px 10px;
        border: none;
        border-bottom: 1px solid {p["border"]};
        font-weight: 600;
    }}

    /* TabWidget */
    QTabWidget::pane {{
        border: 1px solid {p["border"]};
        border-radius: 12px;
        background-color: {p["sidebar"]};
        top: -1px;
    }}
    QTabBar::tab {{
        background-color: {p["surface"]};
        color: {p["text_secondary"]};
        border: 1px solid {p["border"]};
        border-bottom: none;
        padding: 9px 22px;
        min-width: 148px;
        margin-right: 4px;
        border-top-left-radius: 9px;
        border-top-right-radius: 9px;
        font-weight: 700;
    }}
    QTabBar::tab:hover {{
        color: {p["text_primary"]};
        background-color: {p["card"]};
    }}
    QTabBar::tab:selected {{
        background-color: {p["sidebar"]};
        color: {p["accent"]};
        border-color: {p["border"]};
        border-bottom: 2px solid {p["accent"]};
        font-weight: 700;
    }}

    /* ToolTip */
    QToolTip {{
        background-color: {p["card"]};
        color: {p["text_primary"]};
        border: 1px solid {p["border_strong"]};
        border-radius: 7px;
        padding: 5px 9px;
        font-size: 12px;
    }}
    """
