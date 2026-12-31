import os
import sys
from pathlib import Path

IS_FROZEN = bool(getattr(sys, "frozen", False))

if IS_FROZEN:
    APP_ROOT = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_ROOT))
    IS_PORTABLE = (APP_ROOT / "portable.flag").is_file()
else:
    APP_ROOT = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = APP_ROOT
    IS_PORTABLE = False


def get_data_dir() -> Path:
    env_dir = os.environ.get("NEXUS_DATA_DIR")
    if env_dir:
        return Path(env_dir)
    if IS_FROZEN and not IS_PORTABLE:
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app) / "NexusGameLauncher" / "data"
    return APP_ROOT / "data"


DATA_DIR = get_data_dir()
DB_PATH = DATA_DIR / "library.db"
COVERS_DIR = DATA_DIR / "covers"
HEROES_DIR = DATA_DIR / "heroes"
ICONS_DIR = DATA_DIR / "icons"
AVATARS_DIR = DATA_DIR / "avatars"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
ASSETS_DIR = DATA_DIR / "assets"
LOGS_DIR = DATA_DIR / "logs"

SUPABASE_DEFAULT_URL = os.environ.get(
    "NEXUS_SUPABASE_URL", "https://squiwejpnrmbdjnjmepa.supabase.co"
).strip()
SUPABASE_DEFAULT_PUBLISHABLE_KEY = os.environ.get(
    "NEXUS_SUPABASE_KEY", "sb_publishable_cQi4Ymrad0SD1o_pt9DkrA_w_ExSiar"
).strip()
ACCOUNT_AVATAR_COLORS = [
    "#38BDF8",
    "#818CF8",
    "#A78BFA",
    "#F43F5E",
    "#F59E0B",
    "#10B981",
    "#EC4899",
    "#06B6D4",
]

AVATAR_FRAMES = [
    {"key": "none", "label": "Không khung", "colors": []},
    {"key": "neon_cyan", "label": "Neon Cyan", "colors": ["#38BDF8", "#0EA5E9"]},
    {"key": "cyber_gradient", "label": "Cyber Gradient", "colors": ["#38BDF8", "#8B5CF6"]},
    {"key": "gold_pro", "label": "Gold Pro", "colors": ["#FDE047", "#F59E0B"]},
    {"key": "crimson_fire", "label": "Crimson Fire", "colors": ["#F43F5E", "#FB923C"]},
    {"key": "emerald_pulse", "label": "Emerald Pulse", "colors": ["#34D399", "#059669"]},
    {"key": "rainbow_prism", "label": "Rainbow Prism", "colors": ["#38BDF8", "#A78BFA", "#EC4899", "#F59E0B", "#34D399"]},
]

AVATAR_PRESETS = [
    ("", "Chữ cái đầu"),
    ("controller", "Tay cầm"),
    ("crown", "Vương miện"),
    ("bolt", "Tia sét"),
    ("star", "Ngôi sao"),
    ("shield", "Khiên"),
    ("flame", "Ngọn lửa"),
    ("sword", "Thanh kiếm"),
    ("diamond", "Kim cương"),
    ("cat", "Mèo"),
    ("rocket", "Tên lửa"),
    ("headset", "Tai nghe"),
]

PRESENCE_MODES = {
    "online": {
        "label": "Trực tuyến",
        "color": "#22C55E",
        "desc": "Hiển thị đang online và game đang chơi (nếu bật).",
    },
    "away": {
        "label": "Tạm vắng",
        "color": "#F59E0B",
        "desc": "Cho bạn bè biết bạn tạm rời bàn phím.",
    },
    "busy": {
        "label": "Đang bận",
        "color": "#EF4444",
        "desc": "Tự tắt thông báo chat để tập trung chơi game.",
    },
    "invisible": {
        "label": "Ẩn trạng thái",
        "color": "#64748B",
        "desc": "Hoàn toàn Offline với bạn bè & API (vẫn chat được).",
    },
}

OAUTH_CALLBACK_PREFERRED_PORT = 54391

PLATFORMS = {
    "steam": {
        "label": "Steam",
        "short_label": "STEAM",
        "color": "#38BDF8",
        "bg_tint": "#0C2A3E",
    },
    "epic": {
        "label": "Epic Games",
        "short_label": "EPIC",
        "color": "#E2E8F0",
        "bg_tint": "#262B36",
    },
    "riot": {
        "label": "Riot Games",
        "short_label": "RIOT",
        "color": "#F43F5E",
        "bg_tint": "#3B1220",
    },
    "hoyoplay": {
        "label": "HoYoPlay",
        "short_label": "HOYO",
        "color": "#A78BFA",
        "bg_tint": "#261B45",
    },
    "xbox": {
        "label": "Xbox / MS Store",
        "short_label": "XBOX",
        "color": "#22C55E",
        "bg_tint": "#0E2F1E",
    },
    "gog": {
        "label": "GOG Galaxy",
        "short_label": "GOG",
        "color": "#C084FC",
        "bg_tint": "#2C1840",
    },
    "ubisoft": {
        "label": "Ubisoft Connect",
        "short_label": "UBI",
        "color": "#60A5FA",
        "bg_tint": "#142644",
    },
    "ea": {
        "label": "EA App",
        "short_label": "EA",
        "color": "#FB923C",
        "bg_tint": "#3C200E",
    },
    "battlenet": {
        "label": "Battle.net",
        "short_label": "B.NET",
        "color": "#0EA5E9",
        "bg_tint": "#0B293D",
    },
    "pc": {
        "label": "PC / Thủ công",
        "short_label": "PC",
        "color": "#94A3B8",
        "bg_tint": "#1E293B",
    },
}

