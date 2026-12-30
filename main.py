import ctypes
import sys
import time
from typing import Optional

import psutil
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import QApplication

from nexus import APP_NAME, APP_USER_MODEL_ID
from nexus.config import ASSETS_DIR, DB_PATH, ensure_directories
from nexus.database import GameDatabase
from nexus.ui.main_window import MainWindow
from nexus.ui.theme import get_stylesheet, set_custom_theme_colors
from nexus.utils import ensure_app_icons

SINGLE_INSTANCE_KEY = "NexusGameLauncher_LocalIPC"


def _parse_wait_pid(argv: list[str]) -> Optional[int]:
    for idx, arg in enumerate(argv):
        if arg == "--wait-pid" and idx + 1 < len(argv):
            try:
                pid = int(argv[idx + 1])
                return pid if pid > 0 else None
            except ValueError:
                return None
        if arg.startswith("--wait-pid="):
            try:
                pid = int(arg.split("=", 1)[1])
                return pid if pid > 0 else None
            except ValueError:
                return None
    return None


def _wait_for_pid_exit(pid: int, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    exited = False
    while time.monotonic() < deadline:
        try:
            if not psutil.pid_exists(pid):
                exited = True
                break
        except Exception:
            break
        time.sleep(0.1)
    if exited:
        time.sleep(0.15)


def main() -> int:
    wait_pid = _parse_wait_pid(sys.argv)
    if wait_pid is not None:
        _wait_for_pid_exit(wait_pid)

    # Proper Windows taskbar icon grouping
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(get_stylesheet())

    ensure_directories()
    _, ico_path = ensure_app_icons(ASSETS_DIR)
    app_icon = QIcon(str(ico_path))
    app.setWindowIcon(app_icon)

    no_single = "--no-single-instance" in sys.argv
    minimized = "--minimized" in sys.argv

    local_server = None
    if not no_single:
        probe = QLocalSocket()
        probe.connectToServer(SINGLE_INSTANCE_KEY)
        if probe.waitForConnected(250):
            probe.write(b"SHOW")
            probe.flush()
            probe.waitForBytesWritten(250)
            probe.disconnectFromServer()
            return 0
        QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        local_server = QLocalServer()
        local_server.listen(SINGLE_INSTANCE_KEY)

    db = GameDatabase(DB_PATH)
    set_custom_theme_colors(db.get_setting("custom_theme_colors", {}))
    saved_theme = str(db.get_setting("theme_name", "cyber_nebula"))
    app.setStyleSheet(get_stylesheet(saved_theme))
    window = MainWindow(db, app_icon=app_icon)

    if local_server is not None:
        def _on_new_conn():
            sock = local_server.nextPendingConnection()
            if sock:
                sock.waitForReadyRead(200)
                sock.disconnectFromServer()
            window.show_and_raise()

        local_server.newConnection.connect(_on_new_conn)

    if not minimized:
        window.show()

    exit_code = app.exec_()
    if local_server is not None:
        local_server.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
