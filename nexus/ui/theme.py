from typing import Optional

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

DEFAULT_THEME = "cyber_nebula"
_current_theme_name = DEFAULT_THEME
PALETTE = dict(THEMES[DEFAULT_THEME])


def get_theme(name: Optional[str] = None) -> dict:
    if name and name in THEMES:
        return THEMES[name]
    return THEMES.get(_current_theme_name, THEMES[DEFAULT_THEME])


def set_current_theme(name: str) -> dict:
    global _current_theme_name, PALETTE
    _current_theme_name = name if name in THEMES else DEFAULT_THEME
    PALETTE = dict(THEMES[_current_theme_name])
    return PALETTE


def get_current_theme() -> dict:
    return THEMES.get(_current_theme_name, THEMES[DEFAULT_THEME])


def get_current_theme_name() -> str:
    return _current_theme_name


def get_stylesheet(theme_name: Optional[str] = None) -> str:
    if theme_name:
        set_current_theme(theme_name)
    p = get_current_theme()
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
        padding: 7px 12px;
        color: {p["text_primary"]};
        selection-background-color: {p["accent"]};
        selection-color: {p["accent_fg"]};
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
        image: none;
        width: 0px;
        height: 0px;
        border-left: 4px solid transparent;
        border-right: 4px solid transparent;
        border-top: 5px solid {p["text_secondary"]};
        margin-right: 8px;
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
        padding: 7px 14px;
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
        border: 1px solid {p["border_strong"]};
        background-color: {p["surface"]};
    }}
    QCheckBox::indicator:hover {{
        border-color: {p["accent"]};
    }}
    QCheckBox::indicator:checked {{
        background-color: {p["accent"]};
        border-color: {p["accent"]};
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
        padding: 9px 20px;
        min-width: 120px;
        margin-right: 4px;
        border-top-left-radius: 9px;
        border-top-right-radius: 9px;
        font-weight: 600;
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
        border: 1px solid {p["accent"]};
        border-radius: 6px;
        padding: 5px 8px;
    }}
    """
