from pathlib import Path
from typing import Any

from .config import COVERS_DIR, HEROES_DIR, ICONS_DIR
from .database import GameDatabase
from .models import Game


def _norm_path(path_str: str) -> str:
    if not path_str:
        return ""
    try:
        return str(Path(path_str).resolve()).lower()
    except OSError:
        return path_str.strip().replace("/", "\\").lower()


def scan_library_health(
    db: GameDatabase,
    covers_dir: Path = COVERS_DIR,
    heroes_dir: Path = HEROES_DIR,
    icons_dir: Path = ICONS_DIR,
) -> dict[str, Any]:
    games = db.list_games(include_hidden=True)
    missing_games: list[Game] = []
    used_files: set[str] = set()

    for g in games:
        ltype = (g.launch_type or "exe").lower()
        exe = (g.executable_path or "").strip()
        if ltype in ("exe", "lnk") and exe:
            if not Path(exe).is_file():
                missing_games.append(g)

        for art in (g.cover_path, g.hero_path, g.icon_path):
            if art:
                used_files.add(_norm_path(art))

    for l in db.list_launchers(pinned_only=False):
        if l.icon_path:
            used_files.add(_norm_path(l.icon_path))

    orphan_files: list[Path] = []
    orphan_bytes = 0
    for d in (covers_dir, heroes_dir, icons_dir):
        if not d or not Path(d).is_dir():
            continue
        for fp in Path(d).iterdir():
            if not fp.is_file():
                continue
            if _norm_path(str(fp)) in used_files:
                continue
            try:
                orphan_bytes += fp.stat().st_size
                orphan_files.append(fp)
            except OSError:
                continue

    return {
        "missing_games": missing_games,
        "orphan_files": orphan_files,
        "orphan_bytes": orphan_bytes,
    }


def clean_orphan_cache_files(files: list[Path]) -> tuple[int, int]:
    deleted = 0
    freed = 0
    for fp in files or []:
        try:
            p = Path(fp)
            if p.is_file():
                sz = p.stat().st_size
                p.unlink()
                deleted += 1
                freed += sz
        except OSError:
            continue
    return deleted, freed
