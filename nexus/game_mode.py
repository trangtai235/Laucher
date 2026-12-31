import ctypes
import gc
import os
import re
import subprocess
from typing import Optional

import psutil

from .pixmap_cache import get_pixmap_cache

HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
ULTIMATE_PERF_GUID = "e9a42b02-d5df-448d-aa00-03f14749eb61"

_SCHEME_RE = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\s+\(([^)]+)\)\s*(\*?)"
)


def parse_power_schemes(output: str) -> tuple[Optional[str], dict[str, str]]:
    """Parse `powercfg /list` output into (active_guid, {guid_lower: name})."""
    active: Optional[str] = None
    schemes: dict[str, str] = {}
    for line in (output or "").splitlines():
        m = _SCHEME_RE.search(line)
        if not m:
            continue
        guid = m.group(1).lower()
        name = m.group(2).strip()
        is_active = bool(m.group(3))
        schemes[guid] = name
        if is_active:
            active = guid
    return active, schemes


def should_apply_power_boost(
    enable_power_boost: bool,
    allow_on_battery: bool,
    battery_plugged: Optional[bool],
) -> bool:
    if not enable_power_boost:
        return False
    if battery_plugged is False and not allow_on_battery:
        return False
    return True


def get_process_memory_mb() -> float:
    try:
        return round(psutil.Process().memory_info().rss / (1024 * 1024), 1)
    except Exception:
        return 0.0


def trim_process_memory() -> bool:
    """Compact C-heap and release unused working-set memory pages back to Windows safely."""
    try:
        from PyQt5.QtGui import QPixmapCache
        from PyQt5.QtWidgets import QApplication

        if QApplication.instance() is not None:
            QPixmapCache.clear()
    except Exception:
        pass
    try:
        gc.collect()
    except Exception:
        pass
    ok_ws = False
    ok_empty = False
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetProcessHeap.restype = ctypes.c_void_p
        kernel32.HeapCompact.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.HeapCompact.restype = ctypes.c_size_t
        heap = kernel32.GetProcessHeap()
        if heap:
            kernel32.HeapCompact(heap, 0)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
        kernel32.SetProcessWorkingSetSize.restype = ctypes.c_int
        handle = kernel32.GetCurrentProcess()
        ok_ws = bool(kernel32.SetProcessWorkingSetSize(handle, ctypes.c_size_t(-1), ctypes.c_size_t(-1)))
        try:
            psapi = ctypes.windll.psapi
            psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
            psapi.EmptyWorkingSet.restype = ctypes.c_int
            ok_empty = bool(psapi.EmptyWorkingSet(handle))
        except Exception:
            pass
    except Exception:
        return False
    return ok_ws or ok_empty


def set_display_refresh_rate(hz: int) -> tuple[bool, str]:
    """Safely switch primary display refresh rate via Win32 ChangeDisplaySettingsW."""
    target_hz = int(hz or 0)
    if target_hz < 30 or target_hz > 500:
        return False, "Tần số quét không hợp lệ."
    if os.name != "nt":
        return False, "Chỉ hỗ trợ trên Windows."
    try:
        class _DEVMODEW(ctypes.Structure):
            _fields_ = [
                ("dmDeviceName", ctypes.c_wchar * 32),
                ("dmSpecVersion", ctypes.c_uint16),
                ("dmDriverVersion", ctypes.c_uint16),
                ("dmSize", ctypes.c_uint16),
                ("dmDriverExtra", ctypes.c_uint16),
                ("dmFields", ctypes.c_uint32),
                ("dmPositionX", ctypes.c_int32),
                ("dmPositionY", ctypes.c_int32),
                ("dmDisplayOrientation", ctypes.c_uint32),
                ("dmDisplayFixedOutput", ctypes.c_uint32),
                ("dmColor", ctypes.c_int16),
                ("dmDuplex", ctypes.c_int16),
                ("dmYResolution", ctypes.c_int16),
                ("dmTTOption", ctypes.c_int16),
                ("dmCollate", ctypes.c_int16),
                ("dmFormName", ctypes.c_wchar * 32),
                ("dmLogPixels", ctypes.c_uint16),
                ("dmBitsPerPel", ctypes.c_uint32),
                ("dmPelsWidth", ctypes.c_uint32),
                ("dmPelsHeight", ctypes.c_uint32),
                ("dmDisplayFlags", ctypes.c_uint32),
                ("dmDisplayFrequency", ctypes.c_uint32),
                ("dmICMMethod", ctypes.c_uint32),
                ("dmICMIntent", ctypes.c_uint32),
                ("dmMediaType", ctypes.c_uint32),
                ("dmDitherType", ctypes.c_uint32),
                ("dmReserved1", ctypes.c_uint32),
                ("dmReserved2", ctypes.c_uint32),
                ("dmPanningWidth", ctypes.c_uint32),
                ("dmPanningHeight", ctypes.c_uint32),
            ]

        ENUM_CURRENT_SETTINGS = -1
        DM_DISPLAYFREQUENCY = 0x00400000
        user32 = ctypes.windll.user32
        dm = _DEVMODEW()
        dm.dmSize = ctypes.sizeof(_DEVMODEW)
        if not user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
            return False, "Không đọc được thông số màn hình."
        if int(dm.dmDisplayFrequency) == target_hz:
            return True, f"Màn hình đang ở {target_hz}Hz."
        dm.dmDisplayFrequency = target_hz
        dm.dmFields = DM_DISPLAYFREQUENCY
        res = user32.ChangeDisplaySettingsW(ctypes.byref(dm), 0)
        if res == 0:
            return True, f"Đã chuyển màn hình sang {target_hz}Hz."
        return False, f"Màn hình không hỗ trợ {target_hz}Hz (mã {res})."
    except Exception as exc:
        return False, f"Không đổi được tần số quét: {exc}"


