import winreg
from pathlib import Path

from ..models import DiscoveredGame


def _lookup_uninstall_names(prefix: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for hive, subkey in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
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
                    if child.startswith(prefix):
                        gid = child[len(prefix):].strip()
                        try:
                            with winreg.OpenKey(root, child, 0, winreg.KEY_READ) as ckey:
                                name, _ = winreg.QueryValueEx(ckey, "DisplayName")
                                if gid and name:
                                    mapping[gid] = str(name).strip()
                        except OSError:
                            pass
        except OSError:
            continue
    return mapping


def scan_ubisoft() -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    seen: set[str] = set()
    names = _lookup_uninstall_names("Uplay Install ")
    for hive, subkey in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Ubisoft\Launcher\Installs"),
    ):
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as root:
                idx = 0
                while True:
                    try:
                        gid = winreg.EnumKey(root, idx)
                        idx += 1
                    except OSError:
                        break
                    if gid in seen:
                        continue
                    try:
                        with winreg.OpenKey(root, gid, 0, winreg.KEY_READ) as gkey:
                            inst_dir, _ = winreg.QueryValueEx(gkey, "InstallDir")
                            inst_path = Path(str(inst_dir).strip().rstrip("\\/"))
                            if not inst_path.is_dir():
                                continue
                            seen.add(gid)
                            title = names.get(gid) or inst_path.name
                            discovered.append(
                                DiscoveredGame(
                                    title=title,
                                    platform="ubisoft",
                                    external_id=gid,
                                    launch_type="uri",
                                    executable_path=f"uplay://launch/{gid}/0",
                                    install_dir=str(inst_path),
                                )
                            )
                    except OSError:
                        continue
        except OSError:
            continue
    return discovered
