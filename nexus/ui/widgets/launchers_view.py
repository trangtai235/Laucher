from typing import Optional

from PyQt5.QtCore import QPoint, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath
from PyQt5.QtWidgets import (
    QAction,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...config import LAUNCHER_CATEGORIES
from ...models import GameLauncherApp
from ...pixmap_cache import get_pixmap_cache
from ...utils import format_relative_time
from ..flow_layout import FlowLayout
from ..theme import get_current_theme


class _LauncherIconBox(QWidget):
    def __init__(self, app: GameLauncherApp, parent=None):
        super().__init__(parent)
        self.app = app
        self.setFixedSize(52, 52)
        raw_pm = get_pixmap_cache().get_sync(app.icon_path, 40, 40) if app.icon_path else None
        self._pm = raw_pm.scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation) if raw_pm is not None else None

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        ac = QColor(self.app.accent_color or "#38BDF8")
        bg = QColor(ac)
        bg.setAlpha(36)
        path = QPainterPath()
        path.addRoundedRect(1, 1, self.width() - 2, self.height() - 2, 13, 13)
        painter.fillPath(path, bg)
        ac_border = QColor(ac)
        ac_border.setAlpha(135)
        painter.setPen(ac_border)
        painter.drawPath(path)

        if self._pm is not None:
            sc = self._pm
            painter.drawPixmap((self.width() - sc.width()) // 2, (self.height() - sc.height()) // 2, sc)
        else:
            painter.setFont(QFont("Segoe UI", 18, QFont.Bold))
            painter.setPen(ac)
            painter.drawText(self.rect(), Qt.AlignCenter, (self.app.name or "L")[:1].upper())


class LauncherCard(QFrame):
    launch_requested = pyqtSignal(int)
    pin_toggled = pyqtSignal(int)
    edit_requested = pyqtSignal(int)
    open_folder_requested = pyqtSignal(int)
    delete_requested = pyqtSignal(int)

    def __init__(self, app: GameLauncherApp, parent=None):
        super().__init__(parent)
        self.app = app
        self.setObjectName("LauncherCard")
        self.setFixedSize(272, 126)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_ctx)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(_LauncherIconBox(app, self))

        info = QVBoxLayout()
        info.setSpacing(3)
        name_lbl = QLabel(app.name)
        name_lbl.setStyleSheet("font-size: 14px; font-weight: 800; color: #F8FAFC;")
        info.addWidget(name_lbl)

        cat_label = LAUNCHER_CATEGORIES.get(app.category, "Cửa hàng Game")
        cat_lbl = QLabel(cat_label)
        ac = app.accent_color or "#38BDF8"
        cat_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {ac};")
        info.addWidget(cat_lbl)

        last_txt = (
            f"Đã mở {app.launch_count} lần • {format_relative_time(app.last_launched_at)}"
            if app.launch_count > 0
            else "Chưa mở lần nào"
        )
        meta_lbl = QLabel(last_txt)
        meta_lbl.setStyleSheet("font-size: 11px; color: #7A88A8;")
        info.addWidget(meta_lbl)
        top.addLayout(info, 1)
        root.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        btn_open = QPushButton("▶  Mở ngay")
        btn_open.setObjectName("PlayButton")
        btn_open.setFixedHeight(30)
        btn_open.setStyleSheet("padding: 2px 12px; font-size: 12px; font-weight: 700;")
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.clicked.connect(lambda: app.id is not None and self.launch_requested.emit(app.id))
        bottom.addWidget(btn_open, 1)

        btn_pin = QPushButton("★ Đã ghim" if app.is_pinned else "☆ Ghim")
        btn_pin.setObjectName("ChipButton")
        btn_pin.setCheckable(True)
        btn_pin.setChecked(app.is_pinned)
        btn_pin.setFixedHeight(30)
        btn_pin.setCursor(Qt.PointingHandCursor)
        btn_pin.clicked.connect(lambda: app.id is not None and self.pin_toggled.emit(app.id))
        bottom.addWidget(btn_pin)

        btn_more = QPushButton("⋯")
        btn_more.setObjectName("GhostButton")
        btn_more.setFixedSize(30, 30)
        btn_more.setStyleSheet("padding: 0px; font-size: 16px; font-weight: 700;")
        btn_more.setCursor(Qt.PointingHandCursor)
        btn_more.clicked.connect(lambda: self._on_ctx(btn_more.rect().bottomLeft() + btn_more.pos()))
        bottom.addWidget(btn_more)
        root.addLayout(bottom)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.app.id is not None:
            self.launch_requested.emit(self.app.id)
        super().mouseDoubleClickEvent(event)

    def _on_ctx(self, pos: QPoint) -> None:
        if self.app.id is None:
            return
        lid = self.app.id
        menu = QMenu(self)
        a_open = QAction(f"▶  Mở {self.app.name}", menu)
        a_open.triggered.connect(lambda: self.launch_requested.emit(lid))
        menu.addAction(a_open)
        a_folder = QAction("Mở thư mục cài đặt", menu)
        a_folder.triggered.connect(lambda: self.open_folder_requested.emit(lid))
        menu.addAction(a_folder)
        menu.addSeparator()
        a_edit = QAction("Chỉnh sửa thông tin", menu)
        a_edit.triggered.connect(lambda: self.edit_requested.emit(lid))
        menu.addAction(a_edit)
        a_pin = QAction("Bỏ ghim khỏi thanh nhanh" if self.app.is_pinned else "Ghim lên thanh nhanh", menu)
        a_pin.triggered.connect(lambda: self.pin_toggled.emit(lid))
        menu.addAction(a_pin)
        menu.addSeparator()
        a_del = QAction("Xóa khỏi danh sách", menu)
        a_del.triggered.connect(lambda: self.delete_requested.emit(lid))
        menu.addAction(a_del)
        menu.exec_(self.mapToGlobal(pos))


