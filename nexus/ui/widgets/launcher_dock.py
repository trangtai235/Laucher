from typing import Optional

from PyQt5.QtCore import QEvent, QPoint, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import (
    QAction,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QWidget,
)

from ...models import GameLauncherApp
from ...pixmap_cache import get_pixmap_cache
from ..theme import get_current_theme


def _make_badge_icon(app: GameLauncherApp, size: int = 22) -> QPixmap:
    pm = get_pixmap_cache().get_sync(app.icon_path, 24, 24) if app.icon_path else None
    if pm is not None:
        return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, 6, 6)
    painter.fillPath(path, QColor(app.accent_color or "#38BDF8"))
    painter.setPen(QColor("#090B14"))
    painter.setFont(QFont("Segoe UI", max(8, int(size * 0.45)), QFont.Bold))
    initial = (app.name or "L")[:1].upper()
    painter.drawText(out.rect(), Qt.AlignCenter, initial)
    painter.end()
    return out


class _LauncherPill(QPushButton):
    edit_requested = pyqtSignal(int)
    unpin_requested = pyqtSignal(int)
    open_folder_requested = pyqtSignal(int)
    delete_requested = pyqtSignal(int)

    def __init__(self, app: GameLauncherApp, parent=None):
        super().__init__(parent)
        self.app = app
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setFixedHeight(34)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_ctx)
        self.setToolTip(f"Mở {app.name}\nNhấp phải để sửa / bỏ ghim")

        row = QHBoxLayout(self)
        row.setContentsMargins(7, 0, 11, 0)
        row.setSpacing(7)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(20, 20)
        icon_lbl.setPixmap(_make_badge_icon(app, 20))
        icon_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        icon_lbl.setStyleSheet("background: transparent;")
        row.addWidget(icon_lbl)

        self._lbl = QLabel(app.name)
        self._lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._lbl.setStyleSheet("background: transparent; color: #F1F5F9; font-size: 12px; font-weight: 600;")
        row.addWidget(self._lbl)

        # Ensure button width accommodates child layout with generous padding (prevents right-edge clipping)
        fm = self.fontMetrics()
        self.setMinimumWidth(fm.horizontalAdvance(app.name) + 58)
        self.refresh_style()

    def refresh_style(self) -> None:
        theme = get_current_theme()
        ac = self.app.accent_color or theme["accent"]
        self.setStyleSheet(
            f"QPushButton {{ background-color: {theme['surface']}; border: 1px solid {theme['border']}; "
            f"border-radius: 17px; padding: 0px; }}"
            f"QPushButton:hover {{ background-color: {theme['card_hover']}; border: 1.5px solid {ac}; }}"
        )
        self._lbl.setStyleSheet(
            f"background: transparent; color: {theme['text_primary']}; font-size: 12px; font-weight: 600;"
        )

    def _on_ctx(self, pos: QPoint) -> None:
        if self.app.id is None:
            return
        lid = self.app.id
        menu = QMenu(self)
        a_open = QAction(f"▶  Mở {self.app.name}", menu)
        a_open.triggered.connect(self.click)
        menu.addAction(a_open)
        a_folder = QAction("Mở thư mục cài đặt", menu)
        a_folder.triggered.connect(lambda: self.open_folder_requested.emit(lid))
        menu.addAction(a_folder)
        menu.addSeparator()
        a_edit = QAction("Chỉnh sửa launcher", menu)
        a_edit.triggered.connect(lambda: self.edit_requested.emit(lid))
        menu.addAction(a_edit)
        a_unpin = QAction("Bỏ ghim khỏi thanh này", menu)
        a_unpin.triggered.connect(lambda: self.unpin_requested.emit(lid))
        menu.addAction(a_unpin)
        menu.addSeparator()
        a_del = QAction("Xóa launcher", menu)
        a_del.triggered.connect(lambda: self.delete_requested.emit(lid))
        menu.addAction(a_del)
        menu.exec_(self.mapToGlobal(pos))


