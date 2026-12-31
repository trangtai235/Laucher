import ctypes
from ctypes import wintypes
from typing import Optional

from PyQt5.QtCore import QAbstractNativeEventFilter, QObject, pyqtSignal
from PyQt5.QtWidgets import QApplication

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
_HOTKEY_ID = 0x4E47  # "NG"
_SCREENSHOT_HOTKEY_ID = 0x4E53  # "NS"

HOTKEY_PRESETS = {
    "alt+space": ("Alt + Space", MOD_ALT | MOD_NOREPEAT, 0x20),
    "ctrl+shift+g": ("Ctrl + Shift + G", MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("G")),
    "alt+g": ("Alt + G", MOD_ALT | MOD_NOREPEAT, ord("G")),
    "none": ("Tắt phím tắt toàn cục", 0, 0),
}

SCREENSHOT_HOTKEY_PRESETS = {
    "alt+shift+s": ("Alt + Shift + S", MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, ord("S")),
    "ctrl+shift+s": ("Ctrl + Shift + S", MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("S")),
    "alt+f12": ("Alt + F12", MOD_ALT | MOD_NOREPEAT, 0x7B),
    "none": ("Tắt phím chụp nhanh", 0, 0),
}


def parse_hotkey_preset(preset_key: str) -> tuple[int, int]:
    key = (preset_key or "none").strip().lower()
    if key in HOTKEY_PRESETS:
        _, mods, vk = HOTKEY_PRESETS[key]
        return mods, vk
    return 0, 0


class _WinHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, handlers: dict[int, object]):
        super().__init__()
        self._handlers = handlers

    def nativeEventFilter(self, eventType, message):
        try:
            if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam in self._handlers:
                    self._handlers[msg.wParam]()
                    return True, 0
        except Exception:
            pass
        return False, 0


class GlobalHotkeyManager(QObject):
    triggered = pyqtSignal()
    screenshot_triggered = pyqtSignal()

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._registered = False
        self._ss_registered = False
        self._current_preset = "none"
        self._filter = _WinHotkeyFilter(
            {
                _HOTKEY_ID: self.triggered.emit,
                _SCREENSHOT_HOTKEY_ID: self.screenshot_triggered.emit,
            }
        )
        self._filter_installed = False

    def register(self, preset_key: str) -> tuple[bool, str]:
        self.unregister()
        key = (preset_key or "none").strip().lower()
        if key not in HOTKEY_PRESETS:
            key = "none"
        label, mods, vk = HOTKEY_PRESETS[key]
        if key == "none" or vk == 0:
            self._current_preset = "none"
            return True, "Đã tắt phím tắt toàn cục."

        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installNativeEventFilter(self._filter)
            self._filter_installed = True

        try:
            user32 = ctypes.windll.user32
            user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            user32.RegisterHotKey.restype = wintypes.BOOL
            ok = bool(user32.RegisterHotKey(None, _HOTKEY_ID, mods, vk))
            if ok:
                self._registered = True
                self._current_preset = key
                return True, f"Đã bật phím tắt mở nhanh: {label}"
            return False, f"Phím tắt {label} đang được ứng dụng khác sử dụng. Hãy chọn tổ hợp khác trong Cài đặt."
        except Exception as exc:
            return False, f"Không thể đăng ký phím tắt: {exc}"

    def unregister(self) -> None:
        if self._registered:
            try:
                user32 = ctypes.windll.user32
                user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
                user32.UnregisterHotKey.restype = wintypes.BOOL
                user32.UnregisterHotKey(None, _HOTKEY_ID)
            except Exception:
                pass
            self._registered = False

    def register_screenshot(self, preset_key: str) -> tuple[bool, str]:
        self.unregister_screenshot()
        key = (preset_key or "none").strip().lower()
        if key not in SCREENSHOT_HOTKEY_PRESETS:
            key = "none"
        label, mods, vk = SCREENSHOT_HOTKEY_PRESETS[key]
        if key == "none" or vk == 0:
            return True, "Đã tắt phím chụp màn hình nhanh."
        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installNativeEventFilter(self._filter)
            self._filter_installed = True
        try:
            user32 = ctypes.windll.user32
            user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            user32.RegisterHotKey.restype = wintypes.BOOL
            if bool(user32.RegisterHotKey(None, _SCREENSHOT_HOTKEY_ID, mods, vk)):
                self._ss_registered = True
                return True, f"Đã bật phím chụp nhanh: {label}"
            return False, f"Phím tắt chụp {label} đang bị chiếm."
        except Exception as exc:
            return False, f"Lỗi đăng ký phím chụp: {exc}"

    def unregister_screenshot(self) -> None:
        if self._ss_registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, _SCREENSHOT_HOTKEY_ID)
            except Exception:
                pass
            self._ss_registered = False

    def cleanup(self) -> None:
        self.unregister()
        self.unregister_screenshot()
        app = QApplication.instance()
        if app is not None and self._filter_installed:
            try:
                app.removeNativeEventFilter(self._filter)
            except Exception:
                pass
            self._filter_installed = False

    @property
    def current_label(self) -> str:
        return HOTKEY_PRESETS.get(self._current_preset, HOTKEY_PRESETS["none"])[0]
