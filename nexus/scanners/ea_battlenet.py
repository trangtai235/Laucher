import winreg
from pathlib import Path

from ..models import DiscoveredGame
from .custom_folder import pick_best_executable

_SKIP_EA = ("ea app", "origin", "ea anticheat", "ea background", "installer", "redistributable")
_SKIP_BNET = ("battle.net", "blizzard update agent", "agent")


def _scan_uninstall_by_publisher(
    platform: str, publisher_keywords: tuple[str, ...], skip_keywords: tuple[str, ...]
) -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    seen_dirs: set[str] = set()
    for hive, subkey in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ):
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as root:
                idx = 0
                while True:
                    try:
                        child = winreg.EnumKey(root, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(root, child, 0, winreg.KEY_READ) as ckey:
                            def _val(name: str) -> str:
                                try:
                                    v, _ = winreg.QueryValueEx(ckey, name)
                                    return str(v).strip()
                                except OSError:
                                    return ""

                            title = _val("DisplayName")
                            publisher = _val("Publisher").lower()
                            inst_loc = _val("InstallLocation").strip('"')
                            if not title or not inst_loc:
                                continue
                            if not any(pk in publisher for pk in publisher_keywords):
                                continue
                            t_low = title.lower()
                            if any(sk in t_low for sk in skip_keywords):
                                continue
                            p = Path(inst_loc)
                            if not p.is_dir():
                                continue
                            norm = str(p).lower().rstrip("\\/")
                            if norm in seen_dirs:
                                continue
                            exe = pick_best_executable(p)
                            if not exe:
                                continue
                            seen_dirs.add(norm)
                            discovered.append(
                                DiscoveredGame(
                                    title=title,
                                    platform=platform,
                                    external_id=child,
                                    launch_type="exe",
                                    executable_path=str(exe),
                                    working_dir=str(exe.parent),
                                    install_dir=str(p),
                                )
                            )
                    except OSError:
                        continue
        except OSError:
            continue
    return discovered


def scan_ea() -> list[DiscoveredGame]:
    try:
        return _scan_uninstall_by_publisher("ea", ("electronic arts",), _SKIP_EA)
    except Exception:
        return []


def scan_battlenet() -> list[DiscoveredGame]:
    try:
        return _scan_uninstall_by_publisher("battlenet", ("blizzard",), _SKIP_BNET)
    except Exception:
        return []
