import re
import winreg
from pathlib import Path
from typing import Optional

from ..artwork_fetcher import find_local_steam_art
from ..models import DiscoveredGame

SKIP_APPIDS = {
    "480",      # Spacewar (Steamworks SDK sample)
    "228980",   # Steamworks Common Redistributables
    "1070560",  # Steam Linux Runtime
    "1391110",  # Steam Linux Runtime - Soldier
    "1628350",  # Steam Linux Runtime - Sniper
    "250820",   # SteamVR
    "1493710",  # Proton Experimental
}

SKIP_NAME_PATTERNS = (
    "steamworks",
    "proton ",
    "dedicated server",
    "soundtrack",
    "redistributable",
    "steam linux runtime",
    "sdk",
    "mod tools",
    "wallpaper engine",  # skip? Actually leave wallpaper out only if user doesn't want? Keep check light
)
SKIP_NAME_STRICT = (
    "steamworks",
    "proton ",
    "dedicated server",
    "soundtrack",
    "redistributable",
    "steam linux runtime",
    "mod tools",
)

_TOKEN_RE = re.compile(r'"((?:\\.|[^"\\])*)"|(\{)|(\})')


def parse_vdf(text: str) -> dict:
    """Minimal Valve KeyValues (VDF/ACF) parser supporting nested blocks."""
    tokens = []
    for m in _TOKEN_RE.finditer(text):
        if m.group(1) is not None:
            val = m.group(1).replace(r"\\", "\\").replace(r'\"', '"')
            tokens.append(("STR", val))
        elif m.group(2):
            tokens.append(("LBRACE", "{"))
        elif m.group(3):
            tokens.append(("RBRACE", "}"))

    idx = 0
    n = len(tokens)

    def parse_obj() -> dict:
        nonlocal idx
        obj: dict = {}
        while idx < n:
            kind, val = tokens[idx]
            if kind == "RBRACE":
                idx += 1
                break
            if kind == "STR":
                key = val
                idx += 1
                if idx >= n:
                    break
                nkind, nval = tokens[idx]
                if nkind == "LBRACE":
                    idx += 1
                    obj[key] = parse_obj()
                elif nkind == "STR":
                    idx += 1
                    obj[key] = nval
                else:
                    obj[key] = ""
            else:
                idx += 1
        return obj

    return parse_obj()


def _find_steam_root() -> Optional[Path]:
    candidates = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
    ]
    for hive, subkey, value_name in candidates:
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, value_name)
                if val:
                    p = Path(str(val))
                    if p.is_dir():
                        return p
        except OSError:
            continue
    default = Path(r"C:\Program Files (x86)\Steam")
    return default if default.is_dir() else None


def _get_library_folders(steam_root: Path) -> list[Path]:
    libs: list[Path] = [steam_root]
    seen = {str(steam_root).lower().rstrip("\\/")}
    vdf_path = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf_path.is_file():
        try:
            data = parse_vdf(vdf_path.read_text(encoding="utf-8", errors="replace"))
            root_obj = data.get("libraryfolders") or data.get("LibraryFolders") or {}
            if isinstance(root_obj, dict):
                for val in root_obj.values():
                    lib_str = ""
                    if isinstance(val, dict):
                        lib_str = str(val.get("path", "")).strip()
                    elif isinstance(val, str):
                        lib_str = val.strip()
                    if lib_str:
                        p = Path(lib_str)
                        norm = str(p).lower().rstrip("\\/")
                        if norm not in seen and p.is_dir():
                            seen.add(norm)
                            libs.append(p)
        except Exception:
            pass
    return libs


def scan_steam_from_root(steam_root: Path) -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    seen_appids: set[str] = set()
    for lib in _get_library_folders(steam_root):
        steamapps = lib / "steamapps"
        if not steamapps.is_dir():
            continue
        for acf in steamapps.glob("appmanifest_*.acf"):
            try:
                data = parse_vdf(acf.read_text(encoding="utf-8", errors="replace"))
                app_state = data.get("AppState") or data.get("appstate") or {}
                if not isinstance(app_state, dict):
                    continue
                appid = str(app_state.get("appid", "")).strip()
                name = str(app_state.get("name", "")).strip()
                installdir = str(app_state.get("installdir", "")).strip()
                if not appid or not name or appid in seen_appids:
                    continue
                if appid in SKIP_APPIDS:
                    continue
                name_low = name.lower()
                if any(pat in name_low for pat in SKIP_NAME_STRICT):
                    continue
                seen_appids.add(appid)
                full_install = steamapps / "common" / installdir if installdir else steamapps
                cover, hero = find_local_steam_art(steam_root, appid)
                discovered.append(
                    DiscoveredGame(
                        title=name,
                        platform="steam",
                        external_id=appid,
                        launch_type="uri",
                        executable_path=f"steam://rungameid/{appid}",
                        install_dir=str(full_install) if full_install.exists() else "",
                        cover_path=cover or "",
                        hero_path=hero or "",
                    )
                )
            except Exception:
                continue
    return discovered


def scan_steam() -> list[DiscoveredGame]:
    try:
        root = _find_steam_root()
        if not root:
            return []
        return scan_steam_from_root(root)
    except Exception:
        return []
