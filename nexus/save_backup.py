import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import get_data_dir
from .models import Game
from .utils import normalize_search_text

_MAX_SAVE_BYTES = 150 * 1024 * 1024  # 150 MB safety limit


def get_save_backups_dir() -> Path:
    return get_data_dir() / "save_backups"


def _game_backup_dir(game_id: int, backups_root: Optional[Path] = None) -> Path:
    root = Path(backups_root) if backups_root is not None else get_save_backups_dir()
    return root / f"game_{int(game_id)}"


def suggest_save_folders(game_title: str) -> list[tuple[str, str]]:
    """Suggest existing Windows save directories matching the game title."""
    home = Path.home()
    docs = home / "Documents"
    roots = [
        ("Rockstar Games", docs / "Rockstar Games"),
        ("My Games", docs / "My Games"),
        ("Saved Games", home / "Saved Games"),
        ("AppData Roaming", Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming")))),
        ("AppData Local", Path(os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local")))),
    ]
    tokens = [t for t in normalize_search_text(game_title).split() if len(t) >= 3]
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for label, base in roots:
        if not base.is_dir():
            continue
        try:
            for child in base.iterdir():
                if not child.is_dir():
                    continue
                cname = normalize_search_text(child.name)
                if tokens and any(tok in cname for tok in tokens):
                    norm = str(child.resolve()).lower()
                    if norm not in seen:
                        seen.add(norm)
                        found.append((f"{label}: {child.name}", str(child)))
        except OSError:
            continue
        if len(found) >= 6:
            break
    return found[:6]


def backup_game_save(
    game: Game,
    backups_root: Optional[Path] = None,
    max_backups: int = 5,
    cloud_sync_dir: Optional[Path] = None,
) -> tuple[bool, str, Optional[Path]]:
    if game.id is None:
        return False, "Game chưa có ID hợp lệ.", None
    raw_dir = (game.save_dir or "").strip()
    if not raw_dir:
        return False, "Chưa chọn thư mục Save Game.", None
    save_path = Path(raw_dir)
    if not save_path.is_dir():
        return False, f"Không tìm thấy thư mục Save: {raw_dir}", None

    files: list[Path] = []
    total_size = 0
    for fp in save_path.rglob("*"):
        if not fp.is_file():
            continue
        try:
            total_size += fp.stat().st_size
            files.append(fp)
        except OSError:
            continue
        if total_size > _MAX_SAVE_BYTES:
            return False, "Thư mục Save vượt quá 150 MB — bỏ qua tự nén để tránh nặng máy.", None

    if not files:
        return False, "Thư mục Save đang trống.", None

    dest_dir = _game_backup_dir(game.id, backups_root)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    zip_path = dest_dir / f"save_{stamp}.zip"

    try:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fp in files:
                arcname = fp.relative_to(save_path).as_posix()
                zf.write(fp, arcname=arcname)
    except Exception as exc:
        if zip_path.exists():
            try:
                zip_path.unlink()
            except OSError:
                pass
        return False, f"Lỗi khi nén bản sao lưu Save: {exc}", None

    # Rolling retention
    zips = sorted(dest_dir.glob("save_*.zip"), key=lambda p: p.name, reverse=True)
    for old in zips[max(1, int(max_backups)):]:
        try:
            old.unlink()
        except OSError:
            pass

    # Optional mirror into Cloud Sync directory
    if cloud_sync_dir is not None and Path(cloud_sync_dir).is_dir():
        try:
            c_root = Path(cloud_sync_dir)
            if c_root.name.lower() != "nexusgamelauncher":
                c_root = c_root / "NexusGameLauncher"
            c_dest = c_root / "save_backups" / f"game_{game.id}"
            c_dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(zip_path, c_dest / zip_path.name)
            czips = sorted(c_dest.glob("save_*.zip"), key=lambda p: p.name, reverse=True)
            for old in czips[max(1, int(max_backups)):]:
                try:
                    old.unlink()
                except OSError:
                    pass
        except Exception:
            pass

    return True, f"Đã sao lưu {len(files)} tệp save ({zip_path.stat().st_size / 1024:.1f} KB).", zip_path


def list_game_save_backups(game_id: int, backups_root: Optional[Path] = None) -> list[dict]:
    dest_dir = _game_backup_dir(game_id, backups_root)
    if not dest_dir.is_dir():
        return []
    out: list[dict] = []
    for zp in sorted(dest_dir.glob("save_*.zip"), key=lambda p: p.name, reverse=True):
        try:
            st = zp.stat()
            created = datetime.fromtimestamp(st.st_mtime).strftime("%H:%M:%S %d/%m/%Y")
            out.append({"path": zp, "name": zp.name, "size": int(st.st_size), "created": created})
        except OSError:
            continue
    return out


def restore_game_save(zip_path: Path, target_save_dir: Path) -> tuple[bool, str]:
    zp = Path(zip_path)
    target = Path(target_save_dir)
    if not zp.is_file():
        return False, "Không tìm thấy tệp sao lưu ZIP."
    try:
        target.mkdir(parents=True, exist_ok=True)
        target_resolved = target.resolve()
        with zipfile.ZipFile(zp, "r") as zf:
            members = zf.infolist()
            # Strict zip-slip protection before extracting any entry
            for info in members:
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or ":" in name.split("/")[0]:
                    return False, f"Tệp sao lưu chứa đường dẫn không an toàn: {info.filename}"
                resolved_out = (target_resolved / name).resolve()
                try:
                    resolved_out.relative_to(target_resolved)
                except ValueError:
                    return False, f"Tệp sao lưu bị chặn vì nguy cơ ghi đè ngoài thư mục: {info.filename}"
            zf.extractall(target_resolved)
        return True, f"Đã khôi phục thành công {len(members)} mục vào:\n{target}"
    except Exception as exc:
        return False, f"Lỗi khi khôi phục Save Game: {exc}"
