from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QAction,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ... import APP_VERSION
from ...config import ASSETS_DIR, PRESENCE_MODES, get_platform_info
from ...models import GameFolder, SystemStats
from ..avatar_utils import render_avatar_pixmap
from ..theme import get_current_theme
from .game_card import GAME_DRAG_MIME


class _NavButton(QPushButton):
    game_dropped = pyqtSignal(int)

    def __init__(
        self,
        label: str,
        count: int = 0,
        dot_color: Optional[str] = None,
        accept_game_drop: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("NavItem")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(36)
        self._accept_game_drop = accept_game_drop
        self._drag_hover = False
        if accept_game_drop:
            self.setAcceptDrops(True)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 10, 0)
        row.setSpacing(9)

        if dot_color:
            dot = QLabel()
            dot.setFixedSize(8, 8)
            dot.setStyleSheet(f"background-color: {dot_color}; border-radius: 4px;")
            dot.setAttribute(Qt.WA_TransparentForMouseEvents)
            row.addWidget(dot)

        self._title_lbl = QLabel(label)
        self._title_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self._title_lbl, 1)

        self._count_lbl = QLabel(str(count))
        self._count_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._count_lbl.setAlignment(Qt.AlignCenter)
        self._count_lbl.setMinimumWidth(24)
        self._count_lbl.setFixedHeight(20)
        row.addWidget(self._count_lbl, 0, Qt.AlignVCenter)
        self.toggled.connect(self._sync_text_color)
        self._sync_text_color(False)

    def _parse_dropped_game_id(self, event) -> Optional[int]:
        md = event.mimeData()
        if md is None or not md.hasFormat(GAME_DRAG_MIME):
            return None
        try:
            raw = bytes(md.data(GAME_DRAG_MIME)).decode("utf-8").strip()
            gid = int(raw)
            return gid if gid > 0 else None
        except Exception:
            return None

    def _set_drag_hover(self, active: bool) -> None:
        if self._drag_hover == active:
            return
        self._drag_hover = active
        if active:
            theme = get_current_theme()
            self.setStyleSheet(
                f"QPushButton#NavItem {{ background-color: {theme['nav_active_bg']}; "
                f"border: 1.5px dashed {theme['accent']}; border-radius: 9px; }}"
            )
        else:
            self.setStyleSheet("")

    def dragEnterEvent(self, event):
        if self._accept_game_drop and self._parse_dropped_game_id(event) is not None:
            event.acceptProposedAction()
            self._set_drag_hover(True)
            return
        event.ignore()

    def dragMoveEvent(self, event):
        if self._accept_game_drop and self._parse_dropped_game_id(event) is not None:
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drag_hover(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_drag_hover(False)
        if self._accept_game_drop:
            gid = self._parse_dropped_game_id(event)
            if gid is not None:
                event.acceptProposedAction()
                self.game_dropped.emit(gid)
                return
        event.ignore()

    def _sync_text_color(self, checked: bool) -> None:
        theme = get_current_theme()
        if checked:
            self._title_lbl.setStyleSheet(f"background: transparent; color: {theme['accent']}; font-weight: 700;")
            self._count_lbl.setStyleSheet(
                f"background-color: {theme['card_hover']}; color: {theme['accent']}; border-radius: 10px; "
                "font-size: 11px; font-weight: 700; padding: 0px 6px;"
            )
        else:
            self._title_lbl.setStyleSheet(f"background: transparent; color: {theme['text_secondary']}; font-weight: 500;")
            self._count_lbl.setStyleSheet(
                f"background-color: {theme['card']}; color: {theme['text_muted']}; border-radius: 10px; "
                "font-size: 11px; font-weight: 600; padding: 0px 6px;"
            )

    def refresh_theme(self) -> None:
        self._sync_text_color(self.isChecked())

    def set_count(self, count: int) -> None:
        self._count_lbl.setText(str(count))

    def set_badge_alert(self, count: int) -> None:
        n = max(0, int(count or 0))
        self._count_lbl.setText(str(min(99, n)))
        if n > 0:
            self._count_lbl.setStyleSheet(
                "background-color: #EF4444; color: #FFFFFF; border-radius: 10px; "
                "font-size: 10px; font-weight: 800; padding: 0px 6px;"
            )
        else:
            self._sync_text_color(self.isChecked())


class _AccountCard(QPushButton):
    presence_mode_selected = pyqtSignal(str)
    custom_status_edit_requested = pyqtSignal()
    copy_friend_code_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AccountCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(52)
        self._signed_in = False
        self._display_name = ""
        self._email = ""
        self._avatar_color = "#38BDF8"
        self._avatar_local_path = ""
        self._avatar_frame = "none"
        self._avatar_preset = ""
        self._presence_mode = "online"
        self._friend_code = ""
        self._status_text = ""

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 0, 8, 0)
        row.setSpacing(8)

        self._avatar_lbl = QLabel("N")
        self._avatar_lbl.setFixedSize(36, 36)
        self._avatar_lbl.setAlignment(Qt.AlignCenter)
        self._avatar_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self._avatar_lbl)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        self._name_lbl = QLabel("Đăng nhập Nexus")
        self._name_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._sub_lbl = QLabel("Chế độ Khách • Offline")
        self._sub_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        text_col.addWidget(self._name_lbl)
        text_col.addWidget(self._sub_lbl)
        row.addLayout(text_col, 1)

        self._status_btn = QPushButton("●")
        self._status_btn.setFixedSize(22, 22)
        self._status_btn.setCursor(Qt.PointingHandCursor)
        self._status_btn.setToolTip("Đổi nhanh trạng thái Online / Vắng / Bận / Ẩn")
        self._status_btn.clicked.connect(self._show_status_menu)
        self._status_btn.hide()
        row.addWidget(self._status_btn)

        self._chev_lbl = QLabel("›")
        self._chev_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self._chev_lbl)
        self.refresh_theme()

    def _show_status_menu(self) -> None:
        menu = QMenu(self)
        for key in ("online", "away", "busy", "invisible"):
            info = PRESENCE_MODES[key]
            act = QAction(info["label"], menu)
            act.setCheckable(True)
            act.setChecked(self._presence_mode == key)
            act.triggered.connect(lambda checked=False, k=key: self.presence_mode_selected.emit(k))
            menu.addAction(act)
        menu.addSeparator()
        a_msg = QAction("Sửa dòng trạng thái...", menu)
        a_msg.triggered.connect(self.custom_status_edit_requested.emit)
        menu.addAction(a_msg)
        if self._friend_code:
            safe_fc = self._friend_code.replace("&", "&&")
            a_copy = QAction(f"Sao chép mã ({safe_fc})", menu)
            a_copy.triggered.connect(self.copy_friend_code_requested.emit)
            menu.addAction(a_copy)
        menu.exec_(self._status_btn.mapToGlobal(self._status_btn.rect().bottomLeft()))

    def set_account_state(
        self,
        signed_in: bool,
        display_name: str = "",
        email: str = "",
        avatar_color: str = "#38BDF8",
        status_text: str = "",
        avatar_local_path: str = "",
        avatar_frame: str = "none",
        avatar_preset: str = "",
        presence_mode: str = "online",
        friend_code: str = "",
    ) -> None:
        self._signed_in = bool(signed_in)
        self._display_name = (display_name or "").strip()
        self._email = (email or "").strip()
        self._avatar_color = (avatar_color or "#38BDF8").strip()
        self._avatar_local_path = (avatar_local_path or "").strip()
        self._avatar_frame = (avatar_frame or "none").strip()
        self._avatar_preset = (avatar_preset or "").strip()
        self._presence_mode = presence_mode if presence_mode in PRESENCE_MODES else "online"
        self._friend_code = (friend_code or "").strip()
        self._status_text = (status_text or "").strip()
        if self._signed_in:
            shown = self._display_name or (self._email.split("@", 1)[0] if "@" in self._email else "Game thủ")
            self._name_lbl.setText(shown)
            pm = render_avatar_pixmap(
                36,
                display_name=shown,
                avatar_color=self._avatar_color,
                photo_path=self._avatar_local_path,
                avatar_frame=self._avatar_frame,
                avatar_preset=self._avatar_preset,
                presence_dot=self._presence_mode,
                dot_border_color=get_current_theme()["card"],
            )
            self._avatar_lbl.setPixmap(pm)
            self._avatar_lbl.setText("")
            self._avatar_lbl.setStyleSheet("background: transparent;")
            mode_lbl = PRESENCE_MODES.get(self._presence_mode, PRESENCE_MODES["online"])["label"]
            self._sub_lbl.setText(self._status_text or f"● {mode_lbl}")
            self._status_btn.show()
            tip = f"{shown} ({self._friend_code or self._email})" if (self._friend_code or self._email) else shown
            self.setToolTip(f"Tài khoản: {tip} — bấm để xem hồ sơ & đồng bộ")
        else:
            self._avatar_lbl.clear()
            self._name_lbl.setText("Đăng nhập Nexus")
            self._avatar_lbl.setText("N")
            self._sub_lbl.setText(self._status_text or "Chế độ Khách • Offline")
            self._status_btn.hide()
            self.setToolTip("Đăng nhập hoặc đăng ký tài khoản Nexus để đồng bộ thư viện")
        self.refresh_theme()

    def refresh_theme(self) -> None:
        theme = get_current_theme()
        self.setStyleSheet(
            f"QPushButton#AccountCard {{ background-color: {theme['card']}; "
            f"border: 1px solid {theme['border']}; border-radius: 10px; text-align: left; }}"
            f"QPushButton#AccountCard:hover {{ background-color: {theme['card_hover']}; "
            f"border-color: {theme['accent']}; }}"
        )
        if self._signed_in:
            shown = self._display_name or "Game thủ"
            self._avatar_lbl.setPixmap(
                render_avatar_pixmap(
                    36,
                    display_name=shown,
                    avatar_color=self._avatar_color,
                    photo_path=self._avatar_local_path,
                    avatar_frame=self._avatar_frame,
                    avatar_preset=self._avatar_preset,
                    presence_dot=self._presence_mode,
                    dot_border_color=theme["card"],
                )
            )
            self._avatar_lbl.setStyleSheet("background: transparent;")
            self._name_lbl.setStyleSheet(
                f"background: transparent; color: {theme['text_primary']}; font-size: 12px; font-weight: 700;"
            )
            pcol = PRESENCE_MODES.get(self._presence_mode, PRESENCE_MODES["online"])["color"]
            sub_col = "#34D399" if "đồng bộ" in self._sub_lbl.text().lower() else pcol
            self._sub_lbl.setStyleSheet(
                f"background: transparent; color: {sub_col}; font-size: 10px; font-weight: 600;"
            )
            self._status_btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid {theme['border']}; "
                f"border-radius: 11px; color: {pcol}; font-size: 11px; padding: 0px; }}"
                f"QPushButton:hover {{ border-color: {pcol}; background-color: {theme['card_hover']}; }}"
            )
        else:
            self._avatar_lbl.setStyleSheet(
                f"background-color: {theme['bg']}; color: {theme['text_muted']}; "
                f"border: 1px solid {theme['border']}; border-radius: 18px; font-size: 13px; font-weight: 800;"
            )
            self._name_lbl.setStyleSheet(
                f"background: transparent; color: {theme['text_primary']}; font-size: 12px; font-weight: 700;"
            )
            self._sub_lbl.setStyleSheet(
                f"background: transparent; color: {theme['text_muted']}; font-size: 10px; font-weight: 500;"
            )
        self._chev_lbl.setStyleSheet(
            f"background: transparent; color: {theme['text_muted']}; font-size: 16px; font-weight: 600;"
        )


