import ctypes
import time
from typing import Optional

from PyQt5.QtCore import QObject, QTimer, pyqtSignal

XINPUT_GAMEPAD_DPAD_UP = 0x0001
XINPUT_GAMEPAD_DPAD_DOWN = 0x0002
XINPUT_GAMEPAD_DPAD_LEFT = 0x0004
XINPUT_GAMEPAD_DPAD_RIGHT = 0x0008
XINPUT_GAMEPAD_LEFT_SHOULDER = 0x0100
XINPUT_GAMEPAD_RIGHT_SHOULDER = 0x0200
XINPUT_GAMEPAD_A = 0x1000
XINPUT_GAMEPAD_B = 0x2000
XINPUT_GAMEPAD_Y = 0x8000


class _XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class _XINPUT_STATE(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", ctypes.c_uint32),
        ("Gamepad", _XINPUT_GAMEPAD),
    ]


def decode_xinput_buttons(
    w_buttons: int,
    thumb_lx: int,
    thumb_ly: int,
    deadzone: int = 11000,
) -> dict:
    dx = 0
    dy = 0
    if (w_buttons & XINPUT_GAMEPAD_DPAD_LEFT) or thumb_lx <= -deadzone:
        dx = -1
    elif (w_buttons & XINPUT_GAMEPAD_DPAD_RIGHT) or thumb_lx >= deadzone:
        dx = 1
    if (w_buttons & XINPUT_GAMEPAD_DPAD_UP) or thumb_ly >= deadzone:
        dy = -1
    elif (w_buttons & XINPUT_GAMEPAD_DPAD_DOWN) or thumb_ly <= -deadzone:
        dy = 1
    return {
        "dx": dx,
        "dy": dy,
        "a": bool(w_buttons & XINPUT_GAMEPAD_A),
        "b": bool(w_buttons & XINPUT_GAMEPAD_B),
        "y": bool(w_buttons & XINPUT_GAMEPAD_Y),
        "lb": bool(w_buttons & XINPUT_GAMEPAD_LEFT_SHOULDER),
        "rb": bool(w_buttons & XINPUT_GAMEPAD_RIGHT_SHOULDER),
    }


def _load_xinput_dll():
    for dll_name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
        try:
            lib = ctypes.windll.LoadLibrary(dll_name)
            if hasattr(lib, "XInputGetState"):
                return lib
        except Exception:
            continue
    return None


class XInputGamepadController(QObject):
    """Lightweight native Windows XInput controller (zero external dependencies)."""

    nav_move = pyqtSignal(int, int)      # dx, dy
    confirm_pressed = pyqtSignal()       # A
    back_pressed = pyqtSignal()          # B
    favorite_pressed = pyqtSignal()      # Y
    section_step = pyqtSignal(int)       # -1 (LB), +1 (RB)
    connection_changed = pyqtSignal(bool)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._lib = _load_xinput_dll()
        self._enabled = True
        self._window_visible = True
        self._low_power = False
        self._connected = False
        self._prev: dict = {"dx": 0, "dy": 0, "a": False, "b": False, "y": False, "lb": False, "rb": False}
        self._last_nav_repeat = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._poll)

    def _idle_interval_ms(self) -> int:
        return 4000 if self._low_power else 2000

    def _sync_timer(self) -> None:
        should_run = bool(self._enabled and self._window_visible and self._lib is not None)
        if should_run:
            self._timer.setInterval(65 if self._connected else self._idle_interval_ms())
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def is_available(self) -> bool:
        return self._lib is not None

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._sync_timer()

    def set_window_visible(self, visible: bool) -> None:
        self._window_visible = bool(visible)
        self._sync_timer()

    def set_low_power(self, low_power: bool) -> None:
        self._low_power = bool(low_power)
        if not self._connected:
            self._timer.setInterval(self._idle_interval_ms())

    def stop(self) -> None:
        self._timer.stop()

    def _poll(self) -> None:
        if not self._enabled or not self._window_visible or self._lib is None:
            return
        state = _XINPUT_STATE()
        res = self._lib.XInputGetState(0, ctypes.byref(state))
        connected = (res == 0)
        if connected != self._connected:
            self._connected = connected
            self._timer.setInterval(65 if connected else self._idle_interval_ms())
            self.connection_changed.emit(connected)
        if not connected:
            return

        gp = state.Gamepad
        cur = decode_xinput_buttons(gp.wButtons, gp.sThumbLX, gp.sThumbLY)
        now = time.monotonic()

        if (cur["dx"], cur["dy"]) != (0, 0):
            if (cur["dx"], cur["dy"]) != (self._prev["dx"], self._prev["dy"]) or (now - self._last_nav_repeat) >= 0.22:
                self._last_nav_repeat = now
                self.nav_move.emit(cur["dx"], cur["dy"])

        if cur["a"] and not self._prev["a"]:
            self.confirm_pressed.emit()
        if cur["b"] and not self._prev["b"]:
            self.back_pressed.emit()
        if cur["y"] and not self._prev["y"]:
            self.favorite_pressed.emit()
        if cur["lb"] and not self._prev["lb"]:
            self.section_step.emit(-1)
        if cur["rb"] and not self._prev["rb"]:
            self.section_step.emit(1)

        self._prev = cur