DEFAULT_TAGS = [
    "Hành động",
    "FPS",
    "MOBA",
    "RPG",
    "Thế giới mở",
    "Chiến thuật",
    "Indie",
    "Co-op",
    "Offline",
    "Thể thao",
    "Kinh dị",
    "Mô phỏng",
]

FOLDER_COLORS = [
    ("#38BDF8", "Xanh Cyan"),
    ("#818CF8", "Tím Indigo"),
    ("#A78BFA", "Tím Violet"),
    ("#F43F5E", "Đỏ Crimson"),
    ("#F59E0B", "Vàng Hổ Phách"),
    ("#10B981", "Xanh Ngọc"),
    ("#22C55E", "Xanh Lá"),
    ("#EC4899", "Hồng Neon"),
    ("#F97316", "Cam Gaming"),
    ("#94A3B8", "Xám Bạc"),
]

LAUNCHER_CATEGORIES = {
    "store": "Cửa hàng Game",
    "client": "Client Game",
    "emulator": "Giả lập",
    "utility": "Tiện ích Gaming",
}

LAUNCHER_ACCENT_PRESETS = [
    "#38BDF8",
    "#8B5CF6",
    "#10B981",
    "#F43F5E",
    "#F59E0B",
    "#FB923C",
    "#22C55E",
    "#E2E8F0",
]

COMPLETION_STATUSES = {
    "none": {"label": "Chưa phân loại", "color": "#64748B"},
    "playing": {"label": "Đang cày", "color": "#38BDF8"},
    "daily": {"label": "Chơi hàng ngày", "color": "#A78BFA"},
    "completed": {"label": "Đã phá đảo", "color": "#10B981"},
    "backlog": {"label": "Để dành", "color": "#F59E0B"},
    "paused": {"label": "Tạm dừng", "color": "#94A3B8"},
}

CPU_PRIORITY_OPTIONS = [
    ("normal", "Mặc định (Normal)"),
    ("above_normal", "Ưu tiên cao hơn (Above Normal)"),
    ("high", "Tối đa (High)"),
]

DEFAULT_SETTINGS = {
    "minimize_to_tray_on_launch": True,
    "close_to_tray": True,
    "start_with_windows": False,
    "auto_scan_on_startup": False,
    "card_size": "medium",
    "view_mode": "grid",
    "sort_by": "recent",
    "theme_name": "cyber_nebula",
    "custom_theme_colors": {},
    "wallpaper_path": "",
    "wallpaper_dim": 72,
    "wallpaper_blur": 8,
    "show_continue_banner": True,
    "show_launcher_dock": True,
    "auto_check_updates": True,
    "global_hotkey": "alt+space",
    "screenshot_hotkey": "alt+shift+s",
    "free_games_radar_enabled": True,
    "epic_free_cache": {},
    "auto_hibernate_while_playing": True,
    "ac_refresh_rate_hz": 0,
    "battery_refresh_rate_hz": 0,
    "game_mode_power_boost": False,
    "game_mode_on_battery": False,
    "game_mode_trim_ram": True,
    "game_mode_throttle_apps": False,
    "game_mode_throttle_list": "chrome.exe, msedge.exe, firefox.exe, wallpaper32.exe, wallpaper64.exe",
    "battery_warning_enabled": True,
    "battery_warning_threshold": 20,
    "ram_warning_enabled": True,
    "ram_warning_threshold": 85,
    "auto_backup_saves": True,
    "gamepad_enabled": True,
    "discord_rpc_enabled": True,
    "cloud_sync_enabled": False,
    "cloud_sync_dir": "",
    "low_ram_mode": False,
    "trim_ram_on_tray": True,
    "pause_hardware_monitor": False,
    "auto_fetch_art_on_startup": True,
    "window_width": 0,
    "window_height": 0,
    "window_maximized": False,
    "sidebar_collapsed": False,
    "last_section_kind": "collection",
    "last_section_value": "all",
    "play_reminder_minutes": 0,
    "account_display_name": "",
    "account_friend_code": "",
    "account_avatar_color": "#38BDF8",
    "account_avatar_path": "",
    "account_avatar_local": "",
    "account_avatar_frame": "none",
    "account_avatar_preset": "",
    "account_google_avatar_url": "",
    "account_bio": "",
    "account_presence_mode": "online",
    "account_custom_status": "",
    "account_show_playing_game": True,
    "account_profile_updated_at": "",
    "account_auto_sync": True,
    "social_notifications_enabled": True,
    "device_id": "",
    "supabase_sync_hash": "",
    "supabase_auth_provider": "email",
    "cloud_tombstones": {"games": [], "folders": [], "launchers": []},
    "supabase_email": "",
    "supabase_user_id": "",
    "supabase_access_token": "",
    "supabase_refresh_token": "",
    "supabase_expires_at": 0,
    "supabase_last_sync": "",
}

CARD_SIZES = {
    "small": (154, 232),
    "medium": (184, 276),
    "large": (218, 324),
}


def ensure_directories() -> None:
    for d in (DATA_DIR, COVERS_DIR, HEROES_DIR, ICONS_DIR, AVATARS_DIR, SCREENSHOTS_DIR, ASSETS_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def get_platform_info(platform_key: str) -> dict:
    return PLATFORMS.get(platform_key, PLATFORMS["pc"])
