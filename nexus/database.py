import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from .config import DEFAULT_SETTINGS
from .models import Game, GameFolder, GameLauncherApp, PlaySession, now_iso


_SENSITIVE_SETTING_KEYS = {
    "supabase_access_token",
    "supabase_refresh_token",
    "supabase_expires_at",
    "supabase_auth_provider",
    "account_profile_updated_at",
    "supabase_key",
    "supabase_url",
    "device_id",
    "supabase_sync_hash",
    "cloud_tombstones",
}


class GameDatabase:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._conn.execute("PRAGMA cache_size=-2000;")
        self._conn.execute("PRAGMA mmap_size=0;")
        self._conn.execute("PRAGMA temp_store=MEMORY;")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS games (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    sort_title TEXT DEFAULT '',
                    platform TEXT DEFAULT 'pc',
                    external_id TEXT DEFAULT '',
                    launch_type TEXT DEFAULT 'exe',
                    executable_path TEXT NOT NULL,
                    launch_args TEXT DEFAULT '',
                    working_dir TEXT DEFAULT '',
                    install_dir TEXT DEFAULT '',
                    cover_path TEXT DEFAULT '',
                    hero_path TEXT DEFAULT '',
                    icon_path TEXT DEFAULT '',
                    tags_json TEXT DEFAULT '[]',
                    notes TEXT DEFAULT '',
                    rating INTEGER DEFAULT 0,
                    is_favorite INTEGER DEFAULT 0,
                    is_hidden INTEGER DEFAULT 0,
                    play_count INTEGER DEFAULT 0,
                    total_playtime_seconds INTEGER DEFAULT 0,
                    last_played_at TEXT,
                    added_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS play_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    game_id INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    duration_seconds INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS scan_folders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL UNIQUE,
                    added_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS launchers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    category TEXT DEFAULT 'store',
                    launch_type TEXT DEFAULT 'exe',
                    executable_path TEXT NOT NULL,
                    launch_args TEXT DEFAULT '',
                    working_dir TEXT DEFAULT '',
                    icon_path TEXT DEFAULT '',
                    accent_color TEXT DEFAULT '#38BDF8',
                    is_pinned INTEGER DEFAULT 1,
                    launch_count INTEGER DEFAULT 0,
                    last_launched_at TEXT,
                    added_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS folders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    color TEXT DEFAULT '#38BDF8',
                    description TEXT DEFAULT '',
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS game_folders (
                    game_id INTEGER NOT NULL,
                    folder_id INTEGER NOT NULL,
                    added_at TEXT NOT NULL,
                    PRIMARY KEY (game_id, folder_id),
                    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE,
                    FOREIGN KEY (folder_id) REFERENCES folders(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS session_telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    game_id INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    duration_seconds INTEGER NOT NULL DEFAULT 0,
                    avg_cpu REAL NOT NULL DEFAULT 0.0,
                    peak_cpu REAL NOT NULL DEFAULT 0.0,
                    peak_ram_pct REAL NOT NULL DEFAULT 0.0,
                    battery_start INTEGER,
                    battery_end INTEGER,
                    battery_drain INTEGER,
                    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_telemetry_game_started ON session_telemetry (game_id, started_at DESC);

                CREATE INDEX IF NOT EXISTS idx_games_platform ON games(platform);
                CREATE INDEX IF NOT EXISTS idx_games_exe ON games(executable_path);
                CREATE INDEX IF NOT EXISTS idx_sessions_game ON play_sessions(game_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_started ON play_sessions(started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_launchers_exe ON launchers(executable_path);
                CREATE INDEX IF NOT EXISTS idx_game_folders_folder ON game_folders(folder_id);
                CREATE INDEX IF NOT EXISTS idx_game_folders_game ON game_folders(game_id);
                """
            )
            # Safe additive migrations for existing databases
            cols = {
                str(r["name"]).lower()
                for r in self._conn.execute("PRAGMA table_info(games)").fetchall()
            }
            if "completion_status" not in cols:
                self._conn.execute("ALTER TABLE games ADD COLUMN completion_status TEXT DEFAULT 'none'")
            if "cpu_priority" not in cols:
                self._conn.execute("ALTER TABLE games ADD COLUMN cpu_priority TEXT DEFAULT 'normal'")
            if "companion_apps_json" not in cols:
                self._conn.execute("ALTER TABLE games ADD COLUMN companion_apps_json TEXT DEFAULT '[]'")
            if "save_dir" not in cols:
                self._conn.execute("ALTER TABLE games ADD COLUMN save_dir TEXT DEFAULT ''")
            if "screenshots_dir" not in cols:
                self._conn.execute("ALTER TABLE games ADD COLUMN screenshots_dir TEXT DEFAULT ''")
            if "is_pinned" not in cols:
                self._conn.execute("ALTER TABLE games ADD COLUMN is_pinned INTEGER DEFAULT 0")
            if "install_size_bytes" not in cols:
                self._conn.execute("ALTER TABLE games ADD COLUMN install_size_bytes INTEGER DEFAULT 0")

    def optimize_memory(self) -> None:
        try:
            self._conn.execute("PRAGMA shrink_memory;")
        except Exception:
            pass

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    @staticmethod
    def _row_to_game(row: sqlite3.Row) -> Game:
        try:
            tags = json.loads(row["tags_json"] or "[]")
            if not isinstance(tags, list):
                tags = []
        except json.JSONDecodeError:
            tags = []
        keys = set(row.keys())
        raw_comp = row["companion_apps_json"] if "companion_apps_json" in keys else "[]"
        try:
            comp_apps = json.loads(raw_comp or "[]")
            if not isinstance(comp_apps, list):
                comp_apps = []
        except json.JSONDecodeError:
            comp_apps = []
        return Game(
            id=row["id"],
            title=row["title"] or "",
            sort_title=row["sort_title"] or "",
            platform=row["platform"] or "pc",
            external_id=row["external_id"] or "",
            launch_type=row["launch_type"] or "exe",
            executable_path=row["executable_path"] or "",
            launch_args=row["launch_args"] or "",
            working_dir=row["working_dir"] or "",
            install_dir=row["install_dir"] or "",
            cover_path=row["cover_path"] or "",
            hero_path=row["hero_path"] or "",
            icon_path=row["icon_path"] or "",
            tags=[str(t).strip() for t in tags if str(t).strip()],
            notes=row["notes"] or "",
            rating=int(row["rating"] or 0),
            is_favorite=bool(row["is_favorite"]),
            is_hidden=bool(row["is_hidden"]),
            play_count=int(row["play_count"] or 0),
            total_playtime_seconds=int(row["total_playtime_seconds"] or 0),
            last_played_at=row["last_played_at"],
            completion_status=str(row["completion_status"] or "none") if "completion_status" in keys else "none",
            cpu_priority=str(row["cpu_priority"] or "normal") if "cpu_priority" in keys else "normal",
            companion_apps=[c for c in comp_apps if isinstance(c, dict) and c.get("path")],
            save_dir=str(row["save_dir"] or "") if "save_dir" in keys else "",
            screenshots_dir=str(row["screenshots_dir"] or "") if "screenshots_dir" in keys else "",
            is_pinned=bool(row["is_pinned"]) if "is_pinned" in keys else False,
            install_size_bytes=int(row["install_size_bytes"] or 0) if "install_size_bytes" in keys else 0,
            added_at=row["added_at"] or "",
            updated_at=row["updated_at"] or "",
        )

    def add_game(self, game: Game) -> Game:
        ts = now_iso()
        if not game.added_at:
            game.added_at = ts
        game.updated_at = ts
        if not game.sort_title:
            game.sort_title = game.title.lower()
        tags_clean = sorted({t.strip() for t in game.tags if t and t.strip()}, key=str.lower)
        game.tags = tags_clean
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO games (
                    title, sort_title, platform, external_id, launch_type,
                    executable_path, launch_args, working_dir, install_dir,
                    cover_path, hero_path, icon_path, tags_json, notes,
                    rating, is_favorite, is_hidden, play_count,
                    total_playtime_seconds, last_played_at,
                    completion_status, cpu_priority, companion_apps_json,
                    save_dir, screenshots_dir, is_pinned, install_size_bytes,
                    added_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    game.title.strip(),
                    game.sort_title.strip(),
                    game.platform,
                    game.external_id,
                    game.launch_type,
                    game.executable_path,
                    game.launch_args,
                    game.working_dir,
                    game.install_dir,
                    game.cover_path,
                    game.hero_path,
                    game.icon_path,
                    json.dumps(game.tags, ensure_ascii=False),
                    game.notes,
                    int(max(0, min(5, game.rating))),
                    int(bool(game.is_favorite)),
                    int(bool(game.is_hidden)),
                    int(max(0, game.play_count)),
                    int(max(0, game.total_playtime_seconds)),
                    game.last_played_at,
                    game.completion_status or "none",
                    game.cpu_priority or "normal",
                    json.dumps(game.companion_apps or [], ensure_ascii=False),
                    game.save_dir or "",
                    game.screenshots_dir or "",
                    int(bool(game.is_pinned)),
                    int(max(0, game.install_size_bytes or 0)),
                    game.added_at,
                    game.updated_at,
                ),
            )
            game.id = cur.lastrowid
        return game

    def update_game(self, game: Game) -> Game:
        if game.id is None:
            raise ValueError("Game id is required for update")
        game.updated_at = now_iso()
        game.sort_title = game.sort_title or game.title.lower()
        game.tags = sorted({t.strip() for t in game.tags if t and t.strip()}, key=str.lower)
        with self._conn:
            self._conn.execute(
                """
                UPDATE games SET
                    title=?, sort_title=?, platform=?, external_id=?, launch_type=?,
                    executable_path=?, launch_args=?, working_dir=?, install_dir=?,
                    cover_path=?, hero_path=?, icon_path=?, tags_json=?, notes=?,
                    rating=?, is_favorite=?, is_hidden=?, play_count=?,
                    total_playtime_seconds=?, last_played_at=?,
                    completion_status=?, cpu_priority=?, companion_apps_json=?,
                    save_dir=?, screenshots_dir=?, is_pinned=?, install_size_bytes=?,
                    updated_at=?
                WHERE id=?
                """,
                (
                    game.title.strip(),
                    game.sort_title.strip(),
                    game.platform,
                    game.external_id,
                    game.launch_type,
                    game.executable_path,
                    game.launch_args,
                    game.working_dir,
                    game.install_dir,
                    game.cover_path,
                    game.hero_path,
                    game.icon_path,
                    json.dumps(game.tags, ensure_ascii=False),
                    game.notes,
                    int(max(0, min(5, game.rating))),
                    int(bool(game.is_favorite)),
                    int(bool(game.is_hidden)),
                    int(max(0, game.play_count)),
                    int(max(0, game.total_playtime_seconds)),
                    game.last_played_at,
                    game.completion_status or "none",
                    game.cpu_priority or "normal",
                    json.dumps(game.companion_apps or [], ensure_ascii=False),
                    game.save_dir or "",
                    game.screenshots_dir or "",
                    int(bool(game.is_pinned)),
                    int(max(0, game.install_size_bytes or 0)),
                    game.updated_at,
                    game.id,
                ),
            )
        return game

    def update_game_install_size(self, game_id: int, size_bytes: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE games SET install_size_bytes=?, updated_at=? WHERE id=?",
                (int(max(0, size_bytes)), now_iso(), int(game_id)),
            )

    def delete_game(self, game_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM games WHERE id=?", (game_id,))

    def get_game(self, game_id: int) -> Optional[Game]:
        row = self._conn.execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()
        return self._row_to_game(row) if row else None

    def list_games(self, include_hidden: bool = True) -> list[Game]:
        if include_hidden:
            rows = self._conn.execute("SELECT * FROM games ORDER BY title COLLATE NOCASE").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM games WHERE is_hidden=0 ORDER BY title COLLATE NOCASE"
            ).fetchall()
        return [self._row_to_game(r) for r in rows]

    def find_duplicate(
        self,
        platform: str,
        external_id: str,
        executable_path: str,
        install_dir: str = "",
        launch_args: str = "",
    ) -> Optional[Game]:
        if external_id and platform:
            row = self._conn.execute(
                "SELECT * FROM games WHERE lower(platform)=lower(?) AND lower(external_id)=lower(?) LIMIT 1",
                (platform, external_id),
            ).fetchone()
            if row:
                return self._row_to_game(row)

        exe_norm = executable_path.strip().replace("/", "\\").lower()
        args_norm = launch_args.strip().lower()
        if exe_norm:
            rows = self._conn.execute("SELECT * FROM games").fetchall()
            for r in rows:
                r_exe = (r["executable_path"] or "").strip().replace("/", "\\").lower()
                r_args = (r["launch_args"] or "").strip().lower()
                if r_exe == exe_norm and r_args == args_norm:
                    return self._row_to_game(r)

        inst_norm = install_dir.strip().replace("/", "\\").rstrip("\\").lower()
        if inst_norm and len(inst_norm) > 6:
            rows = self._conn.execute("SELECT * FROM games").fetchall()
            for r in rows:
                r_inst = (r["install_dir"] or "").strip().replace("/", "\\").rstrip("\\").lower()
                if r_inst and r_inst == inst_norm and (r["platform"] or "").lower() == (platform or "").lower():
                    return self._row_to_game(r)

        return None

    def record_play_session(
        self, game_id: int, started_at: str, ended_at: str, duration_seconds: int
    ) -> None:
        duration_seconds = max(0, int(duration_seconds))
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO play_sessions (game_id, started_at, ended_at, duration_seconds)
                VALUES (?, ?, ?, ?)
                """,
                (game_id, started_at, ended_at, duration_seconds),
            )
            self._conn.execute(
                """
                UPDATE games SET
                    play_count = play_count + 1,
                    total_playtime_seconds = total_playtime_seconds + ?,
                    last_played_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (duration_seconds, started_at, now_iso(), game_id),
            )

    def get_recent_sessions(self, game_id: int, limit: int = 10) -> list[PlaySession]:
        rows = self._conn.execute(
            """
            SELECT * FROM play_sessions
            WHERE game_id=?
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (game_id, limit),
        ).fetchall()
        return [
            PlaySession(
                id=r["id"],
                game_id=r["game_id"],
                started_at=r["started_at"],
                ended_at=r["ended_at"],
                duration_seconds=int(r["duration_seconds"] or 0),
            )
            for r in rows
        ]

    def get_all_tags(self) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        rows = self._conn.execute("SELECT tags_json FROM games WHERE is_hidden=0").fetchall()
        for r in rows:
            try:
                tags = json.loads(r["tags_json"] or "[]")
            except json.JSONDecodeError:
                tags = []
            for t in tags:
                name = str(t).strip()
                if name:
                    counts[name] = counts.get(name, 0) + 1
        return sorted(counts.items(), key=lambda x: (-x[1], x[0].lower()))

    def get_platform_counts(self) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT platform, COUNT(*) AS cnt FROM games WHERE is_hidden=0 GROUP BY platform"
        ).fetchall()
        return {r["platform"]: int(r["cnt"]) for r in rows}

    def get_scan_folders(self) -> list[str]:
        rows = self._conn.execute("SELECT path FROM scan_folders ORDER BY added_at ASC").fetchall()
        return [r["path"] for r in rows]

    def add_scan_folder(self, path: str) -> None:
        clean = str(Path(path)).strip()
        if not clean:
            return
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO scan_folders (path, added_at) VALUES (?, ?)",
                (clean, now_iso()),
            )

    def remove_scan_folder(self, path: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM scan_folders WHERE lower(path)=lower(?)", (path.strip(),))

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
        if not row:
            return DEFAULT_SETTINGS.get(key, default)
        try:
            return json.loads(row["value_json"])
        except json.JSONDecodeError:
            return DEFAULT_SETTINGS.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO settings (key, value_json) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json
                """,
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def get_all_settings(self) -> dict[str, Any]:
        merged = dict(DEFAULT_SETTINGS)
        rows = self._conn.execute("SELECT key, value_json FROM settings").fetchall()
        for r in rows:
            try:
                merged[r["key"]] = json.loads(r["value_json"])
            except json.JSONDecodeError:
                pass
        return merged

    def export_payload_dict(self) -> dict[str, Any]:
        games = self.list_games(include_hidden=True)
        launchers = self.list_launchers(pinned_only=False)
        folders = self.list_folders()
        folder_name_by_id = {f.id: f.name for f in folders if f.id is not None}
        folder_map = self.get_all_game_folder_map()
        game_folder_names: dict[int, list[str]] = {}
        for fid, gids in folder_map.items():
            fname = folder_name_by_id.get(fid)
            if not fname:
                continue
            for gid in gids:
                game_folder_names.setdefault(gid, []).append(fname)

        safe_settings = {
            k: v for k, v in self.get_all_settings().items() if k not in _SENSITIVE_SETTING_KEYS
        }

        return {
            "version": 3,
            "exported_at": now_iso(),
            "scan_folders": self.get_scan_folders(),
            "settings": safe_settings,
            "folders": [
                {
                    "name": f.name,
                    "color": f.color,
                    "description": f.description,
                    "sort_order": f.sort_order,
                    "created_at": f.created_at,
                }
                for f in folders
            ],
            "games": [
                {
                    "title": g.title,
                    "sort_title": g.sort_title,
                    "platform": g.platform,
                    "external_id": g.external_id,
                    "launch_type": g.launch_type,
                    "executable_path": g.executable_path,
                    "launch_args": g.launch_args,
                    "working_dir": g.working_dir,
                    "install_dir": g.install_dir,
                    "cover_path": g.cover_path,
                    "hero_path": g.hero_path,
                    "icon_path": g.icon_path,
                    "tags": g.tags,
                    "folders": sorted(game_folder_names.get(g.id, []), key=str.lower) if g.id is not None else [],
                    "notes": g.notes,
                    "rating": g.rating,
                    "is_favorite": g.is_favorite,
                    "is_hidden": g.is_hidden,
                    "play_count": g.play_count,
                    "total_playtime_seconds": g.total_playtime_seconds,
                    "last_played_at": g.last_played_at,
                    "completion_status": g.completion_status,
                    "cpu_priority": g.cpu_priority,
                    "companion_apps": g.companion_apps,
                    "save_dir": g.save_dir,
                    "screenshots_dir": g.screenshots_dir,
                    "is_pinned": g.is_pinned,
                    "install_size_bytes": g.install_size_bytes,
                    "added_at": g.added_at,
                }
                for g in games
            ],
            "launchers": [
                {
                    "name": l.name,
                    "category": l.category,
                    "launch_type": l.launch_type,
                    "executable_path": l.executable_path,
                    "launch_args": l.launch_args,
                    "working_dir": l.working_dir,
                    "icon_path": l.icon_path,
                    "accent_color": l.accent_color,
                    "is_pinned": l.is_pinned,
                    "launch_count": l.launch_count,
                    "last_launched_at": l.last_launched_at,
                    "added_at": l.added_at,
                }
                for l in launchers
            ],
        }

    def export_to_json(self, dest_path: Path) -> int:
        payload = self.export_payload_dict()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(payload["games"])

    def import_payload_dict(self, raw: dict[str, Any]) -> tuple[int, int]:
        # Restore folders first (skip duplicates case-insensitively)
        for fitem in raw.get("folders", []) if isinstance(raw, dict) else []:
            if not isinstance(fitem, dict):
                continue
            fname = str(fitem.get("name") or "").strip()
            if not fname or self.get_folder_by_name(fname):
                continue
            self.add_folder(
                GameFolder(
                    name=fname,
                    color=str(fitem.get("color") or "#38BDF8"),
                    description=str(fitem.get("description") or ""),
                    sort_order=int(fitem.get("sort_order", 0) or 0),
                    created_at=str(fitem.get("created_at") or now_iso()),
                )
            )
        folder_id_by_name = {f.name.lower(): f.id for f in self.list_folders() if f.id is not None}

        items = raw.get("games", []) if isinstance(raw, dict) else []
        imported = 0
        skipped = 0
        for item in items:
            if not isinstance(item, dict) or not item.get("executable_path"):
                skipped += 1
                continue
            dup = self.find_duplicate(
                platform=item.get("platform", "pc"),
                external_id=item.get("external_id", ""),
                executable_path=item.get("executable_path", ""),
                install_dir=item.get("install_dir", ""),
                launch_args=item.get("launch_args", ""),
            )
            if dup:
                target_game = dup
                skipped += 1
            else:
                game = Game(
                    title=item.get("title", "Game"),
                    sort_title=item.get("sort_title", ""),
                    platform=item.get("platform", "pc"),
                    external_id=item.get("external_id", ""),
                    launch_type=item.get("launch_type", "exe"),
                    executable_path=item.get("executable_path", ""),
                    launch_args=item.get("launch_args", ""),
                    working_dir=item.get("working_dir", ""),
                    install_dir=item.get("install_dir", ""),
                    cover_path=item.get("cover_path", ""),
                    hero_path=item.get("hero_path", ""),
                    icon_path=item.get("icon_path", ""),
                    tags=item.get("tags", []) if isinstance(item.get("tags"), list) else [],
                    notes=item.get("notes", ""),
                    rating=int(item.get("rating", 0) or 0),
                    is_favorite=bool(item.get("is_favorite", False)),
                    is_hidden=bool(item.get("is_hidden", False)),
                    play_count=int(item.get("play_count", 0) or 0),
                    total_playtime_seconds=int(item.get("total_playtime_seconds", 0) or 0),
                    last_played_at=item.get("last_played_at"),
                    completion_status=str(item.get("completion_status") or "none"),
                    cpu_priority=str(item.get("cpu_priority") or "normal"),
                    companion_apps=item.get("companion_apps", []) if isinstance(item.get("companion_apps"), list) else [],
                    save_dir=str(item.get("save_dir") or ""),
                    screenshots_dir=str(item.get("screenshots_dir") or ""),
                    is_pinned=bool(item.get("is_pinned", False)),
                    install_size_bytes=int(item.get("install_size_bytes", 0) or 0),
                    added_at=item.get("added_at", now_iso()),
                )
                target_game = self.add_game(game)
                imported += 1

            fnames = item.get("folders", [])
            if target_game.id is not None and isinstance(fnames, list):
                for raw_fn in fnames:
                    fn = str(raw_fn or "").strip()
                    if not fn:
                        continue
                    fid = folder_id_by_name.get(fn.lower())
                    if fid is None:
                        created = self.add_folder(GameFolder(name=fn))
                        fid = created.id
                        if fid is not None:
                            folder_id_by_name[fn.lower()] = fid
                    if fid is not None:
                        self.add_game_to_folder(target_game.id, fid)
        for folder in raw.get("scan_folders", []) if isinstance(raw, dict) else []:
            if isinstance(folder, str):
                self.add_scan_folder(folder)
        for litem in raw.get("launchers", []) if isinstance(raw, dict) else []:
            if not isinstance(litem, dict) or not litem.get("executable_path"):
                continue
            if self.find_duplicate_launcher(
                litem.get("executable_path", ""),
                litem.get("launch_args", ""),
                litem.get("name", ""),
            ):
                continue
            self.add_launcher(
                GameLauncherApp(
                    name=litem.get("name", "Launcher"),
                    category=litem.get("category", "store"),
                    launch_type=litem.get("launch_type", "exe"),
                    executable_path=litem.get("executable_path", ""),
                    launch_args=litem.get("launch_args", ""),
                    working_dir=litem.get("working_dir", ""),
                    icon_path=litem.get("icon_path", ""),
                    accent_color=litem.get("accent_color", "#38BDF8"),
                    is_pinned=bool(litem.get("is_pinned", True)),
                    launch_count=int(litem.get("launch_count", 0) or 0),
                    last_launched_at=litem.get("last_launched_at"),
                    added_at=litem.get("added_at", now_iso()),
                )
            )
        return imported, skipped

    def import_from_json(self, src_path: Path) -> tuple[int, int]:
        raw = json.loads(src_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return 0, 0
        return self.import_payload_dict(raw)

    # ---------- Game Launchers CRUD ----------
    @staticmethod
    def _row_to_launcher(row: sqlite3.Row) -> GameLauncherApp:
        return GameLauncherApp(
            id=row["id"],
            name=row["name"] or "",
            category=row["category"] or "store",
            launch_type=row["launch_type"] or "exe",
            executable_path=row["executable_path"] or "",
            launch_args=row["launch_args"] or "",
            working_dir=row["working_dir"] or "",
            icon_path=row["icon_path"] or "",
            accent_color=row["accent_color"] or "#38BDF8",
            is_pinned=bool(row["is_pinned"]),
            launch_count=int(row["launch_count"] or 0),
            last_launched_at=row["last_launched_at"],
            added_at=row["added_at"] or "",
        )

    def add_launcher(self, app: GameLauncherApp) -> GameLauncherApp:
        if not app.added_at:
            app.added_at = now_iso()
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO launchers (
                    name, category, launch_type, executable_path, launch_args,
                    working_dir, icon_path, accent_color, is_pinned,
                    launch_count, last_launched_at, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    app.name.strip(),
                    app.category or "store",
                    app.launch_type or "exe",
                    app.executable_path.strip(),
                    app.launch_args or "",
                    app.working_dir or "",
                    app.icon_path or "",
                    app.accent_color or "#38BDF8",
                    int(bool(app.is_pinned)),
                    int(max(0, app.launch_count)),
                    app.last_launched_at,
                    app.added_at,
                ),
            )
            app.id = cur.lastrowid
        return app

    def update_launcher(self, app: GameLauncherApp) -> GameLauncherApp:
        if app.id is None:
            raise ValueError("Launcher id is required for update")
        with self._conn:
            self._conn.execute(
                """
                UPDATE launchers SET
                    name=?, category=?, launch_type=?, executable_path=?, launch_args=?,
                    working_dir=?, icon_path=?, accent_color=?, is_pinned=?,
                    launch_count=?, last_launched_at=?
                WHERE id=?
                """,
                (
                    app.name.strip(),
                    app.category or "store",
                    app.launch_type or "exe",
                    app.executable_path.strip(),
                    app.launch_args or "",
                    app.working_dir or "",
                    app.icon_path or "",
                    app.accent_color or "#38BDF8",
                    int(bool(app.is_pinned)),
                    int(max(0, app.launch_count)),
                    app.last_launched_at,
                    app.id,
                ),
            )
        return app

    def delete_launcher(self, launcher_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM launchers WHERE id=?", (launcher_id,))

    def get_launcher(self, launcher_id: int) -> Optional[GameLauncherApp]:
        row = self._conn.execute("SELECT * FROM launchers WHERE id=?", (launcher_id,)).fetchone()
        return self._row_to_launcher(row) if row else None

    def list_launchers(self, pinned_only: bool = False) -> list[GameLauncherApp]:
        if pinned_only:
            rows = self._conn.execute(
                "SELECT * FROM launchers WHERE is_pinned=1 ORDER BY launch_count DESC, name COLLATE NOCASE"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM launchers ORDER BY is_pinned DESC, launch_count DESC, name COLLATE NOCASE"
            ).fetchall()
        return [self._row_to_launcher(r) for r in rows]

    def find_duplicate_launcher(
        self, executable_path: str, launch_args: str = "", name: str = ""
    ) -> Optional[GameLauncherApp]:
        exe_norm = (executable_path or "").strip().replace("/", "\\").lower()
        args_norm = (launch_args or "").strip().lower()
        name_norm = (name or "").strip().lower()
        rows = self._conn.execute("SELECT * FROM launchers").fetchall()
        for r in rows:
            r_exe = (r["executable_path"] or "").strip().replace("/", "\\").lower()
            r_args = (r["launch_args"] or "").strip().lower()
            r_name = (r["name"] or "").strip().lower()
            if exe_norm and r_exe == exe_norm and r_args == args_norm:
                return self._row_to_launcher(r)
            if name_norm and r_name == name_norm and r_exe and r_exe == exe_norm:
                return self._row_to_launcher(r)
        return None

    def record_launcher_open(self, launcher_id: int) -> None:
        with self._conn:
            self._conn.execute(
                """
                UPDATE launchers SET
                    launch_count = launch_count + 1,
                    last_launched_at = ?
                WHERE id = ?
                """,
                (now_iso(), launcher_id),
            )

    # ---------- Custom Game Folders CRUD ----------
    @staticmethod
    def _row_to_folder(row: sqlite3.Row) -> GameFolder:
        return GameFolder(
            id=row["id"],
            name=row["name"] or "",
            color=row["color"] or "#38BDF8",
            description=row["description"] or "",
            sort_order=int(row["sort_order"] or 0),
            created_at=row["created_at"] or "",
        )

    def list_folders(self) -> list[GameFolder]:
        rows = self._conn.execute(
            "SELECT * FROM folders ORDER BY sort_order ASC, name COLLATE NOCASE ASC"
        ).fetchall()
        return [self._row_to_folder(r) for r in rows]

    def get_folder(self, folder_id: int) -> Optional[GameFolder]:
        row = self._conn.execute("SELECT * FROM folders WHERE id=?", (folder_id,)).fetchone()
        return self._row_to_folder(row) if row else None

    def get_folder_by_name(self, name: str) -> Optional[GameFolder]:
        clean = (name or "").strip()
        if not clean:
            return None
        row = self._conn.execute(
            "SELECT * FROM folders WHERE lower(name)=lower(?) LIMIT 1", (clean,)
        ).fetchone()
        return self._row_to_folder(row) if row else None

    def add_folder(self, folder: GameFolder) -> GameFolder:
        name = (folder.name or "").strip()
        if not name:
            raise ValueError("Tên thư mục không được để trống.")
        if self.get_folder_by_name(name):
            raise ValueError("Tên thư mục đã tồn tại.")
        folder.name = name
        if not folder.created_at:
            folder.created_at = now_iso()
        if int(folder.sort_order or 0) == 0:
            row_mx = self._conn.execute("SELECT COALESCE(MAX(sort_order), 0) AS mx FROM folders").fetchone()
            mx = int(row_mx["mx"] or 0) if row_mx else 0
            if mx > 0:
                folder.sort_order = mx + 1
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO folders (name, color, description, sort_order, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    folder.name,
                    folder.color or "#38BDF8",
                    (folder.description or "").strip(),
                    int(folder.sort_order or 0),
                    folder.created_at,
                ),
            )
            folder.id = cur.lastrowid
        return folder

    def update_folder(self, folder: GameFolder) -> GameFolder:
        if folder.id is None:
            raise ValueError("Folder id is required for update")
        name = (folder.name or "").strip()
        if not name:
            raise ValueError("Tên thư mục không được để trống.")
        dup = self._conn.execute(
            "SELECT id FROM folders WHERE lower(name)=lower(?) AND id<>? LIMIT 1",
            (name, folder.id),
        ).fetchone()
        if dup:
            raise ValueError("Tên thư mục đã tồn tại.")
        folder.name = name
        with self._conn:
            self._conn.execute(
                """
                UPDATE folders SET name=?, color=?, description=?, sort_order=?
                WHERE id=?
                """,
                (
                    folder.name,
                    folder.color or "#38BDF8",
                    (folder.description or "").strip(),
                    int(folder.sort_order or 0),
                    folder.id,
                ),
            )
        return folder

    def delete_folder(self, folder_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM folders WHERE id=?", (folder_id,))

    def reorder_folders(self, folder_ids: list[int]) -> None:
        unique_ids = list(dict.fromkeys(int(fid) for fid in folder_ids if fid is not None))
        with self._conn:
            for idx, fid in enumerate(unique_ids):
                self._conn.execute("UPDATE folders SET sort_order=? WHERE id=?", (idx, fid))

    # ---------- Bulk Operations (Multi-Select) ----------
    def bulk_update_status(self, game_ids: list[int], status: str) -> int:
        unique_ids = list(dict.fromkeys(int(gid) for gid in game_ids if gid is not None))
        if not unique_ids:
            return 0
        ts = now_iso()
        with self._conn:
            self._conn.executemany(
                "UPDATE games SET completion_status=?, updated_at=? WHERE id=?",
                [(status or "none", ts, gid) for gid in unique_ids],
            )
        return len(unique_ids)

    def bulk_set_hidden(self, game_ids: list[int], hidden: bool) -> int:
        unique_ids = list(dict.fromkeys(int(gid) for gid in game_ids if gid is not None))
        if not unique_ids:
            return 0
        ts = now_iso()
        val = 1 if hidden else 0
        with self._conn:
            self._conn.executemany(
                "UPDATE games SET is_hidden=?, updated_at=? WHERE id=?",
                [(val, ts, gid) for gid in unique_ids],
            )
        return len(unique_ids)

    def bulk_add_to_folder(self, game_ids: list[int], folder_id: int) -> int:
        unique_ids = list(dict.fromkeys(int(gid) for gid in game_ids if gid is not None))
        if not unique_ids:
            return 0
        ts = now_iso()
        with self._conn:
            self._conn.executemany(
                "INSERT OR IGNORE INTO game_folders (game_id, folder_id, added_at) VALUES (?, ?, ?)",
                [(gid, int(folder_id), ts) for gid in unique_ids],
            )
        return len(unique_ids)

    def bulk_remove_from_folder(self, game_ids: list[int], folder_id: int) -> int:
        unique_ids = list(dict.fromkeys(int(gid) for gid in game_ids if gid is not None))
        if not unique_ids:
            return 0
        with self._conn:
            self._conn.executemany(
                "DELETE FROM game_folders WHERE game_id=? AND folder_id=?",
                [(gid, int(folder_id)) for gid in unique_ids],
            )
        return len(unique_ids)

    # ---------- Playtime Analytics & History ----------
    def get_playtime_summary(self) -> dict[str, int]:
        g_row = self._conn.execute(
            """
            SELECT
                COUNT(*) AS total_games,
                SUM(CASE WHEN total_playtime_seconds > 0 OR play_count > 0 THEN 1 ELSE 0 END) AS played_games,
                COALESCE(SUM(total_playtime_seconds), 0) AS total_seconds,
                COALESCE(SUM(play_count), 0) AS total_launches
            FROM games
            WHERE is_hidden = 0
            """
        ).fetchone()
        s_row = self._conn.execute(
            """
            SELECT
                COUNT(*) AS total_sessions,
                COALESCE(AVG(duration_seconds), 0) AS avg_seconds,
                COALESCE(MAX(duration_seconds), 0) AS max_seconds
            FROM play_sessions
            """
        ).fetchone()
        return {
            "total_seconds": int(g_row["total_seconds"] or 0) if g_row else 0,
            "total_sessions": int(s_row["total_sessions"] or 0) if s_row else 0,
            "total_launches": int(g_row["total_launches"] or 0) if g_row else 0,
            "played_games_count": int(g_row["played_games"] or 0) if g_row else 0,
            "total_games_count": int(g_row["total_games"] or 0) if g_row else 0,
            "avg_session_seconds": int(round(float(s_row["avg_seconds"] or 0))) if s_row else 0,
            "longest_session_seconds": int(s_row["max_seconds"] or 0) if s_row else 0,
        }

    def get_daily_playtime(self, days: int = 14) -> list[tuple[str, int]]:
        days = max(1, int(days))
        today = date.today()
        start_day = today - timedelta(days=days - 1)
        start_iso = start_day.isoformat()
        rows = self._conn.execute(
            """
            SELECT substr(started_at, 1, 10) AS day_key, COALESCE(SUM(duration_seconds), 0) AS total_sec
            FROM play_sessions
            WHERE substr(started_at, 1, 10) >= ?
            GROUP BY day_key
            ORDER BY day_key ASC
            """,
            (start_iso,),
        ).fetchall()
        by_day = {str(r["day_key"]): int(r["total_sec"] or 0) for r in rows}
        out: list[tuple[str, int]] = []
        for offset in range(days):
            d_str = (start_day + timedelta(days=offset)).isoformat()
            out.append((d_str, by_day.get(d_str, 0)))
        return out

    def get_top_games_by_playtime(self, limit: int = 8) -> list[Game]:
        rows = self._conn.execute(
            """
            SELECT * FROM games
            WHERE is_hidden = 0 AND (total_playtime_seconds > 0 OR play_count > 0)
            ORDER BY total_playtime_seconds DESC, play_count DESC, title COLLATE NOCASE ASC
            LIMIT ?
            """,
            (int(max(1, limit)),),
        ).fetchall()
        return [self._row_to_game(r) for r in rows]

    def get_platform_playtime_breakdown(self) -> list[tuple[str, int, int]]:
        rows = self._conn.execute(
            """
            SELECT platform, COALESCE(SUM(total_playtime_seconds), 0) AS total_sec, COUNT(*) AS game_cnt
            FROM games
            WHERE is_hidden = 0
            GROUP BY platform
            ORDER BY total_sec DESC, game_cnt DESC, platform ASC
            """
        ).fetchall()
        return [(str(r["platform"] or "pc"), int(r["total_sec"] or 0), int(r["game_cnt"] or 0)) for r in rows]

    def get_recent_play_history(self, limit: int = 40) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT
                s.id AS session_id,
                s.game_id,
                g.title,
                g.platform,
                s.started_at,
                s.ended_at,
                s.duration_seconds
            FROM play_sessions s
            JOIN games g ON g.id = s.game_id
            ORDER BY s.started_at DESC, s.id DESC
            LIMIT ?
            """,
            (int(max(1, limit)),),
        ).fetchall()
        return [
            {
                "session_id": int(r["session_id"]),
                "game_id": int(r["game_id"]),
                "title": str(r["title"] or ""),
                "platform": str(r["platform"] or "pc"),
                "started_at": str(r["started_at"] or ""),
                "ended_at": str(r["ended_at"] or ""),
                "duration_seconds": int(r["duration_seconds"] or 0),
            }
            for r in rows
        ]

    def list_all_play_sessions(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT
                s.id,
                s.game_id,
                s.started_at,
                s.ended_at,
                s.duration_seconds,
                g.title,
                g.platform,
                g.external_id
            FROM play_sessions s
            JOIN games g ON g.id = s.game_id
            ORDER BY s.started_at DESC, s.id DESC
            LIMIT ?
            """,
            (int(max(1, limit)),),
        ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "game_id": int(r["game_id"]),
                "started_at": str(r["started_at"] or ""),
                "ended_at": str(r["ended_at"] or ""),
                "duration_seconds": int(r["duration_seconds"] or 0),
                "title": str(r["title"] or ""),
                "platform": str(r["platform"] or "pc"),
                "external_id": str(r["external_id"] or ""),
            }
            for r in rows
        ]

    def import_play_session_if_missing(
        self, game_id: int, started_at: str, ended_at: str, duration_seconds: int
    ) -> bool:
        norm_start = str(started_at or "").strip()[:19]
        if not norm_start:
            return False
        existing = self._conn.execute(
            "SELECT 1 FROM play_sessions WHERE game_id=? AND substr(started_at, 1, 19)=? LIMIT 1",
            (int(game_id), norm_start),
        ).fetchone()
        if existing:
            return False
        norm_end = str(ended_at or "").strip()[:19] or norm_start
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO play_sessions (game_id, started_at, ended_at, duration_seconds)
                VALUES (?, ?, ?, ?)
                """,
                (int(game_id), norm_start, norm_end, max(0, int(duration_seconds or 0))),
            )
        return True

    def delete_play_session(self, session_id: int) -> bool:
        row = self._conn.execute(
            "SELECT game_id, duration_seconds FROM play_sessions WHERE id=?", (session_id,)
        ).fetchone()
        if not row:
            return False
        gid = int(row["game_id"])
        dur = max(0, int(row["duration_seconds"] or 0))
        with self._conn:
            self._conn.execute("DELETE FROM play_sessions WHERE id=?", (session_id,))
            self._conn.execute(
                """
                UPDATE games SET
                    total_playtime_seconds = MAX(0, total_playtime_seconds - ?),
                    play_count = MAX(0, play_count - 1),
                    updated_at = ?
                WHERE id = ?
                """,
                (dur, now_iso(), gid),
            )
        return True

    def add_game_to_folder(self, game_id: int, folder_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO game_folders (game_id, folder_id, added_at) VALUES (?, ?, ?)",
                (game_id, folder_id, now_iso()),
            )

    def remove_game_from_folder(self, game_id: int, folder_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "DELETE FROM game_folders WHERE game_id=? AND folder_id=?",
                (game_id, folder_id),
            )

    def set_folder_games(self, folder_id: int, game_ids: list[int]) -> None:
        unique_ids = list(dict.fromkeys(int(gid) for gid in game_ids if gid is not None))
        ts = now_iso()
        with self._conn:
            self._conn.execute("DELETE FROM game_folders WHERE folder_id=?", (folder_id,))
            self._conn.executemany(
                "INSERT OR IGNORE INTO game_folders (game_id, folder_id, added_at) VALUES (?, ?, ?)",
                [(gid, folder_id, ts) for gid in unique_ids],
            )

    def set_game_folders(self, game_id: int, folder_ids: list[int]) -> None:
        unique_ids = list(dict.fromkeys(int(fid) for fid in folder_ids if fid is not None))
        ts = now_iso()
        with self._conn:
            self._conn.execute("DELETE FROM game_folders WHERE game_id=?", (game_id,))
            self._conn.executemany(
                "INSERT OR IGNORE INTO game_folders (game_id, folder_id, added_at) VALUES (?, ?, ?)",
                [(game_id, fid, ts) for fid in unique_ids],
            )

    def get_folder_game_ids(self, folder_id: int) -> set[int]:
        rows = self._conn.execute(
            "SELECT game_id FROM game_folders WHERE folder_id=?", (folder_id,)
        ).fetchall()
        return {int(r["game_id"]) for r in rows}

    def get_game_folder_ids(self, game_id: int) -> list[int]:
        rows = self._conn.execute(
            """
            SELECT gf.folder_id FROM game_folders gf
            JOIN folders f ON f.id = gf.folder_id
            WHERE gf.game_id=?
            ORDER BY f.sort_order ASC, f.name COLLATE NOCASE ASC
            """,
            (game_id,),
        ).fetchall()
        return [int(r["folder_id"]) for r in rows]

    def get_all_game_folder_map(self) -> dict[int, set[int]]:
        mapping: dict[int, set[int]] = {}
        rows = self._conn.execute("SELECT folder_id, game_id FROM game_folders").fetchall()
        for r in rows:
            mapping.setdefault(int(r["folder_id"]), set()).add(int(r["game_id"]))
        return mapping

    def get_folder_counts(self, include_hidden: bool = False) -> dict[int, int]:
        if include_hidden:
            rows = self._conn.execute(
                """
                SELECT f.id, COUNT(gf.game_id) AS cnt
                FROM folders f
                LEFT JOIN game_folders gf ON gf.folder_id = f.id
                GROUP BY f.id
                """
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT f.id, COUNT(g.id) AS cnt
                FROM folders f
                LEFT JOIN game_folders gf ON gf.folder_id = f.id
                LEFT JOIN games g ON g.id = gf.game_id AND g.is_hidden = 0
                GROUP BY f.id
                """
            ).fetchall()
        return {int(r["id"]): int(r["cnt"]) for r in rows}

    # ---------- Session Telemetry & Smart Recommendations ----------
    def record_session_telemetry(
        self,
        game_id: int,
        started_at: str,
        duration_seconds: int,
        avg_cpu: float = 0.0,
        peak_cpu: float = 0.0,
        peak_ram_pct: float = 0.0,
        battery_start: Optional[int] = None,
        battery_end: Optional[int] = None,
        battery_drain: Optional[int] = None,
    ) -> int:
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO session_telemetry
                    (game_id, started_at, duration_seconds, avg_cpu, peak_cpu, peak_ram_pct,
                     battery_start, battery_end, battery_drain)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(game_id),
                    str(started_at or now_iso()),
                    max(0, int(duration_seconds or 0)),
                    round(float(avg_cpu or 0.0), 1),
                    round(float(peak_cpu or 0.0), 1),
                    round(float(peak_ram_pct or 0.0), 1),
                    None if battery_start is None else int(battery_start),
                    None if battery_end is None else int(battery_end),
                    None if battery_drain is None else int(battery_drain),
                ),
            )
            return int(cur.lastrowid or 0)

    def get_game_telemetry_summary(self, limit: int = 8) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT g.id AS game_id, g.title, g.platform,
                   COUNT(t.id) AS sample_sessions,
                   ROUND(AVG(t.avg_cpu), 1) AS avg_cpu,
                   ROUND(MAX(t.peak_cpu), 1) AS peak_cpu,
                   ROUND(MAX(t.peak_ram_pct), 1) AS peak_ram_pct,
                   ROUND(AVG(t.battery_drain), 1) AS avg_battery_drain
            FROM session_telemetry t
            JOIN games g ON g.id = t.game_id
            GROUP BY g.id
            ORDER BY MAX(t.started_at) DESC
            LIMIT ?
            """,
            (max(1, int(limit)),),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_average_session_seconds_by_game(self) -> dict[int, int]:
        rows = self._conn.execute(
            "SELECT game_id, AVG(duration_seconds) AS avg_sec FROM play_sessions GROUP BY game_id"
        ).fetchall()
        return {int(r["game_id"]): int(round(r["avg_sec"] or 0)) for r in rows}
