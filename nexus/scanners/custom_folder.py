import os
import re
from pathlib import Path
from typing import Optional

from ..models import DiscoveredGame
from ..utils import clean_game_title

DIR_BLACKLIST = {
    "redist", "_commonredist", "vcredist", "directx", "dxsetup", "dotnet",
    "installer", "installers", "uninstall", "unins", "crashreport", "crashreports",
    "crashhandler", "easyanticheat", "battleye", "anticheat", "prereq", "prerequisites",
    "support", "docs", "documentation", "manual", "manuals", "soundtrack", "ost",
    "artbook", "bonus", "wallpaper", "wallpapers", "mods", "mod", "saves", "save",
    "logs", "log", "temp", "tmp", "cache", "backup", "backups", "updates", "update",
    "patch", "patches", "tools", "sdk", "editor", "server", "dedicated", "redistrib",
    "licenses", "legal", "thirdparty", "locales", "swiftshader", "webview",
}

EXE_BLACKLIST_SUBSTRINGS = (
    "unins",
    "uninstall",
    "setup",
    "install",
    "redist",
    "vcredist",
    "dxsetup",
    "dxwebsetup",
    "dotnet",
    "crash",
    "bugsplat",
    "reporter",
    "updater",
    "update",
    "helper",
    "anticheat",
    "easyanticheat",
    "battleye",
    "prereq",
    "server",
    "dedicated",
    "config",
    "settings",
    "benchmark",
    "cefsharp",
    "cefprocess",
    "qtwebengine",
    "notification",
    "steamerror",
    "activation",
    "repair",
    "language",
    "select",
    "regfix",
    "directx",
    "physx",
    "openal",
    "ue4prereq",
    "ueprereq",
    "unitycrashhandler",
    "consolehost",
    "7z",
    "rar",
    "cmd",
    "powershell",
)

COMMON_GAME_ROOTS = [
    r"C:\Games",
    r"D:\Games",
    r"E:\Games",
    r"F:\Games",
    r"D:\Game",
    r"E:\Game",
    r"C:\Game",
]

_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if len(w) >= 2}


def is_junk_exe(exe_path: Path) -> bool:
    stem = exe_path.stem.lower()
    if any(bad in stem for bad in EXE_BLACKLIST_SUBSTRINGS):
        return True
    try:
        if exe_path.stat().st_size < 150 * 1024:  # < 150 KB stubs/wrappers
            return True
    except OSError:
        return True
    return False


def _score_exe(exe_path: Path, game_root: Path) -> float:
    score = 0.0
    stem = exe_path.stem.lower()
    folder_tokens = _tokens(game_root.name)
    exe_tokens = _tokens(stem)

    if folder_tokens and exe_tokens:
        overlap = len(folder_tokens & exe_tokens)
        score += overlap * 30.0
        if stem == re.sub(r"[^a-z0-9]", "", game_root.name.lower()):
            score += 45.0

    # Unreal Engine shipping binary is almost always the real game executable
    if stem.endswith("-win64-shipping") or stem.endswith("-win32-shipping"):
        score += 50.0

    # Prefer binaries closer to the game folder root
    try:
        depth = len(exe_path.relative_to(game_root).parts) - 1
    except ValueError:
        depth = 3
    score += max(0, 4 - depth) * 10.0

    # Discourage generic "launcher" unless it's the only option
    if "launcher" in stem:
        score -= 12.0

    # Slightly favor larger executables (capped)
    try:
        size_mb = exe_path.stat().st_size / (1024 * 1024)
        score += min(size_mb, 80.0) * 0.4
    except OSError:
        pass

    return score


def pick_best_executable(game_dir: Path, max_depth: int = 3) -> Optional[Path]:
    if not game_dir.is_dir():
        return None
    candidates: list[Path] = []
    root_depth = len(game_dir.parts)
    try:
        for dirpath, dirnames, filenames in os.walk(game_dir):
            cur = Path(dirpath)
            depth = len(cur.parts) - root_depth
            if depth >= max_depth:
                dirnames[:] = []
            else:
                dirnames[:] = [
                    d for d in dirnames
                    if d.lower() not in DIR_BLACKLIST and not d.startswith(".")
                ]
            for fn in filenames:
                if not fn.lower().endswith(".exe"):
                    continue
                exe_path = cur / fn
                if not is_junk_exe(exe_path):
                    candidates.append(exe_path)
    except (OSError, PermissionError):
        return None

    if not candidates:
        return None
    candidates.sort(key=lambda p: _score_exe(p, game_dir), reverse=True)
    return candidates[0]


def scan_folder(folder_path: Path) -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    if not folder_path.is_dir():
        return discovered

    try:
        children = list(folder_path.iterdir())
    except (OSError, PermissionError):
        return discovered

    # Check if folder itself directly looks like a single game folder
    direct_exes = [
        p for p in children
        if p.is_file() and p.suffix.lower() == ".exe" and not is_junk_exe(p)
    ]
    subdirs = [
        p for p in children
        if p.is_dir() and p.name.lower() not in DIR_BLACKLIST and not p.name.startswith(".")
    ]

    if direct_exes and not subdirs:
        best = pick_best_executable(folder_path)
        if best:
            discovered.append(
                DiscoveredGame(
                    title=clean_game_title(folder_path.name),
                    platform="pc",
                    launch_type="exe",
                    executable_path=str(best),
                    working_dir=str(best.parent),
                    install_dir=str(folder_path),
                )
            )
        return discovered

    # Standard library root containing one subfolder per game
    for sub in subdirs:
        best = pick_best_executable(sub, max_depth=3)
        if not best:
            continue
        discovered.append(
            DiscoveredGame(
                title=clean_game_title(sub.name),
                platform="pc",
                launch_type="exe",
                executable_path=str(best),
                working_dir=str(best.parent),
                install_dir=str(sub),
            )
        )

    # Also include standalone game exes placed directly in the folder
    for exe in direct_exes:
        discovered.append(
            DiscoveredGame(
                title=clean_game_title(exe.stem),
                platform="pc",
                launch_type="exe",
                executable_path=str(exe),
                working_dir=str(exe.parent),
                install_dir=str(folder_path),
            )
        )

    return discovered


def scan_custom_folders(folders: list[str], include_common: bool = True) -> list[DiscoveredGame]:
    targets: list[Path] = []
    seen: set[str] = set()
    raw_list = list(folders)
    if include_common:
        raw_list.extend(COMMON_GAME_ROOTS)

    for f in raw_list:
        if not f:
            continue
        p = Path(f)
        if not p.is_dir():
            continue
        norm = str(p).lower().rstrip("\\/")
        if norm in seen:
            continue
        seen.add(norm)
        targets.append(p)

    discovered: list[DiscoveredGame] = []
    for t in targets:
        discovered.extend(scan_folder(t))
    return discovered
