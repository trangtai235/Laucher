import json
import os
from pathlib import Path
from typing import Optional

import yaml

from ..models import DiscoveredGame

RIOT_NAMES = {
    "league_of_legends": "Liên Minh Huyền Thoại",
    "valorant": "VALORANT",
    "bacon": "Legends of Runeterra",
    "lion": "2XKO",
    "teamfight_tactics": "Đấu Trường Chân Lý",
    "teamfighttactics": "Đấu Trường Chân Lý",
}


def find_riot_game_icon_exe(prod_low: str, install_path: str) -> str:
    """Return the real per-game executable for icon extraction (not RiotClientServices.exe)."""
    if not install_path:
        return ""
    inst = Path(install_path)
    candidates: list[Path] = []
    if prod_low in ("league_of_legends", "teamfighttactics", "teamfight_tactics"):
        candidates.extend(
            [
                inst / "LeagueClient.exe",
                inst / "Game" / "League of Legends.exe",
                inst.parent / "League of Legends" / "LeagueClient.exe",
                inst.parent.parent / "League of Legends" / "LeagueClient.exe",
            ]
        )
    elif prod_low == "valorant":
        candidates.extend(
            [
                inst / "ShooterGame" / "Binaries" / "Win64" / "VALORANT-Win64-Shipping.exe",
                inst / "VALORANT.exe",
            ]
        )
    elif prod_low == "bacon":
        candidates.extend([inst / "Game" / "LoR.exe", inst / "LoR.exe"])
    else:
        candidates.extend([inst / f"{prod_low}.exe"])

    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return ""


def _find_riot_client(riot_root: Path) -> Optional[Path]:
    installs_json = riot_root / "RiotClientInstalls.json"
    if installs_json.is_file():
        try:
            data = json.loads(installs_json.read_text(encoding="utf-8", errors="replace"))
            for key in ("rc_live", "rc_default", "rc_esports", "rc_beta"):
                val = data.get(key)
                if val and Path(val).is_file():
                    return Path(val)
        except Exception:
            pass
    for fallback in (
        Path(r"C:\Riot Games\Riot Client\RiotClientServices.exe"),
        Path(r"D:\Riot Games\Riot Client\RiotClientServices.exe"),
        Path(r"E:\Riot Games\Riot Client\RiotClientServices.exe"),
    ):
        if fallback.is_file():
            return fallback
    return None


def scan_riot_from_dir(riot_root: Path) -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    metadata_dir = riot_root / "Metadata"
    if not metadata_dir.is_dir():
        return discovered

    riot_client = _find_riot_client(riot_root)
    seen: set[str] = set()

    for yaml_path in metadata_dir.rglob("*.product_settings.yaml"):
        try:
            data = yaml.safe_load(yaml_path.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(data, dict):
                continue
            install_path = str(data.get("product_install_full_path", "")).strip()
            if not install_path:
                continue
            stem = yaml_path.name.replace(".product_settings.yaml", "")
            if "." in stem:
                prod_id, patchline = stem.split(".", 1)
            else:
                prod_id, patchline = stem, "live"
            prod_low = prod_id.lower()
            if prod_low in ("riot_client", "riotclient"):
                continue
            ext_id = f"{prod_low}.{patchline}"
            if ext_id in seen:
                continue
            if not Path(install_path).is_dir():
                continue
            seen.add(ext_id)
            title = RIOT_NAMES.get(prod_low, prod_id.replace("_", " ").title())
            if patchline.lower() == "pbe":
                title += " (PBE)"

            if riot_client:
                exe_path = str(riot_client)
                args = f"--launch-product={prod_id} --launch-patchline={patchline}"
                working_dir = str(riot_client.parent)
            else:
                exe_path = install_path
                args = ""
                working_dir = install_path

            game_icon_exe = find_riot_game_icon_exe(prod_low, install_path)

            discovered.append(
                DiscoveredGame(
                    title=title,
                    platform="riot",
                    external_id=ext_id,
                    launch_type="exe",
                    executable_path=exe_path,
                    launch_args=args,
                    working_dir=working_dir,
                    install_dir=install_path,
                    icon_path=game_icon_exe,
                )
            )
        except Exception:
            continue
    return discovered


def scan_riot() -> list[DiscoveredGame]:
    try:
        program_data = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
        return scan_riot_from_dir(Path(program_data) / "Riot Games")
    except Exception:
        return []