def _run_powercfg(args: list[str], timeout: float = 5.0) -> tuple[bool, str]:
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powercfg", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
        )
        return proc.returncode == 0, (proc.stdout or "")
    except Exception:
        return False, ""


def parse_exe_name_list(raw: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[,;\n]+", raw or ""):
        name = part.strip().lower()
        if not name:
            continue
        if not name.endswith(".exe"):
            name += ".exe"
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


class GameModeController:
    def __init__(self):
        self._saved_power_guid: Optional[str] = None
        self._throttled_pids: dict[int, int] = {}

    def throttle_background_apps(self, exe_names: list[str]) -> int:
        targets = {n.strip().lower() for n in (exe_names or []) if n.strip()}
        if not targets:
            return 0
        below_cls = getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", None)
        if below_cls is None:
            return 0
        self_pid = os.getpid()
        changed = 0
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pid = int(proc.info["pid"])
                pname = str(proc.info.get("name") or "").lower()
                if pid == self_pid or pid in self._throttled_pids or pname not in targets:
                    continue
                cur_nice = int(proc.nice())
                if cur_nice == below_cls:
                    continue
                self._throttled_pids[pid] = cur_nice
                proc.nice(below_cls)
                changed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, Exception):
                continue
        return changed

    def restore_throttled_apps(self) -> int:
        restored = 0
        for pid, old_nice in list(self._throttled_pids.items()):
            try:
                psutil.Process(pid).nice(old_nice)
                restored += 1
            except Exception:
                pass
        self._throttled_pids.clear()
        return restored

    def on_game_started(
        self,
        enable_power_boost: bool = False,
        allow_on_battery: bool = False,
        enable_ram_trim: bool = True,
        enable_app_throttle: bool = False,
        throttle_exe_names: Optional[list[str]] = None,
    ) -> list[str]:
        actions: list[str] = []

        if enable_ram_trim:
            get_pixmap_cache().trim_to(0.25)
            trim_process_memory()
            actions.append("Đã giải phóng RAM nền")

        if enable_app_throttle and throttle_exe_names:
            n_thr = self.throttle_background_apps(throttle_exe_names)
            if n_thr > 0:
                actions.append(f"Hạ ưu tiên {n_thr} app nền")

        batt_plugged: Optional[bool] = None
        try:
            b = psutil.sensors_battery()
            if b is not None:
                batt_plugged = bool(b.power_plugged)
        except Exception:
            pass

        if should_apply_power_boost(enable_power_boost, allow_on_battery, batt_plugged):
            ok, out = _run_powercfg(["/list"])
            if ok:
                active, schemes = parse_power_schemes(out)
                target = None
                if ULTIMATE_PERF_GUID in schemes:
                    target = ULTIMATE_PERF_GUID
                elif HIGH_PERF_GUID in schemes:
                    target = HIGH_PERF_GUID
                if target and active and active != target:
                    if self._saved_power_guid is None:
                        self._saved_power_guid = active
                    set_ok, _ = _run_powercfg(["/setactive", target])
                    if set_ok:
                        actions.append("Đã bật hiệu năng cao (Power Plan)")

        return actions

    def on_all_games_stopped(self) -> bool:
        self.restore_throttled_apps()
        if not self._saved_power_guid:
            return False
        prev = self._saved_power_guid
        self._saved_power_guid = None
        ok, _ = _run_powercfg(["/setactive", prev])
        return ok