class Sidebar(QWidget):
    filter_changed = pyqtSignal(str, object)  # kind ('collection'|'folder'|'platform'|'tag'), value
    account_clicked = pyqtSignal()
    presence_mode_changed = pyqtSignal(str)
    custom_status_edit_requested = pyqtSignal()
    copy_friend_code_requested = pyqtSignal()
    settings_clicked = pyqtSignal()
    update_clicked = pyqtSignal()
    create_folder_clicked = pyqtSignal()
    manage_folders_clicked = pyqtSignal()
    edit_folder_requested = pyqtSignal(int)
    delete_folder_requested = pyqtSignal(int)
    move_folder_requested = pyqtSignal(int, int)      # folder_id, delta (-1 up, +1 down)
    game_dropped_on_folder = pyqtSignal(int, int)     # game_id, folder_id
    low_ram_toggled = pyqtSignal(bool)
    trim_ram_clicked = pyqtSignal()
    shortcuts_clicked = pyqtSignal()
    console_clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(222)
        self._buttons: list[_NavButton] = []
        self._active_key: tuple[str, object] = ("collection", "all")
        self._has_update = False
        self._upd_badge_text = f"v{APP_VERSION}"
        self._last_cpu_color = ""
        self._last_ram_color = ""
        self._last_batt_color = ""
        self._monitor_paused = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 16, 12, 14)
        root.setSpacing(10)

        # Brand Header
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 0, 4, 8)
        brand_row.setSpacing(10)

        logo_lbl = QLabel()
        logo_lbl.setFixedSize(36, 36)
        icon_png = ASSETS_DIR / "app_icon.png"
        if icon_png.is_file():
            pm = QPixmap(str(icon_png)).scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            logo_lbl.setPixmap(pm)
        else:
            logo_lbl.setText("N")
            logo_lbl.setAlignment(Qt.AlignCenter)
            logo_lbl.setStyleSheet(
                "background-color: #38BDF8; color: #0B0F17; font-size: 18px; font-weight: 800; border-radius: 10px;"
            )
        brand_row.addWidget(logo_lbl)

        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        name_lbl = QLabel("NEXUS")
        name_lbl.setStyleSheet("font-size: 17px; font-weight: 800; color: #F8FAFC; letter-spacing: 1px;")
        sub_lbl = QLabel("Game Launcher")
        sub_lbl.setStyleSheet("font-size: 11px; color: #64748B; font-weight: 500;")
        brand_text.addWidget(name_lbl)
        brand_text.addWidget(sub_lbl)
        brand_row.addLayout(brand_text)
        brand_row.addStretch()
        root.addLayout(brand_row)

        # Compact Account Profile Card (opens AccountDialog)
        self._account_card = _AccountCard()
        self._account_card.clicked.connect(self.account_clicked.emit)
        self._account_card.presence_mode_selected.connect(self.presence_mode_changed.emit)
        self._account_card.custom_status_edit_requested.connect(self.custom_status_edit_requested.emit)
        self._account_card.copy_friend_code_requested.connect(self.copy_friend_code_requested.emit)
        root.addWidget(self._account_card)

        self._account_divider = QFrame()
        self._account_divider.setFrameShape(QFrame.HLine)
        self._account_divider.setFixedHeight(1)
        self._account_divider.setStyleSheet(f"background-color: {get_current_theme()['border']}; border: none;")
        root.addWidget(self._account_divider)

        # Scrollable nav area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)

        self._nav_container = QWidget()
        self._nav_layout = QVBoxLayout(self._nav_container)
        self._nav_layout.setContentsMargins(0, 0, 2, 0)
        self._nav_layout.setSpacing(3)

        # Collections section
        lbl_col = QLabel("BỘ SƯU TẬP")
        lbl_col.setObjectName("SectionLabel")
        self._nav_layout.addWidget(lbl_col)

        self._btn_all = self._make_btn("Tất cả game", "collection", "all", "#38BDF8")
        self._btn_recent = self._make_btn("Chơi gần đây", "collection", "recent", "#818CF8")
        self._btn_fav = self._make_btn("Yêu thích", "collection", "favorites", "#F59E0B")
        self._btn_running = self._make_btn("Đang chạy", "collection", "running", "#10B981")
        self._btn_hidden = self._make_btn("Game đã ẩn", "collection", "hidden", "#64748B")
        self._btn_launchers = self._make_btn("Trình khởi chạy", "collection", "launchers", "#A78BFA")
        self._btn_stats = self._make_btn("Thống kê", "collection", "stats", "#34D399")
        self._btn_friends = self._make_btn("Bạn bè & Chat", "collection", "friends", "#38BDF8")
        self._btn_media = self._make_btn("Khoảnh khắc", "collection", "media", "#F472B6")
        self._btn_storage = self._make_btn("Ổ cứng & Dọn", "collection", "storage", "#FB923C")
        self._btn_running.hide()
        self._btn_hidden.hide()
        self._btn_all.setChecked(True)

        # Dynamic Custom Folders container
        folder_hdr = QHBoxLayout()
        folder_hdr.setContentsMargins(0, 12, 2, 0)
        folder_hdr.setSpacing(4)
        self._folder_section_lbl = QLabel("THƯ MỤC")
        self._folder_section_lbl.setObjectName("SectionLabel")
        folder_hdr.addWidget(self._folder_section_lbl)
        folder_hdr.addStretch()

        btn_manage_f = QPushButton("Quản lý")
        btn_manage_f.setObjectName("GhostButton")
        btn_manage_f.setCursor(Qt.PointingHandCursor)
        btn_manage_f.setToolTip("Quản lý thư mục và thêm / bớt trò chơi")
        btn_manage_f.setStyleSheet(
            "QPushButton { font-size: 11px; color: #7A88A8; padding: 1px 4px; border: none; }"
            "QPushButton:hover { color: #38BDF8; }"
        )
        btn_manage_f.clicked.connect(self.manage_folders_clicked.emit)
        folder_hdr.addWidget(btn_manage_f)

        btn_add_f = QPushButton("+")
        btn_add_f.setObjectName("GhostButton")
        btn_add_f.setFixedSize(20, 20)
        btn_add_f.setCursor(Qt.PointingHandCursor)
        btn_add_f.setToolTip("Tạo thư mục mới")
        btn_add_f.setStyleSheet(
            "QPushButton { font-size: 14px; font-weight: 700; color: #7A88A8; padding: 0px; border-radius: 5px; border: none; }"
            "QPushButton:hover { color: #38BDF8; background-color: rgba(56,189,248,0.12); }"
        )
        btn_add_f.clicked.connect(self.create_folder_clicked.emit)
        folder_hdr.addWidget(btn_add_f)

        self._nav_layout.addLayout(folder_hdr)
        self._folder_layout = QVBoxLayout()
        self._folder_layout.setSpacing(3)
        self._nav_layout.addLayout(self._folder_layout)

        # Dynamic Platforms container
        self._plat_section_lbl = QLabel("NỀN TẢNG")
        self._plat_section_lbl.setObjectName("SectionLabel")
        self._plat_section_lbl.setContentsMargins(0, 12, 0, 0)
        self._nav_layout.addWidget(self._plat_section_lbl)
        self._plat_layout = QVBoxLayout()
        self._plat_layout.setSpacing(3)
        self._nav_layout.addLayout(self._plat_layout)

        # Dynamic Tags container
        self._tag_section_lbl = QLabel("THỂ LOẠI")
        self._tag_section_lbl.setObjectName("SectionLabel")
        self._tag_section_lbl.setContentsMargins(0, 12, 0, 0)
        self._nav_layout.addWidget(self._tag_section_lbl)
        self._tag_layout = QVBoxLayout()
        self._tag_layout.setSpacing(3)
        self._nav_layout.addLayout(self._tag_layout)

        self._nav_layout.addStretch()
        scroll.setWidget(self._nav_container)
        root.addWidget(scroll, 1)

        # Settings + Shortcuts footer row
        foot_row = QHBoxLayout()
        foot_row.setContentsMargins(0, 0, 0, 0)
        foot_row.setSpacing(6)

        self._btn_settings = QPushButton()
        self._btn_settings.setObjectName("NavItem")
        self._btn_settings.setCursor(Qt.PointingHandCursor)
        self._btn_settings.setFixedHeight(36)
        self._btn_settings.setToolTip("Mở cài đặt ứng dụng")
        self._btn_settings.clicked.connect(self.settings_clicked.emit)
        sr = QHBoxLayout(self._btn_settings)
        sr.setContentsMargins(12, 0, 10, 0)
        sr.setSpacing(8)
        self._set_icon_lbl = QLabel("⚙")
        self._set_icon_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._set_icon_lbl.setStyleSheet("background: transparent; font-size: 14px; color: #38BDF8;")
        self._set_txt_lbl = QLabel("Cài đặt")
        self._set_txt_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._set_txt_lbl.setStyleSheet("background: transparent; font-size: 13px; font-weight: 600; color: #E2E8F0;")
        sr.addWidget(self._set_icon_lbl)
        sr.addWidget(self._set_txt_lbl, 1)
        foot_row.addWidget(self._btn_settings, 1)

        btn_console = QPushButton("TV")
        btn_console.setObjectName("NavItem")
        btn_console.setFixedSize(36, 36)
        btn_console.setStyleSheet("text-align: center; padding: 0px; font-size: 11px; font-weight: 800; color: #38BDF8;")
        btn_console.setCursor(Qt.PointingHandCursor)
        btn_console.setToolTip("Mở chế độ Console toàn màn hình (F10)")
        btn_console.clicked.connect(self.console_clicked.emit)
        foot_row.addWidget(btn_console)

        btn_help = QPushButton("?")
        btn_help.setObjectName("NavItem")
        btn_help.setFixedSize(36, 36)
        btn_help.setStyleSheet("text-align: center; padding: 0px; font-size: 13px; font-weight: 800;")
        btn_help.setCursor(Qt.PointingHandCursor)
        btn_help.setToolTip("Bảng phím tắt & Hướng dẫn nhanh (F1)")
        btn_help.clicked.connect(self.shortcuts_clicked.emit)
        foot_row.addWidget(btn_help)
        root.addLayout(foot_row)

        # Persistent in-app Update button
        self._btn_update = QPushButton()
        self._btn_update.setObjectName("NavItem")
        self._btn_update.setCursor(Qt.PointingHandCursor)
        self._btn_update.setFixedHeight(36)
        self._btn_update.setToolTip(f"Phiên bản hiện tại v{APP_VERSION} — bấm để kiểm tra bản mới")
        self._btn_update.clicked.connect(self.update_clicked.emit)

        upd_row = QHBoxLayout(self._btn_update)
        upd_row.setContentsMargins(12, 0, 10, 0)
        upd_row.setSpacing(8)
        self._upd_dot = QLabel()
        self._upd_dot.setFixedSize(8, 8)
        self._upd_dot.setAttribute(Qt.WA_TransparentForMouseEvents)
        upd_row.addWidget(self._upd_dot)

        self._upd_lbl = QLabel("Phiên bản")
        self._upd_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        upd_row.addWidget(self._upd_lbl, 1)

        self._upd_pill = QLabel(f"v{APP_VERSION}")
        self._upd_pill.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._upd_pill.setAlignment(Qt.AlignCenter)
        self._upd_pill.setFixedHeight(20)
        upd_row.addWidget(self._upd_pill, 0, Qt.AlignVCenter)
        self._sync_update_style()
        root.addWidget(self._btn_update)

        # Laptop Hardware Monitor card
        mon_card = QFrame()
        mon_card.setObjectName("MonitorCard")
        mon_layout = QVBoxLayout(mon_card)
        mon_layout.setContentsMargins(12, 10, 12, 10)
        mon_layout.setSpacing(6)

        mon_hdr = QHBoxLayout()
        mon_hdr.setContentsMargins(0, 0, 0, 0)
        mon_hdr.setSpacing(6)
        mon_title = QLabel("HỆ THỐNG LAPTOP")
        mon_title.setStyleSheet("font-size: 10px; font-weight: 700; color: #64748B; letter-spacing: 0.6px;")
        mon_hdr.addWidget(mon_title)
        mon_hdr.addStretch()

        self._btn_lite = QPushButton("Siêu nhẹ")
        self._btn_lite.setCheckable(True)
        self._btn_lite.setCursor(Qt.PointingHandCursor)
        self._btn_lite.setFixedHeight(20)
        self._btn_lite.setToolTip("Chế độ Máy yếu: giảm tối đa RAM & CPU nền, tắt ảnh nền mờ")
        self._btn_lite.toggled.connect(self._on_lite_toggled)
        mon_hdr.addWidget(self._btn_lite)
        self._sync_lite_btn_style(False)
        mon_layout.addLayout(mon_hdr)

        # CPU row
        cpu_row = QHBoxLayout()
        cpu_row.addWidget(self._tiny_lbl("CPU"))
        self._cpu_val = self._tiny_val("0%")
        cpu_row.addStretch()
        cpu_row.addWidget(self._cpu_val)
        mon_layout.addLayout(cpu_row)
        self._cpu_bar = self._mini_bar("#38BDF8")
        mon_layout.addWidget(self._cpu_bar)

        # RAM row
        ram_row = QHBoxLayout()
        ram_row.addWidget(self._tiny_lbl("RAM"))
        self._ram_val = self._tiny_val("0%")
        ram_row.addStretch()
        ram_row.addWidget(self._ram_val)
        mon_layout.addLayout(ram_row)
        self._ram_bar = self._mini_bar("#818CF8")
        mon_layout.addWidget(self._ram_bar)

        # Battery row
        self._batt_row_widget = QWidget()
        batt_row = QHBoxLayout(self._batt_row_widget)
        batt_row.setContentsMargins(0, 2, 0, 0)
        batt_row.addWidget(self._tiny_lbl("Pin"))
        batt_row.addStretch()
        self._batt_val = self._tiny_val("—")
        batt_row.addWidget(self._batt_val)
        mon_layout.addWidget(self._batt_row_widget)

        # Live Nexus RAM readout & 1-click trim
        app_ram_row = QHBoxLayout()
        app_ram_row.setContentsMargins(0, 2, 0, 0)
        app_ram_row.addWidget(self._tiny_lbl("Nexus RAM"))
        app_ram_row.addStretch()
        self._btn_app_ram = QPushButton("— MB")
        self._btn_app_ram.setObjectName("GhostButton")
        self._btn_app_ram.setCursor(Qt.PointingHandCursor)
        self._btn_app_ram.setFixedHeight(20)
        self._btn_app_ram.setToolTip("RAM thực tế Nexus đang dùng — bấm để giải phóng RAM ngay!")
        self._btn_app_ram.setStyleSheet(
            "QPushButton { font-size: 11px; color: #34D399; font-weight: 700; padding: 0px 4px; border: none; }"
            "QPushButton:hover { color: #6EE7B7; text-decoration: underline; }"
        )
        self._btn_app_ram.clicked.connect(self.trim_ram_clicked.emit)
        app_ram_row.addWidget(self._btn_app_ram)
        mon_layout.addLayout(app_ram_row)

        root.addWidget(mon_card)

    def _tiny_lbl(self, text: str) -> QLabel:
        l = QLabel(text)
        l.setStyleSheet("font-size: 11px; color: #94A3B8; font-weight: 600;")
        return l

    def _tiny_val(self, text: str) -> QLabel:
        l = QLabel(text)
        l.setStyleSheet("font-size: 11px; color: #E2E8F0; font-weight: 700;")
        return l

    def _mini_bar(self, color: str) -> QProgressBar:
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(5)
        bar.setStyleSheet(
            f"QProgressBar {{ background-color: #0B0F17; border: none; border-radius: 2px; }}"
            f"QProgressBar::chunk {{ background-color: {color}; border-radius: 2px; }}"
        )
        return bar

    def _make_btn(
        self, label: str, kind: str, value: str, dot_color: Optional[str] = None, count: int = 0
    ) -> _NavButton:
        btn = _NavButton(label, count, dot_color)
        btn.setProperty("nav_kind", kind)
        btn.setProperty("nav_value", value)
        btn.clicked.connect(lambda: self._on_nav_clicked(kind, value, btn))
        self._nav_layout.addWidget(btn)
        self._buttons.append(btn)
        return btn

    def _on_nav_clicked(self, kind: str, value: object, clicked_btn: _NavButton) -> None:
        self._active_key = (kind, value)
        for b in self._buttons:
            b.setChecked(b is clicked_btn)
        self.filter_changed.emit(kind, value)

    def _show_folder_context_menu(self, folder_id: int, btn: QPushButton, pos, idx: int = 0, total: int = 1) -> None:
        menu = QMenu(self)
        a_games = QAction("Thêm / bớt trò chơi...", menu)
        a_games.triggered.connect(lambda: self.edit_folder_requested.emit(folder_id))
        menu.addAction(a_games)
        a_edit = QAction("Chỉnh sửa thư mục...", menu)
        a_edit.triggered.connect(lambda: self.edit_folder_requested.emit(folder_id))
        menu.addAction(a_edit)
        if total > 1:
            menu.addSeparator()
            a_up = QAction("Đưa lên trên", menu)
            a_up.setEnabled(idx > 0)
            a_up.triggered.connect(lambda: self.move_folder_requested.emit(folder_id, -1))
            menu.addAction(a_up)
            a_down = QAction("Đưa xuống dưới", menu)
            a_down.setEnabled(idx < total - 1)
            a_down.triggered.connect(lambda: self.move_folder_requested.emit(folder_id, 1))
            menu.addAction(a_down)
        menu.addSeparator()
        a_del = QAction("Xóa thư mục", menu)
        a_del.triggered.connect(lambda: self.delete_folder_requested.emit(folder_id))
        menu.addAction(a_del)
        menu.exec_(btn.mapToGlobal(pos))

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                if w in self._buttons:
                    self._buttons.remove(w)
                w.setParent(None)
                w.deleteLater()

    def update_counts(
        self,
        total: int,
        recent: int,
        favorites: int,
        running: int,
        hidden: int,
        platform_counts: dict[str, int],
        tag_counts: list[tuple[str, int]],
        launcher_count: int = 0,
        folders: Optional[list[tuple[GameFolder, int]]] = None,
        stats_count: int = 0,
    ) -> None:
        self._btn_all.set_count(total)
        self._btn_recent.set_count(recent)
        self._btn_fav.set_count(favorites)
        self._btn_running.set_count(running)
        self._btn_running.setVisible(running > 0)
        self._btn_hidden.set_count(hidden)
        self._btn_hidden.setVisible(hidden > 0)
        self._btn_launchers.set_count(launcher_count)
        self._btn_stats.set_count(stats_count)

        self._clear_layout(self._folder_layout)
        folder_items = list(folders or [])
        if not folder_items:
            empty_btn = QPushButton("+ Tạo thư mục")
            empty_btn.setObjectName("NavItem")
            empty_btn.setCursor(Qt.PointingHandCursor)
            empty_btn.setFixedHeight(32)
            empty_btn.setStyleSheet(
                "QPushButton#NavItem { color: #64748B; font-size: 12px; padding-left: 12px; }"
                "QPushButton#NavItem:hover { color: #38BDF8; }"
            )
            empty_btn.clicked.connect(self.create_folder_clicked.emit)
            self._folder_layout.addWidget(empty_btn)
        else:
            total_f = len(folder_items)
            for idx, (folder, cnt) in enumerate(folder_items):
                if folder.id is None:
                    continue
                fid = folder.id
                btn = _NavButton(folder.name, cnt, folder.color or "#38BDF8", accept_game_drop=True)
                btn.setProperty("nav_kind", "folder")
                btn.setProperty("nav_value", fid)
                btn.setToolTip(
                    (folder.description + "\n" if folder.description else "")
                    + f"Thư mục: {folder.name} ({cnt} trò chơi) • Kéo thả game vào đây • Chuột phải để sửa/sắp xếp"
                )
                btn.clicked.connect(lambda checked=False, f_id=fid, b=btn: self._on_nav_clicked("folder", f_id, b))
                btn.game_dropped.connect(lambda gid, f_id=fid: self.game_dropped_on_folder.emit(gid, f_id))
                btn.setContextMenuPolicy(Qt.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, f_id=fid, b=btn, i=idx, tf=total_f: self._show_folder_context_menu(f_id, b, pos, i, tf)
                )
                if self._active_key == ("folder", fid):
                    btn.setChecked(True)
                self._folder_layout.addWidget(btn)
                self._buttons.append(btn)

        self._clear_layout(self._plat_layout)
        self._plat_section_lbl.setVisible(bool(platform_counts))
        for pkey, cnt in sorted(platform_counts.items(), key=lambda x: -x[1]):
            pinfo = get_platform_info(pkey)
            btn = _NavButton(pinfo["label"], cnt, pinfo["color"])
            btn.setProperty("nav_kind", "platform")
            btn.setProperty("nav_value", pkey)
            btn.clicked.connect(lambda checked=False, k=pkey, b=btn: self._on_nav_clicked("platform", k, b))
            if self._active_key == ("platform", pkey):
                btn.setChecked(True)
            self._plat_layout.addWidget(btn)
            self._buttons.append(btn)

        self._clear_layout(self._tag_layout)
        self._tag_section_lbl.setVisible(bool(tag_counts))
        for tag, cnt in tag_counts[:14]:
            btn = _NavButton(tag, cnt, None)
            btn.setProperty("nav_kind", "tag")
            btn.setProperty("nav_value", tag)
            btn.clicked.connect(lambda checked=False, t=tag, b=btn: self._on_nav_clicked("tag", t, b))
            if self._active_key == ("tag", tag):
                btn.setChecked(True)
            self._tag_layout.addWidget(btn)
            self._buttons.append(btn)

    def _on_lite_toggled(self, checked: bool) -> None:
        self._sync_lite_btn_style(checked)
        self.low_ram_toggled.emit(checked)

    def _sync_lite_btn_style(self, active: bool) -> None:
        if active:
            self._btn_lite.setStyleSheet(
                "QPushButton { background-color: rgba(16, 185, 129, 0.20); color: #34D399; "
                "border: 1px solid #10B981; border-radius: 9px; font-size: 10px; font-weight: 700; padding: 0px 8px; }"
                "QPushButton:hover { background-color: rgba(16, 185, 129, 0.30); }"
            )
        else:
            self._btn_lite.setStyleSheet(
                "QPushButton { background-color: #162033; color: #94A3B8; "
                "border: 1px solid #2A3752; border-radius: 9px; font-size: 10px; font-weight: 600; padding: 0px 8px; }"
                "QPushButton:hover { color: #E2E8F0; border-color: #38BDF8; }"
            )

    def set_low_ram_mode(self, enabled: bool) -> None:
        self._btn_lite.blockSignals(True)
        self._btn_lite.setChecked(bool(enabled))
        self._btn_lite.blockSignals(False)
        self._sync_lite_btn_style(bool(enabled))

    def set_monitor_paused(self, paused: bool) -> None:
        self._monitor_paused = bool(paused)
        if self._monitor_paused:
            self._cpu_val.setText("Tắt")
            self._ram_val.setText("Tiết kiệm")
            self._cpu_bar.setValue(0)
            self._ram_bar.setValue(0)
            self._batt_row_widget.hide()

    def update_app_ram(self, ram_mb: float) -> None:
        if ram_mb > 0:
            self._btn_app_ram.setText(f"{int(round(ram_mb))} MB")

    def update_system_stats(self, stats: SystemStats) -> None:
        if stats.app_ram_mb > 0:
            self.update_app_ram(stats.app_ram_mb)
        if self._monitor_paused:
            return
        cpu = int(round(stats.cpu_percent))
        ram = int(round(stats.ram_percent))
        self._cpu_val.setText(f"{cpu}%")
        self._cpu_bar.setValue(max(0, min(100, cpu)))
        cpu_color = "#EF4444" if cpu >= 85 else ("#F59E0B" if cpu >= 65 else "#38BDF8")
        if cpu_color != self._last_cpu_color:
            self._last_cpu_color = cpu_color
            self._cpu_bar.setStyleSheet(
                f"QProgressBar {{ background-color: #0B0F17; border: none; border-radius: 2px; }}"
                f"QProgressBar::chunk {{ background-color: {cpu_color}; border-radius: 2px; }}"
            )

        self._ram_val.setText(f"{stats.ram_used_gb:.1f}/{stats.ram_total_gb:.0f}G")
        self._ram_bar.setValue(max(0, min(100, ram)))
        ram_color = "#EF4444" if ram >= 88 else ("#F59E0B" if ram >= 72 else "#818CF8")
        if ram_color != self._last_ram_color:
            self._last_ram_color = ram_color
            self._ram_bar.setStyleSheet(
                f"QProgressBar {{ background-color: #0B0F17; border: none; border-radius: 2px; }}"
                f"QProgressBar::chunk {{ background-color: {ram_color}; border-radius: 2px; }}"
            )

        if stats.battery_percent is None:
            self._batt_row_widget.hide()
        else:
            self._batt_row_widget.show()
            status = " (Đang sạc)" if stats.battery_plugged else ""
            self._batt_val.setText(f"{stats.battery_percent}%{status}")
            bcolor = "#EF4444" if (stats.battery_percent <= 20 and not stats.battery_plugged) else "#34D399"
            if bcolor != self._last_batt_color:
                self._last_batt_color = bcolor
                self._batt_val.setStyleSheet(f"font-size: 11px; color: {bcolor}; font-weight: 700;")

    def _sync_update_style(self) -> None:
        theme = get_current_theme()
        if self._has_update:
            self._upd_dot.show()
            self._upd_dot.setStyleSheet("background-color: #10B981; border-radius: 4px;")
            self._upd_lbl.setText("Cập nhật mới")
            self._upd_lbl.setStyleSheet("background: transparent; color: #34D399; font-weight: 700; font-size: 12px;")
            self._upd_pill.setText(self._upd_badge_text or "Mới")
            self._upd_pill.setStyleSheet(
                "background-color: #0D2D22; color: #34D399; border: 1px solid #10B981; "
                "border-radius: 9px; font-size: 10px; font-weight: 700; padding: 0px 6px;"
            )
            self._btn_update.setStyleSheet(
                "QPushButton#NavItem { background-color: rgba(16, 185, 129, 0.10); "
                "border: 1px solid rgba(16, 185, 129, 0.35); border-radius: 9px; }"
                "QPushButton#NavItem:hover { background-color: rgba(16, 185, 129, 0.18); }"
            )
        else:
            self._upd_dot.hide()
            self._upd_lbl.setText("Phiên bản")
            self._upd_lbl.setStyleSheet(
                f"background: transparent; color: {theme['text_muted']}; font-weight: 500; font-size: 12px;"
            )
            self._upd_pill.setText(self._upd_badge_text or f"v{APP_VERSION}")
            self._upd_pill.setStyleSheet(
                f"background-color: {theme['card']}; color: {theme['text_muted']}; "
                "border-radius: 9px; font-size: 10px; font-weight: 600; padding: 0px 6px;"
            )
            self._btn_update.setStyleSheet("")

    def set_update_status(self, has_update: bool, badge_text: str = "", tooltip: str = "") -> None:
        self._has_update = has_update
        self._upd_badge_text = badge_text or f"v{APP_VERSION}"
        if tooltip:
            self._btn_update.setToolTip(tooltip)
        elif has_update:
            self._btn_update.setToolTip(f"Có bản cập nhật mới ({self._upd_badge_text}) — bấm để cập nhật ngay!")
        else:
            self._btn_update.setToolTip(f"Phiên bản hiện tại v{APP_VERSION} — bấm để kiểm tra bản mới")
        self._sync_update_style()

    def set_social_badge(self, count: int) -> None:
        self._btn_friends.set_badge_alert(count)

    def update_account_ui(
        self,
        signed_in: bool,
        display_name: str = "",
        email: str = "",
        avatar_color: str = "#38BDF8",
        status_text: str = "",
        avatar_local_path: str = "",
        avatar_frame: str = "none",
        avatar_preset: str = "",
        presence_mode: str = "online",
        friend_code: str = "",
    ) -> None:
        self._account_card.set_account_state(
            signed_in=signed_in,
            display_name=display_name,
            email=email,
            avatar_color=avatar_color,
            status_text=status_text,
            avatar_local_path=avatar_local_path,
            avatar_frame=avatar_frame,
            avatar_preset=avatar_preset,
            presence_mode=presence_mode,
            friend_code=friend_code,
        )

    def refresh_theme(self) -> None:
        theme = get_current_theme()
        self._account_card.refresh_theme()
        self._account_divider.setStyleSheet(f"background-color: {theme['border']}; border: none;")
        self._set_icon_lbl.setStyleSheet(f"background: transparent; font-size: 14px; color: {theme['accent']};")
        self._set_txt_lbl.setStyleSheet(
            f"background: transparent; font-size: 13px; font-weight: 600; color: {theme['text_primary']};"
        )
        for b in self._buttons:
            b.refresh_theme()
        self._sync_update_style()

    def select_collection(self, collection: str) -> None:
        self._active_key = ("collection", collection)
        mapping = {
            "all": self._btn_all,
            "recent": self._btn_recent,
            "favorites": self._btn_fav,
            "running": self._btn_running,
            "hidden": self._btn_hidden,
            "launchers": self._btn_launchers,
            "stats": self._btn_stats,
            "friends": self._btn_friends,
            "media": self._btn_media,
            "storage": self._btn_storage,
        }
        target = mapping.get(collection, self._btn_all)
        for b in self._buttons:
            b.setChecked(b is target)

    def select_folder(self, folder_id: int) -> None:
        self._active_key = ("folder", folder_id)
        for b in self._buttons:
            is_match = (b.property("nav_kind") == "folder" and b.property("nav_value") == folder_id)
            b.setChecked(is_match)
