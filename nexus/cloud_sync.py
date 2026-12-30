import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from .database import GameDatabase
from .utils import format_relative_time


def detect_cloud_folders() -> list[tuple[str, str]]:
    """Detect existing local cloud-sync folders (OneDrive, Google Drive, Dropbox)."""
    home = Path.home()
    candidates = [
        ("OneDrive", os.environ.get("OneDrive", "")),
        ("OneDrive", os.environ.get("OneDriveConsumer", "")),
        ("OneDrive Work", os.environ.get("OneDriveCommercial", "")),
        ("OneDrive", str(home / "OneDrive")),
        ("Google Drive", str(home / "Google Drive")),
        ("Google Drive", r"G:\My Drive"),
        ("Dropbox", str(home / "Dropbox")),
    ]
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for label, path_str in candidates:
        if not path_str:
            continue
        p = Path(path_str)
        try:
            if not p.is_dir():
                continue
        except OSError:
            continue
        norm = str(p.resolve()).lower()
        if norm in seen:
            continue
        seen.add(norm)
        found.append((label, str(p)))
    return found


class CloudSyncManager:
    SYNC_SUBDIR = "NexusGameLauncher"
    SYNC_FILENAME = "nexus_library_sync.json"
    MAX_BACKUPS = 3

    def _target_root(self, sync_dir: Path) -> Path:
        p = Path(sync_dir)
        if p.name.lower() == self.SYNC_SUBDIR.lower():
            return p
        return p / self.SYNC_SUBDIR

    def sync_file_path(self, sync_dir: Path) -> Path:
        return self._target_root(sync_dir) / self.SYNC_FILENAME

    def push_sync(self, db: GameDatabase, sync_dir: Path) -> tuple[bool, str]:
        try:
            root = self._target_root(Path(sync_dir))
            backups_dir = root / "backups"
            root.mkdir(parents=True, exist_ok=True)
            backups_dir.mkdir(parents=True, exist_ok=True)

            target = root / self.SYNC_FILENAME
            fd, tmp_name = tempfile.mkstemp(prefix=".sync_", suffix=".json", dir=str(root))
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                count = db.export_to_json(tmp_path)
                os.replace(tmp_path, target)
            except Exception:
                if tmp_path.exists():
                    tmp_path.unlink()
                raise

            # Rolling timestamped backup (keeps latest MAX_BACKUPS files)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            snap = backups_dir / f"nexus_backup_{stamp}.json"
            shutil.copy2(target, snap)

            snaps = sorted(backups_dir.glob("nexus_backup_*.json"), key=lambda p: p.name, reverse=True)
            for old in snaps[self.MAX_BACKUPS:]:
                try:
                    old.unlink()
                except OSError:
                    pass

            return True, f"Đã đồng bộ {count} game lên Cloud."
        except Exception as exc:
            return False, f"Lỗi đồng bộ Cloud: {exc}"

    def pull_restore(self, db: GameDatabase, sync_dir: Path) -> tuple[bool, str]:
        target = self.sync_file_path(Path(sync_dir))
        if not target.is_file():
            return False, "Không tìm thấy tệp đồng bộ nexus_library_sync.json trong thư mục đã chọn."
        try:
            imported, skipped = db.import_from_json(target)
            return True, f"Đã khôi phục {imported} game mới từ Cloud (bỏ qua {skipped} mục trùng)."
        except Exception as exc:
            return False, f"Lỗi khôi phục từ Cloud: {exc}"

    def get_sync_status(self, sync_dir: str) -> str:
        if not sync_dir:
            return "Chưa chọn thư mục đồng bộ"
        target = self.sync_file_path(Path(sync_dir))
        if not target.is_file():
            return "Chưa từng đồng bộ"
        try:
            dt = datetime.fromtimestamp(target.stat().st_mtime).isoformat(timespec="seconds")
            return f"Lần cuối: {format_relative_time(dt)}"
        except OSError:
            return "Không đọc được trạng thái"
