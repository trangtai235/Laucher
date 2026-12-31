import os
from datetime import datetime, timedelta
from pathlib import Path

import psutil

from .config import COVERS_DIR, HEROES_DIR, ICONS_DIR
from .database import GameDatabase
from .models import Game


def get_disk_partitions_usage() -> list[dict]:
    out: list[dict] = []
    seen_mounts: set[str] = set()
    try:
        for part in psutil.disk_partitions(all=False):
            mp = part.mountpoint
            if not mp or mp in seen_mounts:
                continue
            seen_mounts.add(mp)
            try:
                du = psutil.disk_usage(mp)
                if du.total <= 0:
                    continue
                out.append(
                    {
                        "mount": mp,
                        "total_bytes": int(du.total),
                        "used_bytes": int(du.used),
                        "free_bytes": int(du.free),
                        "percent": round(float(du.percent), 1),
                    }
                )
            except (OSError, PermissionError):
                continue
    except Exception:
        pass
    return out


def find_stale_games(games: list[Game], days: int = 60) -> list[Game]:
    cutoff = datetime.now() - timedelta(days=max(1, int(days)))
    stale: list[Game] = []
    for g in games:
        if g.is_hidden:
            continue
        raw = str(g.last_played_at or g.added_at or "").strip()
        if not raw:
            continue
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone().replace(tzinfo=None)
            if dt < cutoff:
                stale.append(g)
        except Exception:
            continue
    stale.sort(key=lambda g: g.install_size_bytes or 0, reverse=True)
    return stale


def _dir_size_and_files(directory: Path) -> tuple[int, list[Path]]:
    files: list[Path] = []
    total = 0
    if not directory.is_dir():
        return 0, files
    try:
        for p in directory.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                    files.append(p)
                except OSError:
                    continue
    except (OSError, PermissionError):
        pass
    return total, files


def scan_reclaimable_caches(db: GameDatabase) -> list[dict]:
    """Find safe-to-clean orphan artwork files + DirectX/NVIDIA shader caches."""
    targets: list[dict] = []

    # 1. Orphan artwork inside Nexus data dirs
    referenced: set[str] = set()
    for g in db.list_games(include_hidden=True):
        for p in (g.cover_path, g.hero_path, g.icon_path):
            if p:
                referenced.add(os.path.normcase(os.path.abspath(p)))
    for l in db.list_launchers(pinned_only=False):
        if l.icon_path:
            referenced.add(os.path.normcase(os.path.abspath(l.icon_path)))

    orphan_files: list[Path] = []
    orphan_bytes = 0
    for d in (COVERS_DIR, HEROES_DIR, ICONS_DIR):
        if not d.is_dir():
            continue
        for f in d.iterdir():
            if not f.is_file():
                continue
            norm = os.path.normcase(os.path.abspath(str(f)))
            if norm not in referenced:
                try:
                    orphan_bytes += f.stat().st_size
                    orphan_files.append(f)
                except OSError:
                    continue
    if orphan_files:
        targets.append(
            {
                "key": "orphan_art",
                "label": "Ảnh bìa & icon mồ côi trong Nexus",
                "bytes": orphan_bytes,
                "count": len(orphan_files),
                "files": orphan_files,
            }
        )

    # 2. Safe Windows GPU Shader Caches
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        la = Path(local_app)
        for key, label, path in (
            ("d3d_cache", "DirectX Shader Cache (D3DSCache)", la / "D3DSCache"),
            ("nv_dxcache", "NVIDIA Shader Cache (DXCache)", la / "NVIDIA" / "DXCache"),
        ):
            sz, files = _dir_size_and_files(path)
            if files and sz > 0:
                targets.append(
                    {
                        "key": key,
                        "label": label,
                        "bytes": sz,
                        "count": len(files),
                        "files": files,
                    }
                )
    return targets


def clean_cache_targets(targets: list[dict]) -> tuple[int, int]:
    deleted = 0
    freed = 0
    for t in targets or []:
        for fp in t.get("files") or []:
            p = Path(fp)
            if not p.is_file():
                continue
            try:
                sz = p.stat().st_size
                p.unlink()
                deleted += 1
                freed += sz
            except OSError:
                continue
    return deleted, freed
