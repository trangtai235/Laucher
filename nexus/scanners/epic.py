import json
import os
from pathlib import Path

from ..models import DiscoveredGame


def scan_epic_from_dir(manifest_dir: Path) -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    if not manifest_dir.is_dir():
        return discovered

    seen_ids: set[str] = set()
    for item_file in manifest_dir.glob("*.item"):
        try:
            data = json.loads(item_file.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(data, dict):
                continue
            if data.get("bIsIncompleteInstall"):
                continue
            app_name = str(data.get("AppName", "")).strip()
            main_app = str(data.get("MainGameAppName", "")).strip()
            if main_app and app_name and main_app != app_name:
                continue
            display_name = str(data.get("DisplayName", "")).strip()
            install_loc = str(data.get("InstallLocation", "")).strip()
            launch_exe = str(data.get("LaunchExecutable", "")).strip()
            if not app_name or not display_name or app_name in seen_ids:
                continue
            if install_loc and not Path(install_loc).is_dir():
                continue
            seen_ids.add(app_name)

            # Save icon source hint in icon_path if exe exists (resolved on import)
            exe_candidate = ""
            if install_loc and launch_exe:
                p = Path(install_loc) / launch_exe
                if p.is_file():
                    exe_candidate = str(p)

            discovered.append(
                DiscoveredGame(
                    title=display_name,
                    platform="epic",
                    external_id=app_name,
                    launch_type="uri",
                    executable_path=f"com.epicgames.launcher://apps/{app_name}?action=launch&silent=true",
                    working_dir=install_loc,
                    install_dir=install_loc,
                    icon_path=exe_candidate,
                )
            )
        except Exception:
            continue
    return discovered


def scan_epic() -> list[DiscoveredGame]:
    try:
        program_data = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
        manifest_dir = Path(program_data) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
        return scan_epic_from_dir(manifest_dir)
    except Exception:
        return []