class LaunchersView(QWidget):
    launch_requested = pyqtSignal(int)
    scan_clicked = pyqtSignal()
    add_clicked = pyqtSignal()
    pin_toggled = pyqtSignal(int)
    edit_requested = pyqtSignal(int)
    open_folder_requested = pyqtSignal(int)
    delete_requested = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._launchers: list[GameLauncherApp] = []
        self._category = "all"

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        t = QLabel("Trình khởi chạy & Cửa hàng Game")
        t.setStyleSheet("font-size: 19px; font-weight: 800; color: #F8FAFC;")
        sub = QLabel("Gom Steam, Epic, Riot, HoYoPlay, Xbox, giả lập và ứng dụng gaming khác về một nơi để mở 1 chạm.")
        sub.setStyleSheet("font-size: 12px; color: #A8B3CF;")
        title_col.addWidget(t)
        title_col.addWidget(sub)
        hdr.addLayout(title_col, 1)

        btn_scan = QPushButton("Quét Launcher trên máy")
        btn_scan.setObjectName("SecondaryButton")
        btn_scan.setFixedHeight(36)
        btn_scan.setCursor(Qt.PointingHandCursor)
        btn_scan.clicked.connect(self.scan_clicked.emit)
        hdr.addWidget(btn_scan)

        btn_add = QPushButton("+ Thêm Launcher khác")
        btn_add.setObjectName("AccentButton")
        btn_add.setFixedHeight(36)
        btn_add.setCursor(Qt.PointingHandCursor)
        btn_add.clicked.connect(self.add_clicked.emit)
        hdr.addWidget(btn_add)
        root.addLayout(hdr)

        # Category filter chips
        chip_row = QHBoxLayout()
        chip_row.setSpacing(8)
        self._cat_group = QButtonGroup(self)
        self._cat_group.setExclusive(True)
        for key, label in [("all", "Tất cả")] + list(LAUNCHER_CATEGORIES.items()):
            cb = QPushButton(label)
            cb.setObjectName("ChipButton")
            cb.setCheckable(True)
            cb.setChecked(key == "all")
            cb.setCursor(Qt.PointingHandCursor)
            cb.clicked.connect(lambda checked=False, k=key: self._set_category(k))
            self._cat_group.addButton(cb)
            chip_row.addWidget(cb)
        chip_row.addStretch()
        root.addLayout(chip_row)

        # Grid area
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._host = QWidget()
        self._flow = FlowLayout(self._host, margin=2, h_spacing=16, v_spacing=16)
        self._scroll.setWidget(self._host)
        root.addWidget(self._scroll, 1)

        # Empty message
        self._empty = QWidget()
        el = QVBoxLayout(self._empty)
        el.setAlignment(Qt.AlignCenter)
        el.setSpacing(12)
        em_title = QLabel("Chưa có trình khởi chạy nào trong mục này")
        em_title.setAlignment(Qt.AlignCenter)
        em_title.setStyleSheet("font-size: 16px; font-weight: 700; color: #F8FAFC;")
        em_sub = QLabel("Bấm 'Quét Launcher trên máy' để tự động tìm Steam, Epic, Riot, Discord, BlueStacks...\nhoặc kéo thả file .exe / lối tắt .lnk trực tiếp vào cửa sổ này.")
        em_sub.setAlignment(Qt.AlignCenter)
        em_sub.setStyleSheet("font-size: 13px; color: #A8B3CF;")
        el.addWidget(em_title)
        el.addWidget(em_sub)
        erow = QHBoxLayout()
        erow.addStretch()
        b_scan2 = QPushButton("Quét Launcher tự động")
        b_scan2.setObjectName("PlayButton")
        b_scan2.setCursor(Qt.PointingHandCursor)
        b_scan2.clicked.connect(self.scan_clicked.emit)
        b_add2 = QPushButton("+ Thêm thủ công")
        b_add2.setObjectName("SecondaryButton")
        b_add2.setCursor(Qt.PointingHandCursor)
        b_add2.clicked.connect(self.add_clicked.emit)
        erow.addWidget(b_scan2)
        erow.addWidget(b_add2)
        erow.addStretch()
        el.addLayout(erow)
        root.addWidget(self._empty, 1)
        self._empty.hide()

    def _set_category(self, key: str) -> None:
        self._category = key
        self._render()

    def set_launchers(self, launchers: list[GameLauncherApp]) -> None:
        self._launchers = launchers
        self._render()

    def refresh_theme(self) -> None:
        self._render()

    def _render(self) -> None:
        self._flow.clear_widgets()
        items = (
            self._launchers
            if self._category == "all"
            else [l for l in self._launchers if l.category == self._category]
        )
        if not items:
            self._scroll.hide()
            self._empty.show()
            return
        self._empty.hide()
        self._scroll.show()
        for app in items:
            card = LauncherCard(app)
            card.launch_requested.connect(self.launch_requested.emit)
            card.pin_toggled.connect(self.pin_toggled.emit)
            card.edit_requested.connect(self.edit_requested.emit)
            card.open_folder_requested.connect(self.open_folder_requested.emit)
            card.delete_requested.connect(self.delete_requested.emit)
            self._flow.addWidget(card)
        self._host.updateGeometry()
