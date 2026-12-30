import winreg
from pathlib import Path

from ..models import DiscoveredGame


def scan_gog() -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    seen: set[str] = set()
    reg_locations = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\Games"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\GOG.com\Games"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\GOG.com\Games"),
    ]
    for hive, subkey in reg_locations:
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as root:
                idx = 0
                while True:
                    try:
                        game_id = winreg.EnumKey(root, idx)
                        idx += 1
                    except OSError:
                        break
                    if game_id in seen:
                        continue
                    try:
                        with winreg.OpenKey(root, game_id, 0, winreg.KEY_READ) as gkey:
                            def _val(name: str) -> str:
                                try:
                                    v, _ = winreg.QueryValueEx(gkey, name)
                                    return str(v).strip()
                                except OSError:
                                    return ""

                            title = _val("gameName") or _val("GAMENAME")
                            exe = _val("exe") or _val("EXE")
                            inst_dir = _val("path") or _val("PATH")
                            working_dir = _val("workingDir") or inst_dir
                            args = _val("launchParam")
                            if not title or not exe:
                                continue
                            if not Path(exe).is_file():
                                continue
                            seen.add(game_id)
                            discovered.append(
                                DiscoveredGame(
                                    title=title,
                                    platform="gog",
                                    external_id=game_id,
                                    launch_type="exe",
                                    executable_path=exe,
                                    launch_args=args,
                                    working_dir=working_dir if Path(working_dir).is_dir() else str(Path(exe).parent),
                                    install_dir=inst_dir if Path(inst_dir).is_dir() else str(Path(exe).parent),
                                )
                            )
                    except OSError:
                        continue
        except OSError:
            continue
    return discovered
