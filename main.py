import ctypes
import sys
import time
from typing import Optional

import psutil
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication

from nexus import APP_NAME, APP_USER_MODEL_ID
from nexus.config import ASSETS_DIR, DB_PATH, ensure_directories
from nexus.database import GameDatabase
from nexus.ui.main_window import MainWindow
from nexus.ui.theme import get_stylesheet, set_custom_theme_colors
from nexus.utils import ensure_app_icons

SINGLE_INSTANCE_KEY = "Local\\NexusGameLauncher_SingleInstance"
_ERROR_ALREADY_EXISTS = 183


def _acquire_single_instance_mutex(name: str):
    """Acquire a Win32 Named Mutex without loading PyQt5.QtNetwork (~2 MB saved)."""
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, name)
        already = kernel32.GetLastError() == _ERROR_ALREADY_EXISTS
        return handle, already
    except Exception:
        return None, False


def _focus_existing_window(title: str) -> None:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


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

    ensure_directories()
    _, ico_path = ensure_app_icons(ASSETS_DIR)
    app_icon = QIcon(str(ico_path))
    app.setWindowIcon(app_icon)

    no_single = "--no-single-instance" in sys.argv
    minimized = "--minimized" in sys.argv

    mutex_handle = None
    if not no_single:
        mutex_handle, already_running = _acquire_single_instance_mutex(SINGLE_INSTANCE_KEY)
        if already_running:
            _focus_existing_window(APP_NAME)
            if mutex_handle:
                try:
                    ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex_handle))
                except Exception:
                    pass
            return 0

    db = GameDatabase(DB_PATH)
    set_custom_theme_colors(db.get_setting("custom_theme_colors", {}))
    saved_theme = str(db.get_setting("theme_name", "cyber_nebula"))
    app.setStyleSheet(get_stylesheet(saved_theme))
    window = MainWindow(db, app_icon=app_icon)

    if not minimized:
        window.show()

    exit_code = app.exec_()
    if mutex_handle:
        try:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex_handle))
        except Exception:
            pass
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
