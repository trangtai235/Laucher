from typing import Optional

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QAction, QMenu, QSystemTrayIcon

from ..models import Game, GameLauncherApp


class TrayController(QObject):
    show_requested = pyqtSignal()
    palette_requested = pyqtSignal()
    scan_requested = pyqtSignal()
    friends_requested = pyqtSignal()
    console_requested = pyqtSignal()
    screenshot_requested = pyqtSignal()
    update_requested = pyqtSignal()
    launch_game_requested = pyqtSignal(int)
    launch_launcher_requested = pyqtSignal(int)
    quit_requested = pyqtSignal()

    def __init__(self, icon: QIcon, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._tray = QSystemTrayIcon(icon, parent)
        self._tray.setToolTip("Nexus Game Launcher")

        self._menu = QMenu()
        act_open = QAction("Mở Nexus Launcher", self._menu)
        act_open.triggered.connect(self.show_requested.emit)
        self._menu.addAction(act_open)

        act_pal = QAction("Tìm nhanh (Alt+Space)", self._menu)
        act_pal.triggered.connect(self.palette_requested.emit)
        self._menu.addAction(act_pal)

        self._recent_menu = QMenu("Chơi gần đây", self._menu)
        self._menu.addMenu(self._recent_menu)

        self._launchers_menu = QMenu("Trình khởi chạy", self._menu)
        self._menu.addMenu(self._launchers_menu)

        act_scan = QAction("Quét game mới", self._menu)
        act_scan.triggered.connect(self.scan_requested.emit)
        self._menu.addAction(act_scan)

        act_friends = QAction("Bạn bè && Chat", self._menu)
        act_friends.triggered.connect(self.friends_requested.emit)
        self._menu.addAction(act_friends)

        act_console = QAction("Chế độ Console (F10)", self._menu)
        act_console.triggered.connect(self.console_requested.emit)
        self._menu.addAction(act_console)

        act_ss = QAction("Chụp ảnh màn hình nhanh", self._menu)
        act_ss.triggered.connect(self.screenshot_requested.emit)
        self._menu.addAction(act_ss)

        act_upd = QAction("Kiểm tra cập nhật", self._menu)
        act_upd.triggered.connect(self.update_requested.emit)
        self._menu.addAction(act_upd)

        self._menu.addSeparator()
        act_quit = QAction("Thoát hẳn", self._menu)
        act_quit.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(act_quit)

        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

    def show(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def notify(self, title: str, message: str) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable() and self._tray.isVisible():
            self._tray.showMessage(title, message, QSystemTrayIcon.Information, 2600)

    def update_recent_games(self, games: list[Game]) -> None:
        self._recent_menu.clear()
        recent = [g for g in games if not g.is_hidden]
        recent.sort(key=lambda g: g.last_played_at or "", reverse=True)
        top = recent[:5]
        if not top:
            empty = QAction("(Chưa có game)", self._recent_menu)
            empty.setEnabled(False)
            self._recent_menu.addAction(empty)
            return
        for g in top:
            act = QAction(f"▶  {g.title}", self._recent_menu)
            act.triggered.connect(lambda checked=False, gid=g.id: gid is not None and self.launch_game_requested.emit(gid))
            self._recent_menu.addAction(act)

    def update_launchers(self, launchers: list[GameLauncherApp]) -> None:
        self._launchers_menu.clear()
        pinned = [l for l in launchers if l.is_pinned][:8]
        if not pinned:
            empty = QAction("(Chưa ghim launcher)", self._launchers_menu)
            empty.setEnabled(False)
            self._launchers_menu.addAction(empty)
            return
        for app in pinned:
            act = QAction(f"▶  {app.name}", self._launchers_menu)
            act.triggered.connect(
                lambda checked=False, lid=app.id: lid is not None and self.launch_launcher_requested.emit(lid)
            )
            self._launchers_menu.addAction(act)

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self.show_requested.emit()