class LauncherDock(QWidget):
    launch_requested = pyqtSignal(int)
    add_clicked = pyqtSignal()
    manage_clicked = pyqtSignal()
    scan_clicked = pyqtSignal()
    edit_requested = pyqtSignal(int)
    unpin_requested = pyqtSignal(int)
    open_folder_requested = pyqtSignal(int)
    delete_requested = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("LauncherDock")
        self.setFixedHeight(52)
        self._pills: list[_LauncherPill] = []

        outer = QHBoxLayout(self)
        outer.setContentsMargins(18, 0, 18, 0)
        outer.setSpacing(10)

        self._title = QLabel("TRÌNH KHỞI CHẠY")
        self._title.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.7px;")
        outer.addWidget(self._title)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setFixedHeight(42)
        self._scroll.viewport().installEventFilter(self)

        self._host = QWidget()
        self._pills_layout = QHBoxLayout(self._host)
        self._pills_layout.setContentsMargins(0, 4, 14, 4)
        self._pills_layout.setSpacing(8)
        self._scroll.setWidget(self._host)
        outer.addWidget(self._scroll, 1)

        self._btn_scan = QPushButton("Quét nhanh")
        self._btn_scan.setObjectName("GhostButton")
        self._btn_scan.setFixedHeight(30)
        self._btn_scan.setCursor(Qt.PointingHandCursor)
        self._btn_scan.clicked.connect(self.scan_clicked.emit)
        self._btn_scan.hide()
        outer.addWidget(self._btn_scan)

        self._btn_add = QPushButton("+ Launcher")
        self._btn_add.setObjectName("SecondaryButton")
        self._btn_add.setFixedHeight(30)
        self._btn_add.setStyleSheet("padding: 3px 10px; font-size: 12px;")
        self._btn_add.setCursor(Qt.PointingHandCursor)
        self._btn_add.clicked.connect(self.add_clicked.emit)
        outer.addWidget(self._btn_add)

        self._btn_manage = QPushButton("Quản lý")
        self._btn_manage.setObjectName("GhostButton")
        self._btn_manage.setFixedHeight(30)
        self._btn_manage.setStyleSheet("padding: 3px 8px; font-size: 12px;")
        self._btn_manage.setCursor(Qt.PointingHandCursor)
        self._btn_manage.clicked.connect(self.manage_clicked.emit)
        outer.addWidget(self._btn_manage)

    def set_launchers(self, launchers: list[GameLauncherApp]) -> None:
        self._pills.clear()
        while self._pills_layout.count():
            item = self._pills_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        pinned = [l for l in launchers if l.is_pinned]
        if not pinned:
            hint = QLabel("Chưa ghim launcher nào (Steam, Epic, Riot, Giả lập...) — bấm Quét nhanh hoặc + Launcher")
            hint.setStyleSheet("font-size: 12px; color: #7A88A8;")
            self._pills_layout.addWidget(hint)
            self._pills_layout.addStretch()
            self._btn_scan.show()
            return

        self._btn_scan.hide()
        for app in pinned:
            pill = _LauncherPill(app)
            lid = app.id
            pill.clicked.connect(lambda checked=False, i=lid: i is not None and self.launch_requested.emit(i))
            pill.edit_requested.connect(self.edit_requested.emit)
            pill.unpin_requested.connect(self.unpin_requested.emit)
            pill.open_folder_requested.connect(self.open_folder_requested.emit)
            pill.delete_requested.connect(self.delete_requested.emit)
            self._pills_layout.addWidget(pill)
            self._pills.append(pill)
        self._pills_layout.addStretch()

    def eventFilter(self, obj, event):
        if obj is self._scroll.viewport() and event.type() == QEvent.Wheel:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta:
                hbar = self._scroll.horizontalScrollBar()
                hbar.setValue(hbar.value() - delta)
                return True
        return super().eventFilter(obj, event)

    def refresh_theme(self) -> None:
        theme = get_current_theme()
        self._title.setStyleSheet(
            f"font-size: 10px; font-weight: 700; color: {theme['text_muted']}; letter-spacing: 0.7px;"
        )
        for p in self._pills:
            p.refresh_style()
