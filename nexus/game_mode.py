import ctypes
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


def trim_process_memory() -> bool:
    """Release unused working-set memory pages back to Windows safely."""
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
        kernel32.SetProcessWorkingSetSize.restype = ctypes.c_int
        handle = kernel32.GetCurrentProcess()
        return bool(kernel32.SetProcessWorkingSetSize(handle, ctypes.c_size_t(-1), ctypes.c_size_t(-1)))
    except Exception:
        return False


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


class GameModeController:
    def __init__(self):
        self._saved_power_guid: Optional[str] = None

    def on_game_started(
        self,
        enable_power_boost: bool = False,
        allow_on_battery: bool = False,
        enable_ram_trim: bool = True,
    ) -> list[str]:
        actions: list[str] = []

        if enable_ram_trim:
            get_pixmap_cache().trim_to(0.25)
            trim_process_memory()
            actions.append("Đã giải phóng RAM nền")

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
        if not self._saved_power_guid:
            return False
        prev = self._saved_power_guid
        self._saved_power_guid = None
        ok, _ = _run_powercfg(["/setactive", prev])
        return ok
