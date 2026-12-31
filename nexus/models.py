from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass(slots=True)
class Game:
    id: Optional[int] = None
    title: str = ""
    sort_title: str = ""
    platform: str = "pc"
    external_id: str = ""
    launch_type: str = "exe"  # exe | uri | uwp | lnk
    executable_path: str = ""
    launch_args: str = ""
    working_dir: str = ""
    install_dir: str = ""
    cover_path: str = ""
    hero_path: str = ""
    icon_path: str = ""
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    rating: int = 0
    is_favorite: bool = False
    is_hidden: bool = False
    play_count: int = 0
    total_playtime_seconds: int = 0
    last_played_at: Optional[str] = None
    completion_status: str = "none"  # none | playing | daily | completed | backlog | paused
    cpu_priority: str = "normal"     # normal | above_normal | high
    companion_apps: list[dict] = field(default_factory=list)  # [{"name": str, "path": str, "args": str, "auto_close": bool}]
    save_dir: str = ""
    screenshots_dir: str = ""
    is_pinned: bool = False
    install_size_bytes: int = 0
    added_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)


@dataclass(slots=True)
class DiscoveredGame:
    title: str
    platform: str = "pc"
    external_id: str = ""
    launch_type: str = "exe"
    executable_path: str = ""
    launch_args: str = ""
    working_dir: str = ""
    install_dir: str = ""
    cover_path: str = ""
    hero_path: str = ""
    icon_path: str = ""
    already_exists: bool = False


@dataclass(slots=True)
class PlaySession:
    id: Optional[int] = None
    game_id: int = 0
    started_at: str = ""
    ended_at: str = ""
    duration_seconds: int = 0


@dataclass(slots=True)
class GameFolder:
    id: Optional[int] = None
    name: str = ""
    color: str = "#38BDF8"
    description: str = ""
    sort_order: int = 0
    created_at: str = field(default_factory=now_iso)


@dataclass(slots=True)
class FilterState:
    collection: str = "all"  # all | recent | favorites | running | hidden | launchers
    platform: Optional[str] = None
    tag: Optional[str] = None
    folder_id: Optional[int] = None
    status_filter: Optional[str] = None
    min_rating: int = 0
    unassigned_only: bool = False
    query: str = ""
    sort_by: str = "recent"  # recent | title_asc | title_desc | playtime | rating | added


@dataclass(slots=True)
class SystemStats:
    cpu_percent: float = 0.0
    ram_percent: float = 0.0
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    battery_percent: Optional[int] = None
    battery_plugged: Optional[bool] = None
    app_ram_mb: float = 0.0


@dataclass(slots=True)
class GameLauncherApp:
    id: Optional[int] = None
    name: str = ""
    category: str = "store"  # store | client | emulator | utility
    launch_type: str = "exe"  # exe | lnk | uri | uwp
    executable_path: str = ""
    launch_args: str = ""
    working_dir: str = ""
    icon_path: str = ""
    accent_color: str = "#38BDF8"
    is_pinned: bool = True
    launch_count: int = 0
    last_launched_at: Optional[str] = None
    added_at: str = field(default_factory=now_iso)


@dataclass(slots=True)
class DiscoveredLauncher:
    name: str
    category: str = "store"
    launch_type: str = "exe"
    executable_path: str = ""
    launch_args: str = ""
    working_dir: str = ""
    icon_path: str = ""
    accent_color: str = "#38BDF8"
    is_pinned: bool = True
    already_exists: bool = False
