import os
import re
from pathlib import Path

from ..models import DiscoveredGame
from ..utils import clean_game_title, parse_url_shortcut, resolve_lnk_batch
from .custom_folder import is_junk_exe

_SKIP_SHORTCUT_KEYWORDS = (
    "uninstall",
    "unins",
    "remove",
    "setup",
    "installer",
    "readme",
    "manual",
    "website",
    "help",
    "support",
    "documentation",
    "chrome",
    "firefox",
    "edge",
    "brave",
    "opera",
    "word",
    "excel",
    "powerpoint",
    "outlook",
    "onenote",
    "vscode",
    "visual studio",
    "pycharm",
    "discord",
    "telegram",
    "zalo",
    "slack",
    "teams",
    "zoom",
    "spotify",
    "vlc",
    "obs ",
    "nvidia",
    "amd ",
    "geforce",
    "intel ",
    "nexus game launcher",
    "steam.lnk",
    "epic games launcher",
    "riot client",
    "gog galaxy",
    "ubisoft connect",
    "ea app",
    "battle.net",
    "hoyoplay",
    "7-zip",
    "winrar",
    "notepad",
    "python",
    "git ",
    "docker",
    "postman",
    "powershell",
    "command prompt",
    "terminal",
    "control panel",
    "task manager",
)

_STEAM_URL_RE = re.compile(r"steam://rungameid/(\d+)", re.IGNORECASE)
_EPIC_URL_RE = re.compile(r"com\.epicgames\.launcher://apps/([^?\s]+)", re.IGNORECASE)
_UPLAY_URL_RE = re.compile(r"uplay://launch/(\d+)", re.IGNORECASE)


def _shortcut_roots() -> list[tuple[Path, bool]]:
    """Returns list of (dir_path, only_game_subfolders)."""
    roots: list[tuple[Path, bool]] = []
    home = Path.home()
    user_desktop = home / "Desktop"
    onedrive_desktop = home / "OneDrive" / "Desktop"
    public_desktop = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"
    appdata = os.environ.get("APPDATA", "")
    progdata = os.environ.get("PROGRAMDATA", r"C:\ProgramData")

    for d in (user_desktop, onedrive_desktop, public_desktop):
        if d.is_dir():
            roots.append((d, False))
    if appdata:
        sm_user = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        if sm_user.is_dir():
            roots.append((sm_user, True))
    sm_all = Path(progdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    if sm_all.is_dir():
        roots.append((sm_all, True))
    return roots


def scan_shortcuts() -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    url_files: list[Path] = []
    lnk_files: list[Path] = []

    try:
        for root, only_game_sub in _shortcut_roots():
            if not only_game_sub:
                try:
                    for p in root.iterdir():
                        if p.is_file():
                            if p.suffix.lower() == ".url":
                                url_files.append(p)
                            elif p.suffix.lower() == ".lnk":
                                lnk_files.append(p)
                except (OSError, PermissionError):
                    pass
            else:
                try:
                    for sub in root.iterdir():
                        if sub.is_dir() and sub.name.lower() in ("games", "game", "tro choi"):
                            for p in sub.rglob("*"):
                                if p.is_file() and p.suffix.lower() == ".url":
                                    url_files.append(p)
                                elif p.is_file() and p.suffix.lower() == ".lnk":
                                    lnk_files.append(p)
                except (OSError, PermissionError):
                    pass

        # 1. Parse .url shortcuts for game URIs (Steam/Epic/Ubisoft)
        seen_keys: set[str] = set()
        for url_path in url_files:
            name_low = url_path.stem.lower()
            if any(k in name_low for k in _SKIP_SHORTCUT_KEYWORDS):
                continue
            info = parse_url_shortcut(url_path)
            if not info:
                continue
            url = info["url"]
            platform = ""
            ext_id = ""
            m_steam = _STEAM_URL_RE.match(url)
            m_epic = _EPIC_URL_RE.match(url)
            m_uplay = _UPLAY_URL_RE.match(url)
            if m_steam:
                platform = "steam"
                ext_id = m_steam.group(1)
            elif m_epic:
                platform = "epic"
                ext_id = m_epic.group(1)
            elif m_uplay:
                platform = "ubisoft"
                ext_id = m_uplay.group(1)
            else:
                continue
            key = f"{platform}:{ext_id}".lower()
            if key in seen_keys:
                continue
            seen_keys.add(key)
            discovered.append(
                DiscoveredGame(
                    title=clean_game_title(url_path.stem),
                    platform=platform,
                    external_id=ext_id,
                    launch_type="uri",
                    executable_path=url,
                )
            )

        # 2. Batch resolve .lnk shortcuts ONLY inside Games folders (or Desktop game exes)
        filtered_lnk = [
            p for p in lnk_files
            if not any(k in p.name.lower() for k in _SKIP_SHORTCUT_KEYWORDS)
        ]
        resolved = resolve_lnk_batch(filtered_lnk)
        for lnk_str, info in resolved.items():
            lnk_path = Path(lnk_str)
            target = info.get("target", "")
            args = info.get("arguments", "")
            working_dir = info.get("working_dir", "")
            if not target:
                continue
            target_path = Path(target)
            target_low = target.lower()

            # Check if it's a Riot Client shortcut
            if "riotclientservices.exe" in target_low and "--launch-product=" in args.lower():
                key = f"riot:{args.lower()}"
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                discovered.append(
                    DiscoveredGame(
                        title=clean_game_title(lnk_path.stem),
                        platform="riot",
                        launch_type="exe",
                        executable_path=target,
                        launch_args=args,
                        working_dir=working_dir or str(target_path.parent),
                    )
                )
                continue

            # For Desktop non-Games shortcuts, only pick if inside a Games folder
            in_games_folder = any(part.lower() in ("games", "game", "steamapps", "epic games", "riot games", "hoyoplay", "gog games") for part in target_path.parts)
            lnk_in_games_folder = any(part.lower() in ("games", "game", "tro choi") for part in lnk_path.parts)
            if not (in_games_folder or lnk_in_games_folder):
                continue

            if not target_path.is_file() or target_path.suffix.lower() != ".exe":
                continue
            if is_junk_exe(target_path):
                continue
            key = f"{target_low}|{args.lower()}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            discovered.append(
                DiscoveredGame(
                    title=clean_game_title(lnk_path.stem),
                    platform="pc",
                    launch_type="exe",
                    executable_path=target,
                    launch_args=args,
                    working_dir=working_dir or str(target_path.parent),
                    install_dir=working_dir or str(target_path.parent),
                )
            )
    except Exception:
        return discovered
    return discovered
