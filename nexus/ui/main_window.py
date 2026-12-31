import os
import re
import shlex
import subprocess
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Optional

import psutil
from PyQt5.QtCore import QEvent, QPoint, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QCursor, QDragEnterEvent, QDropEvent, QIcon, QImage, QKeySequence, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QShortcut,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, APP_VERSION
from ..config import (
    APP_ROOT,
    COMPLETION_STATUSES,
    COVERS_DIR,
    HEROES_DIR,
    ICONS_DIR,
    IS_FROZEN,
    SCREENSHOTS_DIR,
    get_platform_info,
)
from ..database import GameDatabase
from ..discord_rpc import DiscordRPCClient
from ..game_mode import GameModeController, get_process_memory_mb, parse_exe_name_list, trim_process_memory
from ..gamepad import XInputGamepadController
from ..hotkey import GlobalHotkeyManager
from ..icon_extractor import cache_image_copy, extract_exe_icon, has_image_file
from ..launcher import GameLauncher
from ..models import FilterState, Game, GameFolder, GameLauncherApp
from ..monitor import SystemMonitor
from ..pixmap_cache import get_pixmap_cache
from ..utils import (
    clean_game_title,
    normalize_search_text,
    open_folder_in_explorer,
    parse_url_shortcut,
    resolve_lnk_batch,
)
from .theme import (
    CUSTOM_THEME_KEY,
    get_current_theme,
    get_current_theme_name,
    get_stylesheet,
    set_current_theme,
    set_custom_theme_colors,
)
from .tray import TrayController
from .widgets.continue_banner import ContinuePlayingBanner
from .widgets.detail_panel import DetailPanel
from .widgets.empty_state import EmptyStateWidget
from .widgets.launcher_dock import LauncherDock
from .widgets.sidebar import Sidebar
from .widgets.topbar import TopBar
from .widgets.virtual_game_grid import VirtualGameGridView


class _AutoArtWorker(QThread):
    item_updated = pyqtSignal(int, str, str)  # game_id, cover_path, hero_path
    progress = pyqtSignal(int, int, str)      # done, total, title
    finished_all = pyqtSignal(int, int)       # updated, total

    def __init__(self, games: list[Game], db: Optional[GameDatabase] = None):
        super().__init__()
        self._games = games
        self._db = db

    def run(self):
        from ..artwork_fetcher import download_artwork, search_game_artwork, should_auto_fetch_title
        from ..supabase_sync import SupabaseSyncClient, compute_game_key, load_session_from_db

        client = SupabaseSyncClient()
        total = len(self._games)
        updated = 0
        try:
            catalog: dict[str, dict] = {}
            if total > 0:
                keys = [compute_game_key(g) for g in self._games if should_auto_fetch_title(g.title)]
                if keys:
                    catalog = client.lookup_artwork_catalog(keys)
            can_contribute = bool(self._db is not None and load_session_from_db(self._db) is not None)

            for idx, g in enumerate(self._games, start=1):
                if self.isInterruptionRequested():
                    break
                self.progress.emit(idx, total, g.title)
                if not should_auto_fetch_title(g.title):
                    continue
                try:
                    gkey = compute_game_key(g)
                    hit = catalog.get(gkey)
                    cover = ""
                    hero = ""
                    if hit:
                        if hit.get("cover_url"):
                            cover = download_artwork(
                                [hit["cover_url"]], COVERS_DIR, f"auto_{g.id}_cov", (900, 1350), timeout=8.0
                            ) or ""
                        if hit.get("hero_url") and not has_image_file(g.hero_path):
                            hero = download_artwork(
                                [hit["hero_url"]], HEROES_DIR, f"auto_{g.id}_hero", (1920, 700), timeout=8.0
                            ) or ""
                    if not cover:
                        results = search_game_artwork(g.title, timeout=6.0)
                        if not results:
                            if hero:
                                self.item_updated.emit(g.id, "", hero)
                                updated += 1
                            continue
                        first = results[0]
                        cov_urls = list(first.get("cover_urls") or [])
                        hero_urls = list(first.get("hero_urls") or [])
                        cover = download_artwork(
                            cov_urls, COVERS_DIR, f"auto_{g.id}_cov", (900, 1350), timeout=8.0
                        ) or ""
                        if not hero and not has_image_file(g.hero_path):
                            hero = download_artwork(
                                hero_urls, HEROES_DIR, f"auto_{g.id}_hero", (1920, 700), timeout=8.0
                            ) or ""
                        if can_contribute and self._db is not None and not hit and (cov_urls or hero_urls):
                            best_cov = next((u for u in cov_urls if str(u).startswith("https://")), "")
                            best_hero = next((u for u in hero_urls if str(u).startswith("https://")), "")
                            if best_cov or best_hero:
                                client.contribute_artwork_catalog(
                                    self._db, g, best_cov, best_hero, source=str(first.get("source") or "nexus")
                                )
                    if cover or hero:
                        self.item_updated.emit(g.id, cover or "", hero or "")
                        updated += 1
                except Exception:
                    continue
        finally:
            client.close()
        self.finished_all.emit(updated, total)


class _LauncherScanWorker(QThread):
    finished_scan = pyqtSignal(list)

    def run(self):
        try:
            from ..scanners.launchers import scan_installed_launchers

            self.finished_scan.emit(scan_installed_launchers(db=None))
        except Exception:
            self.finished_scan.emit([])


class _UpdateCheckWorker(QThread):
    checked = pyqtSignal(object)  # UpdateCheckResult

    def run(self):
        try:
            from ..updater import check_for_updates

            self.checked.emit(check_for_updates(APP_ROOT, IS_FROZEN, timeout=6.0))
        except Exception:
            pass


class _EpicRadarWorker(QThread):
    fetched = pyqtSignal(list)

    def __init__(self, db: GameDatabase, force: bool = False):
        super().__init__()
        self._db = db
        self._force = force

    def run(self):
        try:
            from ..deals_radar import fetch_epic_free_games

            self.fetched.emit(fetch_epic_free_games(self._db, force=self._force, timeout=6.0))
        except Exception:
            self.fetched.emit([])


class _SaveBackupWorker(QThread):
    finished_msg = pyqtSignal(bool, str)

    def __init__(self, game: Game, cloud_dir: Optional[Path]):
        super().__init__()
        self._game = game
        self._cloud_dir = cloud_dir

    def run(self):
        from ..save_backup import backup_game_save

        ok, msg, _ = backup_game_save(self._game, cloud_sync_dir=self._cloud_dir)
        self.finished_msg.emit(ok, msg)


class _AccountSyncWorker(QThread):
    finished_sync = pyqtSignal(bool, str, dict)

    def __init__(self, db: GameDatabase, force: bool = True):
        super().__init__()
        self._db = db
        self._force = bool(force)

    def run(self):
        client = None
        try:
            from ..supabase_sync import SupabaseSyncClient

            client = SupabaseSyncClient()
            ok, msg, stats = client.sync_library(self._db, app_version=APP_VERSION, force=self._force)
            self.finished_sync.emit(ok, msg, stats if isinstance(stats, dict) else {})
        except Exception as exc:
            self.finished_sync.emit(False, str(exc), {})
        finally:
            if client is not None:
                client.close()


class _PresenceWorker(QThread):
    done = pyqtSignal(bool, str)

    def __init__(
        self,
        db: GameDatabase,
        action: str = "heartbeat",
        presence_mode: str = "",
        custom_status: Optional[str] = None,
        current_game: str = "",
        gamer_level: int = 1,
        top_games: Optional[list[dict]] = None,
        badges: Optional[list[str]] = None,
    ):
        super().__init__()
        self._db = db
        self._action = action
        self._presence_mode = presence_mode
        self._custom_status = custom_status
        self._current_game = current_game
        self._gamer_level = gamer_level
        self._top_games = top_games
        self._badges = badges

    def run(self):
        from ..social_sync import SocialSyncClient

        client = SocialSyncClient()
        try:
            if self._action == "set_status":
                ok, msg = client.set_presence_status(
                    self._db,
                    self._presence_mode,
                    custom_status=self._custom_status,
                    current_game=self._current_game,
                )
                self.done.emit(ok, msg)
            else:
                ok = client.send_heartbeat(
                    self._db,
                    current_game=self._current_game,
                    gamer_level=self._gamer_level,
                    top_games=self._top_games,
                    badges=self._badges,
                )
                self.done.emit(ok, "")
        except Exception as exc:
            self.done.emit(False, str(exc))
        finally:
            client.close()


class _SocialPollWorker(QThread):
    snapshot_ready = pyqtSignal(bool, object)

    def __init__(self, db: GameDatabase):
        super().__init__()
        self._db = db

    def run(self):
        from ..social_sync import SocialSyncClient

        client = SocialSyncClient()
        try:
            ok, _, snap = client.fetch_social_snapshot(self._db)
            if ok:
                client.prune_old_own_messages(self._db, days=90)
            self.snapshot_ready.emit(ok, snap)
        except Exception:
            self.snapshot_ready.emit(False, None)
        finally:
            client.close()


class _WallpaperHost(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._wp_pm: Optional[QPixmap] = None
        self._scaled_pm: Optional[QPixmap] = None
        self._scaled_size: Optional[tuple[int, int]] = None

    def set_wallpaper_pixmap(self, pm: Optional[QPixmap]) -> None:
        self._wp_pm = pm
        self._scaled_pm = None
        self._scaled_size = None
        self.update()

    def paintEvent(self, event):
        if self._wp_pm is not None and not self._wp_pm.isNull():
            sz = (self.width(), self.height())
            if self._scaled_pm is None or self._scaled_size != sz:
                self._scaled_pm = self._wp_pm.scaled(
                    self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
                )
                self._scaled_size = sz
            scaled = self._scaled_pm
            p = QPainter(self)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            p.drawPixmap(x, y, scaled)
        super().paintEvent(event)


class _Toast(QLabel):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, kind: str = "info", duration_ms: int = 3000) -> None:
        theme = get_current_theme()
        colors = {
            "info": (theme["card"], theme["accent"]),
            "success": ("#0D2D22", theme["play"]),
            "error": ("#3A151A", theme["danger"]),
        }
        bg, border = colors.get(kind, colors["info"])
        self.setStyleSheet(
            f"background-color: {bg}; border: 1.5px solid {border}; border-radius: 10px; "
            f"color: #F8FAFC; font-size: 13px; font-weight: 600; padding: 10px 18px;"
        )
        self.setText(text)
        self.adjustSize()
        pw, ph = self.parentWidget().width(), self.parentWidget().height()
        self.move(max(16, (pw - self.width()) // 2), max(16, ph - self.height() - 24))
        self.raise_()
        self.show()
        self._timer.start(duration_ms)


class MainWindow(QMainWindow):
    def __init__(self, db: GameDatabase, app_icon: Optional[QIcon] = None, parent=None):
        super().__init__(parent)
        self.db = db
        self._app_icon = app_icon or QIcon()
        self._force_quit = False
        self._cleaned_up = False
        self._games_cache: list[Game] = []
        self._games_by_id: dict[int, Game] = {}
        self._search_index: dict[int, str] = {}
        self._launchers_cache: list[GameLauncherApp] = []
        self._launchers_by_id: dict[int, GameLauncherApp] = {}
        self._folders_cache: list[GameFolder] = []
        self._folders_by_id: dict[int, GameFolder] = {}
        self._folder_games_map: dict[int, set[int]] = {}
        self._filtered_games: list[Game] = []
        self._selected_game_id: Optional[int] = None
        self._quick_palette = None
        self._list_view = None
        self._launchers_view = None
        self._launchers_view_dirty = True
        self._stats_view = None
        self._friends_view = None
        self._media_view = None
        self._storage_view = None
        self._big_picture_win = None
        self._cloud_sync = None
        self._epic_radar_worker: Optional[_EpicRadarWorker] = None
        self._epic_free_games: list[dict] = []
        self._radar_dismissed = False
        self._last_friends_count = 0
        self._last_online_friends_count = 0
        self._last_online_friend_games: set[str] = set()
        self._memory_hibernated = False
        self._low_ram_mode = bool(self.db.get_setting("low_ram_mode", False))
        self._reminded_milestones: dict[int, int] = {}
        self._start_maximized = bool(self.db.get_setting("window_maximized", False))
        self._art_worker: Optional[_AutoArtWorker] = None
        self._save_backup_worker: Optional[_SaveBackupWorker] = None
        self._supabase_sync_worker: Optional[_AccountSyncWorker] = None
        self._launcher_scan_worker: Optional[_LauncherScanWorker] = None
        self._update_check_worker: Optional[_UpdateCheckWorker] = None
        self._presence_worker: Optional[_PresenceWorker] = None
        self._social_poll_worker: Optional[_SocialPollWorker] = None
        self._last_unread_total = 0
        self._last_req_total = 0
        self._social_baseline_ready = False
        self._update_result = None
        self._stats_days = 14

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._flush_search_filter)
        self._pending_query = ""

        self._cloud_sync_timer = QTimer(self)
        self._cloud_sync_timer.setSingleShot(True)
        self._cloud_sync_timer.setInterval(8000)
        self._cloud_sync_timer.timeout.connect(self._flush_cloud_sync)

        self._view_mode = str(self.db.get_setting("view_mode", "grid"))
        self._card_size = str(self.db.get_setting("card_size", "medium"))
        set_custom_theme_colors(self.db.get_setting("custom_theme_colors", {}))
        self._theme_name = str(self.db.get_setting("theme_name", get_current_theme_name()))
        set_current_theme(self._theme_name)
        self._filter = FilterState(sort_by=str(self.db.get_setting("sort_by", "recent")))

        self.setWindowTitle(APP_NAME)
        if not self._app_icon.isNull():
            self.setWindowIcon(self._app_icon)
        self.setMinimumSize(860, 560)
        self._restore_window_geometry()
        self.setAcceptDrops(True)

        # Core services
        self.launcher = GameLauncher(self.db, self)
        self.launcher.game_started.connect(self._on_game_started)
        self.launcher.game_stopped.connect(self._on_game_stopped)
        self.launcher.playtime_tick.connect(self._on_playtime_tick)
        self.launcher.launch_failed.connect(self._on_launch_failed)
        self.launcher.session_telemetry_ready.connect(self._on_session_telemetry_ready)

        self.monitor = SystemMonitor(3000, self)
        self.game_mode = GameModeController()
        self.discord_rpc = DiscordRPCClient()
        self.discord_rpc.set_enabled(
            bool(self.db.get_setting("discord_rpc_enabled", True)) and not self._low_ram_mode
        )
        self.gamepad = XInputGamepadController(self)
        self.gamepad.nav_move.connect(self._on_gamepad_nav)
        self.gamepad.confirm_pressed.connect(self._on_gamepad_confirm)
        self.gamepad.back_pressed.connect(self._on_escape)
        self.gamepad.favorite_pressed.connect(self._on_gamepad_fav)
        self.gamepad.section_step.connect(self._on_gamepad_section_step)

        self.hotkey_mgr = GlobalHotkeyManager(self)
        self.hotkey_mgr.triggered.connect(self._toggle_quick_palette)
        self.hotkey_mgr.screenshot_triggered.connect(self._capture_quick_screenshot)

        # Tray
        self.tray = TrayController(self._app_icon, self)
        self.tray.show_requested.connect(self.show_and_raise)
        self.tray.palette_requested.connect(self._open_quick_palette)
        self.tray.scan_requested.connect(self._open_scanner)
        self.tray.friends_requested.connect(self._open_friends_from_tray)
        self.tray.console_requested.connect(self._open_big_picture)
        self.tray.screenshot_requested.connect(self._capture_quick_screenshot)
        self.tray.update_requested.connect(self._on_tray_update_requested)
        self.tray.launch_game_requested.connect(self._launch_game)
        self.tray.launch_launcher_requested.connect(self._open_launcher_app)
        self.tray.quit_requested.connect(self._quit_app)
        self.tray.show()

        self._build_ui()
        self._bind_shortcuts()
        self._refresh_sidebar_account()

        self.monitor.stats_updated.connect(self.sidebar.update_system_stats)
        self._apply_performance_settings(trim_now=False)

        self._repair_existing_library()
        self.reload_library(schedule_sync=False)
        self._restore_last_section()
        self.sidebar.update_app_ram(get_process_memory_mb())

        if os.environ.get("NEXUS_NO_HOTKEY") != "1":
            self._apply_global_hotkey(str(self.db.get_setting("global_hotkey", "alt+space")), notify=False)
            self._apply_screenshot_hotkey(str(self.db.get_setting("screenshot_hotkey", "alt+shift+s")), notify=False)

        if self.db.get_setting("auto_scan_on_startup", False):
            QTimer.singleShot(450, self._open_scanner)

        self._periodic_update_timer = QTimer(self)
        self._periodic_update_timer.setInterval(4 * 60 * 60 * 1000)  # every 4 hours
        self._periodic_update_timer.timeout.connect(self._check_updates_silently)

        self._social_poll_timer = QTimer(self)
        self._social_poll_timer.timeout.connect(self._on_social_poll_tick)

        self._presence_heartbeat_timer = QTimer(self)
        self._presence_heartbeat_timer.setInterval(38000)
        self._presence_heartbeat_timer.timeout.connect(self._send_presence_heartbeat)

        if os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
            QTimer.singleShot(900, self._auto_fetch_on_startup)
            if self.db.get_setting("auto_check_updates", True):
                QTimer.singleShot(2500, self._check_updates_silently)
                self._periodic_update_timer.start()
            QTimer.singleShot(2200, self._auto_sync_account_on_startup)
            QTimer.singleShot(3200, self._start_social_loops)
            QTimer.singleShot(4200, self._refresh_free_games_radar)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_row = QHBoxLayout(central)
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(0)

        # Sidebar
        self.sidebar = Sidebar()
        self.sidebar.filter_changed.connect(self._on_sidebar_filter)
        self.sidebar.account_clicked.connect(self._open_account_dialog)
        self.sidebar.presence_mode_changed.connect(self._on_quick_presence_change)
        self.sidebar.custom_status_edit_requested.connect(self._open_custom_status_prompt)
        self.sidebar.copy_friend_code_requested.connect(self._copy_own_friend_code)
        self.sidebar.settings_clicked.connect(self._open_settings)
        self.sidebar.update_clicked.connect(lambda: self._open_update_dialog(force_check=True))
        self.sidebar.create_folder_clicked.connect(lambda: self._open_create_folder())
        self.sidebar.manage_folders_clicked.connect(lambda: self._open_folder_manager())
        self.sidebar.edit_folder_requested.connect(self._open_edit_folder)
        self.sidebar.delete_folder_requested.connect(self._delete_folder)
        self.sidebar.move_folder_requested.connect(self._move_folder)
        self.sidebar.game_dropped_on_folder.connect(self._on_game_dropped_on_folder)
        self.sidebar.low_ram_toggled.connect(self._on_low_ram_toggled)
        self.sidebar.trim_ram_clicked.connect(self._manual_trim_ram)
        self.sidebar.shortcuts_clicked.connect(self._open_shortcuts)
        self.sidebar.console_clicked.connect(self._open_big_picture)
        self._sidebar_collapsed = bool(self.db.get_setting("sidebar_collapsed", False))
        if self._sidebar_collapsed:
            self.sidebar.hide()
        main_row.addWidget(self.sidebar)

        # Center column (supports custom blurred/dimmed console wallpaper)
        self._center_host = _WallpaperHost()
        center_col = QVBoxLayout(self._center_host)
        center_col.setContentsMargins(0, 0, 0, 0)
        center_col.setSpacing(0)

        self.topbar = TopBar(self._filter.sort_by, self._theme_name)
        self.topbar.search_changed.connect(self._on_search_changed)
        self.topbar.sort_changed.connect(self._on_sort_changed)
        self.topbar.theme_changed.connect(self.apply_theme)
        self.topbar.customize_theme_requested.connect(self._open_theme_customizer)
        self.topbar.random_clicked.connect(self._open_random_picker)
        self.topbar.scan_clicked.connect(self._open_scanner)
        self.topbar.add_clicked.connect(self._open_add_game)
        self.topbar.update_clicked.connect(lambda: self._open_update_dialog(force_check=False))
        self.topbar.sidebar_toggle_clicked.connect(self._toggle_sidebar)
        center_col.addWidget(self.topbar)

        # Quick Launchers Dock
        self.launcher_dock = LauncherDock()
        self.launcher_dock.launch_requested.connect(self._open_launcher_app)
        self.launcher_dock.add_clicked.connect(self._open_add_launcher)
        self.launcher_dock.manage_clicked.connect(self._open_launchers_hub)
        self.launcher_dock.scan_clicked.connect(self._scan_installed_launchers)
        self.launcher_dock.edit_requested.connect(self._open_edit_launcher)
        self.launcher_dock.unpin_requested.connect(self._toggle_pin_launcher)
        self.launcher_dock.open_folder_requested.connect(self._open_launcher_folder)
        self.launcher_dock.delete_requested.connect(self._delete_launcher)
        center_col.addWidget(self.launcher_dock)

        # Slim Epic Free Games Radar Bar (lazy network fetch, hidden when disabled/low-RAM)
        self._free_radar_bar = QFrame()
        self._free_radar_bar.setStyleSheet(
            "QFrame { background-color: rgba(16,185,129,0.10); border-bottom: 1px solid rgba(16,185,129,0.28); }"
        )
        self._free_radar_lay = QHBoxLayout(self._free_radar_bar)
        self._free_radar_lay.setContentsMargins(18, 5, 14, 5)
        self._free_radar_lay.setSpacing(8)
        self._free_radar_bar.hide()
        center_col.addWidget(self._free_radar_bar)

        # Continue Playing Spotlight Banner (shown on "All Games" when enabled)
        self._banner_wrap = QWidget()
        bw_lay = QVBoxLayout(self._banner_wrap)
        bw_lay.setContentsMargins(18, 10, 18, 0)
        self.continue_banner = ContinuePlayingBanner()
        self.continue_banner.launch_requested.connect(self._launch_game)
        self.continue_banner.detail_requested.connect(self._select_game)
        self.continue_banner.dismissed.connect(self._dismiss_continue_banner)
        bw_lay.addWidget(self.continue_banner)
        self._banner_wrap.hide()
        center_col.addWidget(self._banner_wrap)

        # Games section header bar
        self._sub_bar_widget = QWidget()
        sub_bar = QHBoxLayout(self._sub_bar_widget)
        sub_bar.setContentsMargins(20, 10, 20, 4)
        sub_bar.setSpacing(8)
        self._folder_dot_lbl = QLabel()
        self._folder_dot_lbl.setFixedSize(10, 10)
        self._folder_dot_lbl.hide()
        sub_bar.addWidget(self._folder_dot_lbl)

        self._heading_lbl = QLabel("Tất cả game")
        self._heading_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #F8FAFC;")
        self._count_lbl = QLabel("0 trò chơi")
        self._count_lbl.setStyleSheet("font-size: 12px; color: #7A88A8; font-weight: 600;")
        sub_bar.addWidget(self._heading_lbl)
        sub_bar.addWidget(self._count_lbl)

        self._btn_fetch_missing = QPushButton("Tải ảnh bìa thiếu")
        self._btn_fetch_missing.setObjectName("ChipButton")
        self._btn_fetch_missing.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_fetch_missing.setCursor(Qt.PointingHandCursor)
        self._btn_fetch_missing.setToolTip("Tự động tìm & tải ảnh bìa từ Steam, Wikipedia và App Store")
        self._btn_fetch_missing.clicked.connect(self._fetch_missing_artwork)
        self._btn_fetch_missing.hide()
        sub_bar.addWidget(self._btn_fetch_missing)

        sub_bar.addStretch()

        self._btn_smart_filter = QPushButton("Lọc")
        self._btn_smart_filter.setObjectName("ChipButton")
        self._btn_smart_filter.setCheckable(True)
        self._btn_smart_filter.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_smart_filter.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        self._btn_smart_filter.setCursor(Qt.PointingHandCursor)
        self._btn_smart_filter.setToolTip("Mở bộ lọc nhanh (chưa vào thư mục, trạng thái, đánh giá ≥ 4★)")
        self._btn_smart_filter.toggled.connect(lambda on: self._filter_bar_widget.setVisible(on))
        sub_bar.addWidget(self._btn_smart_filter)

        self._btn_clear_smart_filter = QPushButton("Xóa lọc ×")
        self._btn_clear_smart_filter.setObjectName("GhostButton")
        self._btn_clear_smart_filter.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_clear_smart_filter.setStyleSheet("padding: 4px 8px; font-size: 11px; color: #F59E0B;")
        self._btn_clear_smart_filter.setCursor(Qt.PointingHandCursor)
        self._btn_clear_smart_filter.setToolTip("Xóa nhanh toàn bộ bộ lọc đang bật")
        self._btn_clear_smart_filter.clicked.connect(self._clear_smart_filters)
        self._btn_clear_smart_filter.hide()
        sub_bar.addWidget(self._btn_clear_smart_filter)

        self._btn_multi_select = QPushButton("Chọn nhiều")
        self._btn_multi_select.setObjectName("ChipButton")
        self._btn_multi_select.setCheckable(True)
        self._btn_multi_select.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_multi_select.setStyleSheet("padding: 4px 9px; font-size: 11px;")
        self._btn_multi_select.setCursor(Qt.PointingHandCursor)
        self._btn_multi_select.setToolTip("Bật chế độ chọn nhiều game (hoặc giữ Ctrl / Shift + click)")
        self._btn_multi_select.toggled.connect(self._on_multi_mode_toggled)
        sub_bar.addWidget(self._btn_multi_select)

        # Card size segmented control
        self._size_group = QFrame()
        self._size_group.setObjectName("SegmentGroup")
        self._size_group.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        sz_layout = QHBoxLayout(self._size_group)
        sz_layout.setContentsMargins(3, 3, 3, 3)
        sz_layout.setSpacing(2)
        self._sz_btn_group = QButtonGroup(self)
        self._sz_btn_group.setExclusive(True)
        for skey, slbl in (("small", "S"), ("medium", "M"), ("large", "L")):
            b = QPushButton(slbl)
            b.setObjectName("SegmentButton")
            b.setCheckable(True)
            b.setFixedWidth(28)
            b.setChecked(skey == self._card_size)
            b.clicked.connect(lambda checked=False, k=skey: self._on_card_size_changed(k))
            self._sz_btn_group.addButton(b)
            sz_layout.addWidget(b)
        self._size_group.setVisible(self._view_mode != "list")
        sub_bar.addWidget(self._size_group)

        # View mode segmented control
        vm_group = QFrame()
        vm_group.setObjectName("SegmentGroup")
        vm_group.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        vm_layout = QHBoxLayout(vm_group)
        vm_layout.setContentsMargins(3, 3, 3, 3)
        vm_layout.setSpacing(2)
        self._vm_btn_group = QButtonGroup(self)
        self._vm_btn_group.setExclusive(True)
        self._btn_grid = QPushButton("Lưới")
        self._btn_grid.setObjectName("SegmentButton")
        self._btn_grid.setCheckable(True)
        self._btn_list = QPushButton("Danh sách")
        self._btn_list.setObjectName("SegmentButton")
        self._btn_list.setCheckable(True)
        self._vm_btn_group.addButton(self._btn_grid)
        self._vm_btn_group.addButton(self._btn_list)
        vm_layout.addWidget(self._btn_grid)
        vm_layout.addWidget(self._btn_list)
        if self._view_mode == "list":
            self._btn_list.setChecked(True)
        else:
            self._btn_grid.setChecked(True)
        self._btn_grid.clicked.connect(lambda: self._on_view_mode_changed("grid"))
        self._btn_list.clicked.connect(lambda: self._on_view_mode_changed("list"))
        sub_bar.addWidget(vm_group)

        center_col.addWidget(self._sub_bar_widget)

        # Smart quick filter bar (combinable filters)
        self._filter_bar_widget = QWidget()
        fb_lay = QHBoxLayout(self._filter_bar_widget)
        fb_lay.setContentsMargins(20, 2, 20, 6)
        fb_lay.setSpacing(6)
        self._smart_chip_btns: dict[str, QPushButton] = {}
        for fkey, flbl in (
            ("all", "Tất cả"),
            ("unassigned", "Chưa vào thư mục"),
            ("unplayed", "Chưa chơi"),
            ("playing", "Đang cày"),
            ("daily", "Chơi hàng ngày"),
            ("completed", "Đã phá đảo"),
            ("top_rated", "≥ 4★"),
        ):
            cb = QPushButton(flbl)
            cb.setObjectName("ChipButton")
            cb.setCheckable(True)
            cb.setChecked(fkey == "all")
            cb.setStyleSheet("padding: 4px 10px; font-size: 11px;")
            cb.setCursor(Qt.PointingHandCursor)
            cb.clicked.connect(lambda checked=False, k=fkey: self._on_smart_filter_clicked(k))
            fb_lay.addWidget(cb)
            self._smart_chip_btns[fkey] = cb
        fb_lay.addStretch()
        self._filter_bar_widget.hide()
        center_col.addWidget(self._filter_bar_widget)

        # Dedicated slim action row when viewing a custom folder
        self._folder_bar_widget = QWidget()
        f_bar = QHBoxLayout(self._folder_bar_widget)
        f_bar.setContentsMargins(20, 2, 20, 6)
        f_bar.setSpacing(8)

        self._btn_folder_games = QPushButton("+ Thêm / Bớt game")
        self._btn_folder_games.setObjectName("AccentButton")
        self._btn_folder_games.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_folder_games.setStyleSheet("padding: 5px 12px; font-size: 12px; font-weight: 700; border-radius: 9px;")
        self._btn_folder_games.setCursor(Qt.PointingHandCursor)
        self._btn_folder_games.setToolTip("Chọn trò chơi đưa vào hoặc gỡ khỏi thư mục này")
        self._btn_folder_games.clicked.connect(
            lambda: self._filter.folder_id is not None and self._open_edit_folder(self._filter.folder_id)
        )
        self._btn_folder_games.hide()
        f_bar.addWidget(self._btn_folder_games)

        self._btn_folder_edit = QPushButton("Sửa thư mục")
        self._btn_folder_edit.setObjectName("SecondaryButton")
        self._btn_folder_edit.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_folder_edit.setStyleSheet("padding: 5px 11px; font-size: 12px; border-radius: 9px;")
        self._btn_folder_edit.setCursor(Qt.PointingHandCursor)
        self._btn_folder_edit.setToolTip("Đổi tên, màu sắc hoặc mô tả thư mục")
        self._btn_folder_edit.clicked.connect(
            lambda: self._filter.folder_id is not None and self._open_edit_folder(self._filter.folder_id)
        )
        self._btn_folder_edit.hide()
        f_bar.addWidget(self._btn_folder_edit)

        self._btn_folder_delete = QPushButton("Xóa thư mục")
        self._btn_folder_delete.setObjectName("DangerButton")
        self._btn_folder_delete.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_folder_delete.setStyleSheet("padding: 5px 11px; font-size: 12px; border-radius: 9px;")
        self._btn_folder_delete.setCursor(Qt.PointingHandCursor)
        self._btn_folder_delete.setToolTip("Xóa thư mục này (không xóa game gốc)")
        self._btn_folder_delete.clicked.connect(
            lambda: self._filter.folder_id is not None and self._delete_folder(self._filter.folder_id)
        )
        self._btn_folder_delete.hide()
        f_bar.addWidget(self._btn_folder_delete)

        self._folder_desc_lbl = QLabel("")
        self._folder_desc_lbl.setStyleSheet("font-size: 12px; color: #7A88A8; padding-left: 6px;")
        f_bar.addWidget(self._folder_desc_lbl, 1)
        f_bar.addStretch()
        self._folder_bar_widget.hide()
        center_col.addWidget(self._folder_bar_widget)

        # Multi-select bulk actions bar (shown when multi-select mode or selection is active)
        self._bulk_bar_widget = QFrame()
        self._bulk_bar_widget.setObjectName("MonitorCard")
        bulk_lay = QHBoxLayout(self._bulk_bar_widget)
        bulk_lay.setContentsMargins(16, 7, 16, 7)
        bulk_lay.setSpacing(8)
        self._bulk_count_lbl = QLabel("Đã chọn 0 trò chơi")
        self._bulk_count_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        bulk_lay.addWidget(self._bulk_count_lbl)

        b_sel_all = QPushButton("Chọn tất cả")
        b_sel_all.setObjectName("ChipButton")
        b_sel_all.setCursor(Qt.PointingHandCursor)
        b_sel_all.clicked.connect(lambda: self.grid_view.select_all_visible())
        bulk_lay.addWidget(b_sel_all)

        b_bulk_fld = QPushButton("+ Thư mục")
        b_bulk_fld.setObjectName("AccentButton")
        b_bulk_fld.setStyleSheet("padding: 4px 10px; font-size: 11px; font-weight: 700;")
        b_bulk_fld.setCursor(Qt.PointingHandCursor)
        b_bulk_fld.clicked.connect(lambda: self._bulk_folder_menu(b_bulk_fld))
        bulk_lay.addWidget(b_bulk_fld)

        b_bulk_status = QPushButton("Đổi trạng thái")
        b_bulk_status.setObjectName("SecondaryButton")
        b_bulk_status.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        b_bulk_status.setCursor(Qt.PointingHandCursor)
        b_bulk_status.clicked.connect(lambda: self._bulk_status_menu(b_bulk_status))
        bulk_lay.addWidget(b_bulk_status)

        b_bulk_hide = QPushButton("Ẩn game")
        b_bulk_hide.setObjectName("SecondaryButton")
        b_bulk_hide.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        b_bulk_hide.setCursor(Qt.PointingHandCursor)
        b_bulk_hide.clicked.connect(self._bulk_hide_selected)
        bulk_lay.addWidget(b_bulk_hide)

        bulk_lay.addStretch()
        b_bulk_clear = QPushButton("Xong")
        b_bulk_clear.setObjectName("GhostButton")
        b_bulk_clear.setCursor(Qt.PointingHandCursor)
        b_bulk_clear.clicked.connect(self._exit_multi_select)
        bulk_lay.addWidget(b_bulk_clear)
        self._bulk_bar_widget.hide()
        center_col.addWidget(self._bulk_bar_widget)

        self._stack = QStackedWidget()

        # Page 0: Virtualized Grid view (smooth 500+ games with LRU cached thumbnails)
        grid_wrap = QWidget()
        gw_lay = QVBoxLayout(grid_wrap)
        gw_lay.setContentsMargins(10, 6, 10, 6)
        self.grid_view = VirtualGameGridView(card_size=self._card_size)
        self.grid_view.game_clicked.connect(self._select_game)
        self.grid_view.launch_requested.connect(self._launch_game)
        self.grid_view.favorite_toggled.connect(self._toggle_favorite)
        self.grid_view.context_menu_requested.connect(self._show_context_menu)
        self.grid_view.multi_selection_changed.connect(self._on_multi_selection_changed)
        gw_lay.addWidget(self.grid_view)
        self._stack.addWidget(grid_wrap)

        # Page 1: Lazy placeholder for Virtualized List view (ultra-low RAM on default grid startup)
        self._list_slot = QWidget()
        self._list_slot_lay = QVBoxLayout(self._list_slot)
        self._list_slot_lay.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._list_slot)

        # Page 2: Empty state
        self._empty_state = EmptyStateWidget()
        self._empty_state.scan_clicked.connect(self._open_scanner)
        self._empty_state.add_clicked.connect(self._open_add_game)
        self._empty_state.folder_clicked.connect(self._quick_scan_folder)
        self._empty_state.reset_filter_clicked.connect(self._reset_filters)
        self._empty_state.add_to_folder_clicked.connect(
            lambda: self._filter.folder_id is not None and self._open_edit_folder(self._filter.folder_id)
        )
        self._stack.addWidget(self._empty_state)

        # Page 3: Lazy placeholder for Other Game Launchers Hub
        self._launchers_slot = QWidget()
        self._launchers_slot_lay = QVBoxLayout(self._launchers_slot)
        self._launchers_slot_lay.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._launchers_slot)

        # Page 4: Lazy placeholder for Playtime Statistics & History Dashboard
        self._stats_slot = QWidget()
        self._stats_slot_lay = QVBoxLayout(self._stats_slot)
        self._stats_slot_lay.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._stats_slot)

        # Page 5: Lazy placeholder for Friends & 1-on-1 Chat
        self._friends_slot = QWidget()
        self._friends_slot_lay = QVBoxLayout(self._friends_slot)
        self._friends_slot_lay.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._friends_slot)

        # Page 6: Lazy placeholder for Screenshots Media Hub
        self._media_slot = QWidget()
        self._media_slot_lay = QVBoxLayout(self._media_slot)
        self._media_slot_lay.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._media_slot)

        # Page 7: Lazy placeholder for Storage Manager & Cache Cleaner
        self._storage_slot = QWidget()
        self._storage_slot_lay = QVBoxLayout(self._storage_slot)
        self._storage_slot_lay.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._storage_slot)

        center_col.addWidget(self._stack, 1)
        main_row.addWidget(self._center_host, 1)

        # Right Detail Panel
        self.detail_panel = DetailPanel()
        self.detail_panel.closed.connect(self._close_detail_panel)
        self.detail_panel.launch_requested.connect(self._launch_game)
        self.detail_panel.stop_tracking_requested.connect(self.launcher.stop_tracking)
        self.detail_panel.favorite_toggled.connect(self._toggle_favorite)
        self.detail_panel.rating_changed.connect(self._set_rating)
        self.detail_panel.notes_changed.connect(self._set_notes)
        self.detail_panel.tags_changed.connect(self._set_tags)
        self.detail_panel.edit_requested.connect(self._open_edit_game)
        self.detail_panel.artwork_requested.connect(self._open_artwork_for_game)
        self.detail_panel.open_folder_requested.connect(self._open_game_folder)
        self.detail_panel.hide_toggled.connect(self._toggle_hide_game)
        self.detail_panel.delete_requested.connect(self._delete_game)
        self.detail_panel.folder_add_requested.connect(self._show_game_folder_menu)
        self.detail_panel.folder_removed.connect(self._remove_game_from_folder)
        self.detail_panel.status_changed.connect(self._set_game_status)
        self.detail_panel.extras_requested.connect(self._open_game_extras)
        self.detail_panel.pin_toggled.connect(self._toggle_pin_game)
        self.detail_panel.artwork_file_dropped.connect(self._on_detail_artwork_dropped)
        self.detail_panel.locate_exe_requested.connect(self._locate_missing_exe)
        self.detail_panel.scan_missing_requested.connect(self._open_scanner)
        self.detail_panel.companion_add_requested.connect(self._show_companion_add_menu)
        self.detail_panel.companion_removed.connect(self._remove_companion_app)
        self.detail_panel.hide()
        main_row.addWidget(self.detail_panel)

        self._toast = _Toast(central)

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.topbar.focus_search)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.topbar.focus_search)
        QShortcut(QKeySequence("Ctrl+B"), self, activated=self._toggle_sidebar)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._open_add_game)
        QShortcut(QKeySequence("F1"), self, activated=self._open_shortcuts)
        QShortcut(QKeySequence("F5"), self, activated=self._open_scanner)
        QShortcut(QKeySequence("F10"), self, activated=self._open_big_picture)
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self._open_random_picker)
        QShortcut(QKeySequence("Escape"), self, activated=self._on_escape)

    def _restore_window_geometry(self) -> None:
        screen = QApplication.primaryScreen()
        geo = screen.availableGeometry() if screen is not None else None
        avail_w = geo.width() if geo is not None else 1366
        avail_h = geo.height() if geo is not None else 728
        saved_w = int(self.db.get_setting("window_width", 0) or 0)
        saved_h = int(self.db.get_setting("window_height", 0) or 0)
        if saved_w >= 860 and saved_h >= 560:
            w = min(saved_w, max(860, avail_w - 20))
            h = min(saved_h, max(560, avail_h - 20))
        else:
            w = min(1320, max(960, avail_w - 48))
            h = min(780, max(600, avail_h - 48))
        self.resize(w, h)
        if self._start_maximized:
            self.setWindowState(self.windowState() | Qt.WindowMaximized)

    def _save_window_state(self) -> None:
        try:
            is_max = bool(self.isMaximized())
            self.db.set_setting("window_maximized", is_max)
            if not is_max and not self.isFullScreen():
                self.db.set_setting("window_width", int(self.width()))
                self.db.set_setting("window_height", int(self.height()))
        except Exception:
            pass

    def _toggle_sidebar(self) -> None:
        self._sidebar_collapsed = not self._sidebar_collapsed
        self.sidebar.setVisible(not self._sidebar_collapsed)
        self.db.set_setting("sidebar_collapsed", self._sidebar_collapsed)

    def _open_shortcuts(self) -> None:
        from .dialogs.shortcuts_dialog import ShortcutsDialog

        ShortcutsDialog(parent=self).exec_()

    def _restore_last_section(self) -> None:
        kind = str(self.db.get_setting("last_section_kind", "collection") or "collection")
        val = self.db.get_setting("last_section_value", "all")
        if kind == "folder":
            try:
                fid = int(val)
                if self._get_folder(fid) is not None:
                    self._filter.collection = "all"
                    self._filter.folder_id = fid
                    self.sidebar.select_folder(fid)
                    self._apply_filter_and_render()
                    return
            except Exception:
                pass
        elif kind == "platform" and val and any(g.platform == str(val) for g in self._games_cache):
            self._filter.collection = "all"
            self._filter.platform = str(val)
            self._apply_filter_and_render()
            return
        elif kind == "collection" and str(val) in ("all", "recent", "favorites", "hidden", "launchers", "stats", "friends", "media", "storage"):
            if str(val) != "all":
                self._filter.collection = str(val)
                self.sidebar.select_collection(str(val))
                self._apply_filter_and_render()

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _on_escape(self) -> None:
        if self.topbar.search_input.text():
            self.topbar.search_input.clear()
        elif self.detail_panel.isVisible():
            self._close_detail_panel()
        elif self.isFullScreen():
            self.showNormal()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_toast") and self._toast.isVisible():
            pw, ph = self.centralWidget().width(), self.centralWidget().height()
            self._toast.move(max(16, (pw - self._toast.width()) // 2), max(16, ph - self._toast.height() - 24))

    def show_toast(self, message: str, kind: str = "info", duration_ms: int = 3000) -> None:
        self._toast.show_message(message, kind=kind, duration_ms=duration_ms)

    # ---------- Lazy-Loaded Heavy Views & Quick Palette ----------
    @property
    def cloud_sync(self):
        if self._cloud_sync is None:
            from ..cloud_sync import CloudSyncManager

            self._cloud_sync = CloudSyncManager()
        return self._cloud_sync

    def _ensure_list_view(self):
        if self._list_view is None:
            from .widgets.virtual_game_list import VirtualGameListView

            lv = VirtualGameListView()
            lv.set_fast_render(self._low_ram_mode)
            lv.game_clicked.connect(self._select_game)
            lv.launch_requested.connect(self._launch_game)
            lv.favorite_toggled.connect(self._toggle_favorite)
            lv.context_menu_requested.connect(self._show_context_menu)
            fmap: dict[int, list[str]] = {}
            for f in self._folders_cache:
                if f.id is None:
                    continue
                for gid in self._folder_games_map.get(f.id, set()):
                    fmap.setdefault(gid, []).append(f.color or "#38BDF8")
            lv.set_folder_colors_map(fmap)
            self._list_slot_lay.addWidget(lv)
            self._list_view = lv
        return self._list_view

    @property
    def list_view(self):
        return self._ensure_list_view()

    @property
    def quick_palette(self):
        if self._quick_palette is None:
            from .dialogs.quick_palette import QuickLaunchPalette

            pal = QuickLaunchPalette()
            pal.launch_game_requested.connect(self._launch_game)
            pal.launch_launcher_requested.connect(self._open_launcher_app)
            pal.open_folder_requested.connect(self._open_folder_from_palette)
            pal.open_main_requested.connect(self.show_and_raise)
            self._quick_palette = pal
        return self._quick_palette

    def _ensure_launchers_view(self):
        if self._launchers_view is None:
            from .widgets.launchers_view import LaunchersView

            lv = LaunchersView()
            lv.launch_requested.connect(self._open_launcher_app)
            lv.scan_clicked.connect(self._scan_installed_launchers)
            lv.add_clicked.connect(self._open_add_launcher)
            lv.pin_toggled.connect(self._toggle_pin_launcher)
            lv.edit_requested.connect(self._open_edit_launcher)
            lv.open_folder_requested.connect(self._open_launcher_folder)
            lv.delete_requested.connect(self._delete_launcher)
            self._launchers_slot_lay.addWidget(lv)
            self._launchers_view = lv
            self._launchers_view_dirty = True
        return self._launchers_view

    @property
    def launchers_view(self):
        return self._ensure_launchers_view()

    def _ensure_stats_view(self):
        if self._stats_view is None:
            from .widgets.stats_view import StatsView

            sv = StatsView()
            sv.launch_game_requested.connect(self._launch_game)
            sv.delete_session_requested.connect(self._delete_play_session)
            sv.range_changed.connect(self._on_stats_range_changed)
            sv.export_wrapped_requested.connect(self._export_wrapped_card)
            self._stats_slot_lay.addWidget(sv)
            self._stats_view = sv
        return self._stats_view

    @property
    def stats_view(self):
        return self._ensure_stats_view()

    def _ensure_friends_view(self):
        if self._friends_view is None:
            from .widgets.friends_chat_view import FriendsChatView

            fv = FriendsChatView(self.db)
            fv.set_context_providers(
                games_fn=lambda: sorted(
                    [g for g in self._games_cache if not g.is_hidden],
                    key=lambda g: g.last_played_at or "",
                    reverse=True,
                ),
                running_title_fn=self._current_running_game_title,
            )
            fv.login_requested.connect(self._open_account_dialog)
            fv.presence_change_requested.connect(self._on_quick_presence_change)
            fv.launch_game_by_title.connect(self._launch_game_by_title)
            fv.badge_updated.connect(self.sidebar.set_social_badge)
            fv.toast_requested.connect(lambda m, k: self.show_toast(m, k))
            self._friends_slot_lay.addWidget(fv)
            self._friends_view = fv
        return self._friends_view

    @property
    def friends_view(self):
        return self._ensure_friends_view()

    def _ensure_media_view(self):
        if self._media_view is None:
            from .widgets.media_view import MediaView

            mv = MediaView(self.db)
            mv.capture_requested.connect(self._capture_quick_screenshot)
            self._media_slot_lay.addWidget(mv)
            self._media_view = mv
        return self._media_view

    @property
    def media_view(self):
        return self._ensure_media_view()

    def _ensure_storage_view(self):
        if self._storage_view is None:
            from .widgets.storage_view import StorageView

            stv = StorageView(self.db)
            stv.toast_requested.connect(lambda m, k: self.show_toast(m, k))
            self._storage_slot_lay.addWidget(stv)
            self._storage_view = stv
        return self._storage_view

    @property
    def storage_view(self):
        return self._ensure_storage_view()

    # ---------- Console Mode (F10) & Quick Screenshots ----------
    def _open_big_picture(self) -> None:
        from .dialogs.big_picture import BigPictureWindow

        if self._big_picture_win is not None:
            self._big_picture_win.close()
            self._big_picture_win.deleteLater()
            self._big_picture_win = None
        win = BigPictureWindow(
            self._games_cache,
            online_friends_count=self._last_online_friends_count,
            parent=None,
        )
        win.launch_requested.connect(self._launch_game)
        win.closed.connect(self._on_big_picture_closed)
        self._big_picture_win = win
        win.showFullScreen()

    def _on_big_picture_closed(self) -> None:
        if self._big_picture_win is not None:
            self._big_picture_win.deleteLater()
            self._big_picture_win = None

    def _apply_screenshot_hotkey(self, preset_key: str, notify: bool = True) -> None:
        ok, msg = self.hotkey_mgr.register_screenshot(preset_key)
        if notify:
            self.show_toast(msg, "success" if ok else "error", 3200)

    def _capture_quick_screenshot(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            self.show_toast("Không thể chụp màn hình lúc này.", "error")
            return
        pm = screen.grabWindow(0)
        if pm.isNull():
            self.show_toast("Ảnh chụp màn hình trống.", "error")
            return
        running = self._current_running_game_title() or "General"
        safe_folder = re.sub(r'[<>:"/\\|?*]+', "_", running).strip(" .") or "General"
        out_dir = SCREENSHOTS_DIR / safe_folder
        out_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        out_file = out_dir / fname
        if pm.save(str(out_file), "PNG"):
            if self._media_view is not None:
                self._media_view.refresh()
            self.show_toast(f"Đã lưu ảnh chụp: {safe_folder}/{fname}", "success", 3200)
            if not self.isVisible():
                self.tray.notify("Nexus Khoảnh khắc", f"Đã lưu ảnh chụp vào {safe_folder}")
        else:
            self.show_toast("Không thể ghi tệp ảnh chụp màn hình.", "error")

    # ---------- Epic Free Games Radar ----------
    def _refresh_free_games_radar(self, force: bool = False) -> None:
        if self._cleaned_up or self._low_ram_mode or not bool(self.db.get_setting("free_games_radar_enabled", True)):
            self._free_radar_bar.hide()
            return
        if self._epic_radar_worker is not None and self._epic_radar_worker.isRunning():
            return
        self._epic_radar_worker = _EpicRadarWorker(self.db, force=force)
        self._epic_radar_worker.fetched.connect(self._on_free_games_fetched)
        self._epic_radar_worker.start()

    def _on_free_games_fetched(self, items: list) -> None:
        self._epic_free_games = list(items or [])
        self._render_free_games_radar()

    def _render_free_games_radar(self) -> None:
        while self._free_radar_lay.count():
            it = self._free_radar_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        if (
            self._radar_dismissed
            or self._low_ram_mode
            or not bool(self.db.get_setting("free_games_radar_enabled", True))
            or not self._epic_free_games
        ):
            self._free_radar_bar.hide()
            return
        lbl = QLabel("GAME MIỄN PHÍ TRÊN EPIC:")
        lbl.setStyleSheet("font-size: 10px; font-weight: 800; color: #34D399; border: none; background: transparent;")
        self._free_radar_lay.addWidget(lbl)
        for item in self._epic_free_games[:3]:
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            if not title or not url:
                continue
            safe_t = title.replace("&", "&&")
            b = QPushButton(safe_t)
            b.setObjectName("ChipButton")
            b.setFixedHeight(22)
            b.setStyleSheet("padding: 1px 9px; font-size: 10px; font-weight: 700; color: #ECFDF5; border-color: rgba(16,185,129,0.5);")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda checked=False, u=url: webbrowser.open(u))
            self._free_radar_lay.addWidget(b)
        self._free_radar_lay.addStretch()
        b_close = QPushButton("×")
        b_close.setObjectName("GhostButton")
        b_close.setFixedSize(22, 22)
        b_close.setCursor(Qt.PointingHandCursor)
        b_close.setToolTip("Ẩn thanh game miễn phí trong phiên này")
        b_close.clicked.connect(lambda: (setattr(self, "_radar_dismissed", True), self._free_radar_bar.hide()))
        self._free_radar_lay.addWidget(b_close)
        self._free_radar_bar.show()

    # ---------- Smart Companion Apps (MetaTFT, Blitz, Discord, .lnk/Overwolf) ----------
    def _show_companion_add_menu(self, game_id: int) -> None:
        from ..companion_apps import (
            companion_dedup_key,
            discover_installed_companions,
            suggest_companions_for_game,
        )

        g = self._get_game(game_id)
        if not g:
            return
        discovered = discover_installed_companions(existing_launchers=self._launchers_cache)
        suggested = suggest_companions_for_game(g, discovered)
        attached = {companion_dedup_key(c) for c in (g.companion_apps or []) if isinstance(c, dict)}
        others = [
            d for d in discovered
            if companion_dedup_key(d) not in attached and d not in suggested
        ]

        menu = QMenu(self)
        if suggested:
            hdr = QAction("Gợi ý cho game này", menu)
            hdr.setEnabled(False)
            menu.addAction(hdr)
            for item in suggested[:6]:
                safe_nm = str(item["name"]).replace("&", "&&")
                act = QAction(f"+ {safe_nm}", menu)
                act.triggered.connect(
                    lambda checked=False, gid=game_id, ent=item: self._add_companion_entry(gid, ent)
                )
                menu.addAction(act)
            menu.addSeparator()
        if others:
            hdr2 = QAction("App đồng hành khác đã cài", menu)
            hdr2.setEnabled(False)
            menu.addAction(hdr2)
            for item in others[:8]:
                safe_nm = str(item["name"]).replace("&", "&&")
                act = QAction(f"+ {safe_nm}", menu)
                act.triggered.connect(
                    lambda checked=False, gid=game_id, ent=item: self._add_companion_entry(gid, ent)
                )
                menu.addAction(act)
            menu.addSeparator()

        a_pick = QAction("Chọn tệp .exe / .lnk khác...", menu)
        a_pick.triggered.connect(lambda: self._pick_companion_file(game_id))
        menu.addAction(a_pick)
        menu.exec_(QCursor.pos())

    def _add_companion_entry(self, game_id: int, entry: dict) -> None:
        from ..companion_apps import companion_dedup_key

        g = self._get_game(game_id)
        if not g:
            return
        clean = {
            "name": str(entry.get("name") or "App kèm"),
            "path": str(entry.get("path") or ""),
            "args": str(entry.get("args") or ""),
            "auto_close": bool(entry.get("auto_close", False)),
        }
        cur = list(g.companion_apps or [])
        if any(companion_dedup_key(c) == companion_dedup_key(clean) for c in cur if isinstance(c, dict)):
            self.show_toast(f"'{clean['name']}' đã được gắn cho {g.title}.", "info")
            return
        cur.append(clean)
        g.companion_apps = cur
        self.db.update_game(g)
        self.reload_library()
        self.show_toast(f"Đã gắn '{clean['name']}' chạy kèm cùng '{g.title}'!", "success")

    def _pick_companion_file(self, game_id: int) -> None:
        from ..companion_apps import resolve_companion_file

        fp, _ = QFileDialog.getOpenFileName(
            self, "Chọn app chạy kèm (VD: MetaTFT.lnk, Blitz.exe)", "", "Ứng dụng (*.exe *.lnk)"
        )
        if not fp:
            return
        ent = resolve_companion_file(fp)
        if ent is None:
            self.show_toast("Không đọc được tệp đã chọn.", "error")
            return
        self._add_companion_entry(game_id, ent)

    def _remove_companion_app(self, game_id: int, index: int) -> None:
        g = self._get_game(game_id)
        if not g or not (0 <= index < len(g.companion_apps or [])):
            return
        cur = list(g.companion_apps)
        removed = cur.pop(index)
        g.companion_apps = cur
        self.db.update_game(g)
        self.reload_library()
        rname = removed.get("name", "app kèm") if isinstance(removed, dict) else "app kèm"
        self.show_toast(f"Đã gỡ '{rname}' khỏi '{g.title}'.", "info")

    # ---------- Performance, Ultra-Lite Mode & Tray RAM Hibernation ----------
    def _on_low_ram_toggled(self, enabled: bool) -> None:
        self.db.set_setting("low_ram_mode", bool(enabled))
        self._apply_performance_settings(trim_now=bool(enabled))
        self._apply_filter_and_render()
        if enabled:
            mb = get_process_memory_mb()
            self.sidebar.update_app_ram(mb)
            self.show_toast(f"Đã bật Chế độ Máy yếu (Siêu nhẹ) • RAM hiện tại: {mb:.1f} MB", "success")
        else:
            self.show_toast("Đã tắt Chế độ Máy yếu (khôi phục giao diện đầy đủ).", "info")

    def _apply_performance_settings(self, trim_now: bool = False) -> None:
        low_ram = bool(self.db.get_setting("low_ram_mode", False))
        self._low_ram_mode = low_ram
        get_pixmap_cache().configure(low_ram=low_ram)
        self.grid_view.set_fast_render(low_ram)
        if self._list_view is not None:
            self._list_view.set_fast_render(low_ram)
        self.sidebar.set_low_ram_mode(low_ram)
        if low_ram:
            self._free_radar_bar.hide()
        elif self._epic_free_games:
            self._render_free_games_radar()

        pause_mon = bool(self.db.get_setting("pause_hardware_monitor", False))
        self.monitor.set_interval(6000 if low_ram else 3000)
        self.sidebar.set_monitor_paused(pause_mon)
        self.monitor.set_enabled(not pause_mon)
        if not pause_mon and self.isVisible():
            self.monitor.start()

        self.gamepad.set_low_power(low_ram)
        if os.environ.get("NEXUS_NO_GAMEPAD") != "1":
            gp_on = bool(self.db.get_setting("gamepad_enabled", True)) and not low_ram
            self.gamepad.set_enabled(gp_on)

        self.discord_rpc.set_enabled(
            bool(self.db.get_setting("discord_rpc_enabled", True)) and not low_ram
        )
        self._refresh_wallpaper()

        if trim_now:
            self.db.optimize_memory()
            trim_process_memory()
            self.sidebar.update_app_ram(get_process_memory_mb())

    def _manual_trim_ram(self) -> None:
        before = get_process_memory_mb()
        get_pixmap_cache().clear()
        self.db.optimize_memory()
        trim_process_memory()
        after = get_process_memory_mb()
        self.sidebar.update_app_ram(after)
        self.grid_view.viewport().update()
        if self._list_view is not None:
            self._list_view.viewport().update()
        self.show_toast(f"Đã giải phóng RAM: {before:.1f} MB → {after:.1f} MB", "success")

    def _unload_lazy_widget(self, attr_name: str, slot_lay, page_idx: int) -> None:
        w = getattr(self, attr_name, None)
        if w is None or self._stack.currentIndex() == page_idx:
            return
        if attr_name == "_friends_view":
            w.stop_workers()
        slot_lay.removeWidget(w)
        w.setParent(None)
        w.deleteLater()
        setattr(self, attr_name, None)

    def hibernate_memory(self) -> None:
        if hasattr(self, "monitor"):
            self.monitor.stop()
        if hasattr(self, "gamepad"):
            self.gamepad.set_window_visible(False)
        self._reschedule_social_poll()
        if bool(self.db.get_setting("trim_ram_on_tray", True)) or self._low_ram_mode:
            get_pixmap_cache().clear()
            self._center_host.set_wallpaper_pixmap(None)
            self.continue_banner.release_memory()
            self.detail_panel.release_memory()
            if self._quick_palette is not None and not self._quick_palette.isVisible():
                self._quick_palette._list.clear()
            self._unload_lazy_widget("_list_view", self._list_slot_lay, 1)
            self._unload_lazy_widget("_launchers_view", self._launchers_slot_lay, 3)
            self._unload_lazy_widget("_stats_view", self._stats_slot_lay, 4)
            self._unload_lazy_widget("_friends_view", self._friends_slot_lay, 5)
            self._unload_lazy_widget("_media_view", self._media_slot_lay, 6)
            self._unload_lazy_widget("_storage_view", self._storage_slot_lay, 7)
            if self._big_picture_win is not None and not self._big_picture_win.isVisible():
                self._big_picture_win.deleteLater()
                self._big_picture_win = None
            self.db.optimize_memory()
            trim_process_memory()
            self._memory_hibernated = True

    def wake_memory(self) -> None:
        if hasattr(self, "gamepad"):
            self.gamepad.set_window_visible(True)
        pause_mon = bool(self.db.get_setting("pause_hardware_monitor", False))
        if hasattr(self, "monitor") and not pause_mon:
            self.monitor.start()
        self._reschedule_social_poll()
        if self._memory_hibernated:
            self._memory_hibernated = False
            self._refresh_wallpaper()
            if self._banner_wrap.isVisible() and self.continue_banner._game is not None:
                self.continue_banner.set_game(
                    self.continue_banner._game,
                    is_recent=bool(self.continue_banner._game.last_played_at),
                )
            if self.detail_panel.isVisible() and self._selected_game_id is not None:
                sel = self._get_game(self._selected_game_id)
                if sel is not None:
                    self.detail_panel.set_game(
                        sel,
                        running=self.launcher.is_running(sel.id),
                        elapsed_seconds=self.launcher.get_elapsed_seconds(sel.id),
                        folders=self._get_game_folders(sel.id),
                    )
            self.grid_view.viewport().update()
            if self._list_view is not None:
                self._list_view.viewport().update()
        self.sidebar.update_app_ram(get_process_memory_mb())

    # ---------- Quick Palette & Global Hotkey ----------
    def _apply_global_hotkey(self, preset_key: str, notify: bool = True) -> None:
        ok, msg = self.hotkey_mgr.register(preset_key)
        if notify:
            self.show_toast(msg, "success" if ok else "error", 3600)

    def _open_quick_palette(self) -> None:
        self.quick_palette.popup(
            self._games_cache,
            self._launchers_cache,
            folders=self._folders_cache,
            folder_games_map=self._folder_games_map,
        )

    def _toggle_quick_palette(self) -> None:
        if self._quick_palette is not None and self._quick_palette.isVisible():
            self._quick_palette.hide()
        else:
            self._open_quick_palette()

    # ---------- Live Theme Switching ----------
    def apply_theme(self, theme_name: str) -> None:
        if not theme_name:
            return
        self._theme_name = theme_name
        self.db.set_setting("theme_name", theme_name)
        app = QApplication.instance()
        ss = get_stylesheet(theme_name)
        if app is not None:
            app.setStyleSheet(ss)
        self.topbar.set_theme_ui(theme_name)
        self.sidebar.refresh_theme()
        self.launcher_dock.refresh_theme()
        if self._launchers_view is not None:
            self._launchers_view.refresh_theme()
        self.grid_view.refresh_theme()
        if self._list_view is not None:
            self._list_view.refresh_theme()
        if self._stats_view is not None:
            self._stats_view.refresh_theme()
        if self._friends_view is not None:
            self._friends_view.refresh_theme()
        self.continue_banner.refresh_theme()
        if self._quick_palette is not None:
            self._quick_palette.refresh_theme()
        self._refresh_wallpaper()
        if self._selected_game_id is not None and self.detail_panel.isVisible():
            sel = self._get_game(self._selected_game_id)
            if sel:
                self.detail_panel.set_game(
                    sel,
                    running=self.launcher.is_running(sel.id),
                    elapsed_seconds=self.launcher.get_elapsed_seconds(sel.id),
                    folders=self._get_game_folders(sel.id),
                )

    # ---------- Nexus Account & Cloud Auto-Sync ----------
    def _refresh_sidebar_account(self, status_override: str = "") -> None:
        from ..config import PRESENCE_MODES
        from ..supabase_sync import load_profile_from_db, load_session_from_db
        from .dialogs.account_dialog import format_sync_time

        sess = load_session_from_db(self.db)
        if sess is None:
            self.sidebar.update_account_ui(signed_in=False, status_text=status_override)
            self.sidebar.set_social_badge(0)
            if self._friends_view is not None:
                self._friends_view.refresh_auth_state()
            return
        prof = load_profile_from_db(self.db)
        if status_override:
            st = status_override
        elif prof.presence_mode == "invisible":
            st = "● Ẩn (Offline)"
        elif prof.presence_mode in ("away", "busy"):
            st = f"● {PRESENCE_MODES[prof.presence_mode]['label']}"
        elif prof.last_synced_at:
            st = f"● Đã đồng bộ • {format_sync_time(prof.last_synced_at)}"
        else:
            st = "● Trực tuyến"
        self.sidebar.update_account_ui(
            signed_in=True,
            display_name=prof.display_name,
            email=prof.email,
            avatar_color=prof.avatar_color,
            status_text=st,
            avatar_local_path=str(self.db.get_setting("account_avatar_local", "") or ""),
            avatar_frame=prof.avatar_frame,
            avatar_preset=prof.avatar_preset,
            presence_mode=prof.presence_mode,
            friend_code=prof.friend_code,
        )
        if self._friends_view is not None:
            self._friends_view.refresh_auth_state()

    def _current_running_game_title(self) -> str:
        rids = self.launcher.running_game_ids()
        if not rids:
            return ""
        g = self._get_game(rids[0])
        return g.title if g else ""

    def _should_notify_social(self, sender_id: str = "") -> bool:
        if not bool(self.db.get_setting("social_notifications_enabled", True)):
            return False
        mode = str(self.db.get_setting("account_presence_mode", "online") or "online").strip().lower()
        if mode == "busy":
            return False
        if self.launcher.running_game_ids():
            return False
        if (
            self.isVisible()
            and self._stack.currentIndex() == 5
            and self._friends_view is not None
            and (not sender_id or self._friends_view.active_chat_peer_id() == sender_id)
        ):
            return False
        return True

    def _start_social_loops(self) -> None:
        from ..supabase_sync import load_session_from_db

        if self._cleaned_up or load_session_from_db(self.db) is None:
            return
        self._reschedule_social_poll()
        self._sync_heartbeat_timer()
        self._on_social_poll_tick()

    def _sync_heartbeat_timer(self) -> None:
        from ..social_sync import is_presence_heartbeat_allowed
        from ..supabase_sync import load_session_from_db

        if not hasattr(self, "_presence_heartbeat_timer"):
            return
        signed_in = load_session_from_db(self.db) is not None
        mode = str(self.db.get_setting("account_presence_mode", "online") or "online")
        if signed_in and is_presence_heartbeat_allowed(mode) and os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
            if not self._presence_heartbeat_timer.isActive():
                self._presence_heartbeat_timer.start()
        else:
            self._presence_heartbeat_timer.stop()

    def _reschedule_social_poll(self) -> None:
        from ..social_sync import compute_adaptive_poll_interval_ms
        from ..supabase_sync import load_session_from_db

        if not hasattr(self, "_social_poll_timer"):
            return
        if load_session_from_db(self.db) is None or os.environ.get("NEXUS_NO_AUTO_FETCH") == "1":
            self._social_poll_timer.stop()
            return
        chat_active = (
            self._stack.currentIndex() == 5
            and self._friends_view is not None
            and bool(self._friends_view.active_chat_peer_id())
        )
        ms = compute_adaptive_poll_interval_ms(
            chat_active=chat_active,
            window_visible=self.isVisible(),
            game_running=bool(self.launcher.running_game_ids()),
            low_ram_mode=self._low_ram_mode,
        )
        if ms <= 0:
            self._social_poll_timer.stop()
        else:
            self._social_poll_timer.setInterval(ms)
            if not self._social_poll_timer.isActive():
                self._social_poll_timer.start()

    def _send_presence_heartbeat(self) -> None:
        from ..achievements import evaluate_achievements
        from ..social_sync import is_presence_heartbeat_allowed
        from ..supabase_sync import compute_gamer_level, load_session_from_db

        if self._cleaned_up or load_session_from_db(self.db) is None:
            return
        mode = str(self.db.get_setting("account_presence_mode", "online") or "online")
        if not is_presence_heartbeat_allowed(mode):
            return
        if self._presence_worker is not None and self._presence_worker.isRunning():
            return
        total_sec = sum(max(0, int(g.total_playtime_seconds or 0)) for g in self._games_cache)
        lv, _ = compute_gamer_level(total_sec)
        top_src = sorted(
            [g for g in self._games_cache if not g.is_hidden],
            key=lambda g: max(0, int(g.total_playtime_seconds or 0)),
            reverse=True,
        )[:5]
        top_games = [
            {"title": g.title, "hours": round(max(0, int(g.total_playtime_seconds or 0)) / 3600.0, 1)}
            for g in top_src
        ]
        achs = evaluate_achievements(
            self._games_cache,
            self.db.list_all_play_sessions(limit=200),
            friends_count=self._last_friends_count,
        )
        badges = [a["key"] for a in achs if a["unlocked"]]
        self._presence_worker = _PresenceWorker(
            self.db,
            action="heartbeat",
            current_game=self._current_running_game_title(),
            gamer_level=lv,
            top_games=top_games,
            badges=badges,
        )
        self._presence_worker.start()

    def _on_social_poll_tick(self) -> None:
        from ..supabase_sync import load_session_from_db

        if self._cleaned_up or load_session_from_db(self.db) is None:
            return
        if self._stack.currentIndex() == 5 and self._friends_view is not None:
            self._friends_view.poll_active_chat()
        if self._social_poll_worker is not None and self._social_poll_worker.isRunning():
            return
        self._social_poll_worker = _SocialPollWorker(self.db)
        self._social_poll_worker.snapshot_ready.connect(self._on_social_snapshot_polled)
        self._social_poll_worker.start()

    def _on_social_snapshot_polled(self, ok: bool, snap) -> None:
        if not ok or snap is None:
            return
        self._last_friends_count = len(snap.friends)
        online_friends = [f for f in snap.friends if f.effective_status != "offline"]
        self._last_online_friends_count = len(online_friends)
        self._last_online_friend_games = {f.current_game for f in online_friends if f.current_game}
        self.sidebar.set_social_badge(snap.total_badge)
        if self._friends_view is not None:
            self._friends_view.apply_snapshot(snap)

        if self._social_baseline_ready:
            new_msgs = snap.total_unread - self._last_unread_total
            new_reqs = len(snap.incoming_requests) - self._last_req_total
            if new_msgs > 0 and self._should_notify_social():
                self.tray.notify("Tin nhắn Nexus mới", f"Bạn có {snap.total_unread} tin nhắn chưa đọc.")
            elif new_reqs > 0 and self._should_notify_social():
                self.tray.notify("Lời mời kết bạn Nexus", f"Bạn có {len(snap.incoming_requests)} lời mời kết bạn đang chờ.")
        self._last_unread_total = int(snap.total_unread)
        self._last_req_total = len(snap.incoming_requests)
        self._social_baseline_ready = True

    def _on_quick_presence_change(self, mode: str) -> None:
        from ..config import PRESENCE_MODES
        from ..supabase_sync import load_session_from_db

        if load_session_from_db(self.db) is None:
            return
        self.db.set_setting("account_presence_mode", mode)
        self._refresh_sidebar_account()
        self._sync_heartbeat_timer()
        label = PRESENCE_MODES.get(mode, {"label": mode})["label"]
        if mode == "invisible":
            self.show_toast("Đã bật Ẩn trạng thái — bạn bè & API chỉ thấy Offline.", "info")
        else:
            self.show_toast(f"Đã đổi trạng thái → {label}", "success")
        if os.environ.get("NEXUS_NO_AUTO_FETCH") == "1":
            return
        self._presence_worker = _PresenceWorker(
            self.db,
            action="set_status",
            presence_mode=mode,
            current_game=self._current_running_game_title(),
        )
        self._presence_worker.start()

    def _open_custom_status_prompt(self) -> None:
        from PyQt5.QtWidgets import QInputDialog

        cur = str(self.db.get_setting("account_custom_status", "") or "")
        text, ok = QInputDialog.getText(
            self,
            "Dòng trạng thái tùy chỉnh",
            "Nhập trạng thái hiển thị với bạn bè (tối đa 80 ký tự):",
            text=cur,
        )
        if not ok:
            return
        clean = text.strip()[:80]
        self.db.set_setting("account_custom_status", clean)
        if os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
            self._presence_worker = _PresenceWorker(
                self.db,
                action="set_status",
                presence_mode=str(self.db.get_setting("account_presence_mode", "online") or "online"),
                custom_status=clean,
                current_game=self._current_running_game_title(),
            )
            self._presence_worker.start()
        self.show_toast("Đã cập nhật dòng trạng thái!", "success")

    def _copy_own_friend_code(self) -> None:
        fc = str(self.db.get_setting("account_friend_code", "") or "").strip()
        if not fc:
            self.show_toast("Chưa có mã bạn bè — hãy đồng bộ tài khoản trước.", "info")
            return
        QApplication.clipboard().setText(fc)
        self.show_toast(f"Đã sao chép mã bạn bè: {fc}", "success")

    def _open_friends_from_tray(self) -> None:
        self.show_and_raise()
        self._filter.platform = None
        self._filter.tag = None
        self._filter.folder_id = None
        self._filter.collection = "friends"
        self.sidebar.select_collection("friends")
        self._apply_filter_and_render()

    def _launch_game_by_title(self, title: str) -> None:
        t_norm = normalize_search_text(title)
        for g in self._games_cache:
            if not g.is_hidden and normalize_search_text(g.title) == t_norm and g.id is not None:
                self._launch_game(g.id)
                return
        self.show_toast(f"Chưa tìm thấy '{title}' trong thư viện máy này.", "info")

    def _locate_missing_exe(self, game_id: int) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        fp, _ = QFileDialog.getOpenFileName(
            self, f"Chọn tệp chạy cho {g.title}", "", "Ứng dụng (*.exe *.lnk)"
        )
        if not fp:
            return
        g.executable_path = fp
        g.working_dir = str(Path(fp).parent)
        g.install_dir = str(Path(fp).parent)
        self.db.update_game(g)
        self.reload_library(schedule_sync=False)
        self.show_toast(f"Đã gắn đường dẫn mới cho '{g.title}'!", "success")

    def _open_account_dialog(self) -> None:
        from .dialogs.account_dialog import AccountDialog

        dlg = AccountDialog(self.db, parent=self)
        dlg.account_changed.connect(self._refresh_sidebar_account)
        dlg.library_changed.connect(lambda: self.reload_library(schedule_sync=False))
        dlg.exec_()
        self._refresh_sidebar_account()
        self._sync_heartbeat_timer()
        self._reschedule_social_poll()

    def _auto_sync_account_on_startup(self) -> None:
        if self._low_ram_mode:
            return
        self._start_account_sync_worker(force=True)

    def _start_account_sync_worker(self, force: bool = False) -> None:
        from ..supabase_sync import load_session_from_db

        if self._cleaned_up:
            return
        if load_session_from_db(self.db) is None:
            return
        if not bool(self.db.get_setting("account_auto_sync", True)):
            return
        if self._supabase_sync_worker is not None and self._supabase_sync_worker.isRunning():
            return
        self._refresh_sidebar_account(status_override="● Đang đồng bộ...")
        self._supabase_sync_worker = _AccountSyncWorker(self.db, force=force)
        self._supabase_sync_worker.finished_sync.connect(self._on_account_sync_done)
        self._supabase_sync_worker.start()

    def _on_account_sync_done(self, ok: bool, _msg: str, stats: dict) -> None:
        self._refresh_sidebar_account(status_override="" if ok else "● Lỗi đồng bộ")
        if not ok or not isinstance(stats, dict) or stats.get("skipped"):
            return
        if stats.get("theme_synced"):
            set_custom_theme_colors(self.db.get_setting("custom_theme_colors", {}))
            synced_theme = str(self.db.get_setting("theme_name", self._theme_name) or self._theme_name)
            self.topbar.refresh_custom_swatch()
            self.apply_theme(synced_theme)
        if (
            stats.get("pulled_games", 0) > 0
            or stats.get("pulled_folders", 0) > 0
            or stats.get("pulled_launchers", 0) > 0
        ):
            self.reload_library(schedule_sync=False)

    def _schedule_cloud_sync(self) -> None:
        from ..supabase_sync import load_session_from_db

        local_on = bool(self.db.get_setting("cloud_sync_enabled", False)) and bool(
            str(self.db.get_setting("cloud_sync_dir", "")).strip()
        )
        acct_on = (
            bool(self.db.get_setting("account_auto_sync", True))
            and load_session_from_db(self.db) is not None
        )
        if local_on or acct_on:
            self._cloud_sync_timer.start()

    def _flush_cloud_sync(self) -> None:
        if self.db.get_setting("cloud_sync_enabled", False):
            sync_dir = str(self.db.get_setting("cloud_sync_dir", "")).strip()
            if sync_dir:
                self.cloud_sync.push_sync(self.db, Path(sync_dir))

        self._start_account_sync_worker()

    def _refresh_wallpaper(
        self,
        override_path: Optional[str] = None,
        override_dim: Optional[int] = None,
        override_blur: Optional[int] = None,
    ) -> None:
        if self._low_ram_mode and override_path is None:
            self._center_host.set_wallpaper_pixmap(None)
            self.topbar.setStyleSheet("")
            return
        wp_raw = str(self.db.get_setting("wallpaper_path", "") if override_path is None else override_path).strip()
        dim_pct = int(self.db.get_setting("wallpaper_dim", 72) if override_dim is None else override_dim)
        blur_rad = int(self.db.get_setting("wallpaper_blur", 8) if override_blur is None else override_blur)
        if not wp_raw or not Path(wp_raw).is_file():
            self._center_host.set_wallpaper_pixmap(None)
            self.topbar.setStyleSheet("")
            return
        try:
            from PIL import Image, ImageFilter

            theme = get_current_theme()
            with Image.open(wp_raw) as im:
                if im.format == "JPEG":
                    im.draft("RGB", (1280, 720))
                rgb = im.convert("RGB")
                rgb.thumbnail((1280, 720), Image.Resampling.LANCZOS)
                if blur_rad > 0:
                    rgb = rgb.filter(ImageFilter.GaussianBlur(radius=blur_rad))
                overlay_hex = theme["bg"]
                r = int(overlay_hex[1:3], 16)
                g = int(overlay_hex[3:5], 16)
                b = int(overlay_hex[5:7], 16)
                tint = Image.new("RGB", rgb.size, (r, g, b))
                alpha = max(0.35, min(0.95, dim_pct / 100.0))
                blended = Image.blend(rgb, tint, alpha)
                raw = blended.tobytes("raw", "RGB")
                qimg = QImage(raw, blended.width, blended.height, blended.width * 3, QImage.Format_RGB888).copy()
                self._center_host.set_wallpaper_pixmap(QPixmap.fromImage(qimg))
                self.topbar.setStyleSheet(f"#TopBar {{ background-color: rgba({r}, {g}, {b}, 150); }}")
        except Exception:
            self._center_host.set_wallpaper_pixmap(None)
            self.topbar.setStyleSheet("")

    def _dismiss_continue_banner(self) -> None:
        self.db.set_setting("show_continue_banner", False)
        self._banner_wrap.hide()

    def _sync_smart_filter_badge(self) -> None:
        cnt = (
            int(bool(self._filter.unassigned_only))
            + int(bool(self._filter.status_filter))
            + int(self._filter.min_rating > 0)
        )
        if hasattr(self, "_btn_smart_filter"):
            self._btn_smart_filter.setText(f"Lọc ({cnt})" if cnt > 0 else "Lọc")
        if hasattr(self, "_btn_clear_smart_filter"):
            self._btn_clear_smart_filter.setVisible(cnt > 0)

    def _clear_smart_filters(self) -> None:
        self._on_smart_filter_clicked("all")

    def _on_smart_filter_clicked(self, key: str) -> None:
        for k, btn in self._smart_chip_btns.items():
            btn.setChecked(k == key)
        self._filter.unassigned_only = (key == "unassigned")
        self._filter.min_rating = 4 if key == "top_rated" else 0
        if key in ("unplayed", "playing", "daily", "completed"):
            self._filter.status_filter = key
        else:
            self._filter.status_filter = None
        self._sync_smart_filter_badge()
        self._apply_filter_and_render()

    def _on_gamepad_nav(self, dx: int, dy: int) -> None:
        if self._stack.currentIndex() == 0 and self.isActiveWindow():
            self.grid_view.move_selection_by(dx, dy)

    def _on_gamepad_confirm(self) -> None:
        if self._stack.currentIndex() == 0 and self._selected_game_id is not None and self.isActiveWindow():
            self._launch_game(self._selected_game_id)

    def _on_gamepad_fav(self) -> None:
        if self._stack.currentIndex() == 0 and self._selected_game_id is not None and self.isActiveWindow():
            self._toggle_favorite(self._selected_game_id)

    def _on_gamepad_section_step(self, step: int) -> None:
        if not self.isActiveWindow():
            return
        targets: list[tuple[str, object]] = [
            ("collection", "all"),
            ("collection", "recent"),
            ("collection", "favorites"),
            ("collection", "stats"),
        ]
        for f in self._folders_cache:
            if f.id is not None:
                targets.append(("folder", f.id))
        cur: tuple[str, object] = (
            ("folder", self._filter.folder_id)
            if self._filter.folder_id is not None
            else ("collection", self._filter.collection)
        )
        idx = targets.index(cur) if cur in targets else 0
        nxt_kind, nxt_val = targets[(idx + step) % len(targets)]
        if nxt_kind == "folder":
            self.sidebar.select_folder(int(nxt_val))
        else:
            self.sidebar.select_collection(str(nxt_val))
        self._on_sidebar_filter(nxt_kind, nxt_val)

    # ---------- Library Repair & Auto-Fetch ----------
    def _repair_existing_library(self) -> None:
        try:
            from ..scanners.riot import find_riot_game_icon_exe

            for g in self.db.list_games(include_hidden=True):
                changed = False
                if g.platform == "riot":
                    ext = (g.external_id or "").lower()
                    if ext.startswith("teamfighttactics") or ext.startswith("teamfight_tactics"):
                        want = "Đấu Trường Chân Lý (PBE)" if "pbe" in ext else "Đấu Trường Chân Lý"
                        if g.title.strip().lower().startswith("teamfight"):
                            g.title = want
                            g.sort_title = want.lower()
                            changed = True
                    prod = ext.split(".", 1)[0] if "." in ext else ext
                    if prod and g.install_dir:
                        real_exe = find_riot_game_icon_exe(prod, g.install_dir)
                        if real_exe:
                            new_icon = extract_exe_icon(real_exe, ICONS_DIR)
                            if new_icon and new_icon != g.icon_path:
                                g.icon_path = new_icon
                                changed = True
                if changed:
                    self.db.update_game(g)
        except Exception:
            pass

    def _auto_fetch_on_startup(self) -> None:
        if self._low_ram_mode or not bool(self.db.get_setting("auto_fetch_art_on_startup", True)):
            return
        if self._art_worker and self._art_worker.isRunning():
            return
        from ..artwork_fetcher import should_auto_fetch_title

        targets = [
            g for g in self._games_cache
            if not g.is_hidden and not has_image_file(g.cover_path)
            and should_auto_fetch_title(g.title)
        ]
        if targets:
            self._fetch_missing_artwork()

    # ---------- Library & Launchers Refresh ----------
    def reload_library(self, schedule_sync: bool = True) -> None:
        self._games_cache = self.db.list_games(include_hidden=True)
        self._games_by_id = {g.id: g for g in self._games_cache if g.id is not None}
        self._launchers_cache = self.db.list_launchers(pinned_only=False)
        self._launchers_by_id = {l.id: l for l in self._launchers_cache if l.id is not None}
        self._folders_cache = self.db.list_folders()
        self._folders_by_id = {f.id: f for f in self._folders_cache if f.id is not None}
        self._folder_games_map = self.db.get_all_game_folder_map()

        visible_ids: set[int] = set()
        platform_counts: dict[str, int] = {}
        tag_counts_map: dict[str, int] = {}
        hidden_cnt = 0
        recent_cnt = 0
        fav_cnt = 0
        played_cnt = 0
        missing_art = 0
        for g in self._games_cache:
            if g.is_hidden:
                hidden_cnt += 1
                continue
            if g.id is not None:
                visible_ids.add(g.id)
            if g.last_played_at:
                recent_cnt += 1
            if g.is_favorite:
                fav_cnt += 1
            if g.total_playtime_seconds > 0 or g.play_count > 0:
                played_cnt += 1
            if not has_image_file(g.cover_path):
                missing_art += 1
            platform_counts[g.platform] = platform_counts.get(g.platform, 0) + 1
            for t in g.tags:
                name = str(t).strip()
                if name:
                    tag_counts_map[name] = tag_counts_map.get(name, 0) + 1
        tag_counts = sorted(tag_counts_map.items(), key=lambda x: (-x[1], x[0].lower()))

        folder_counts: dict[int, int] = {}
        folder_colors_map: dict[int, list[str]] = {}
        game_folder_names: dict[int, list[str]] = {}
        for f in self._folders_cache:
            if f.id is None:
                continue
            gids = self._folder_games_map.get(f.id, set())
            folder_counts[f.id] = sum(1 for gid in gids if gid in visible_ids)
            for gid in gids:
                folder_colors_map.setdefault(gid, []).append(f.color or "#38BDF8")
                game_folder_names.setdefault(gid, []).append(f.name)
        self.grid_view.set_folder_colors_map(folder_colors_map)
        if self._list_view is not None:
            self._list_view.set_folder_colors_map(folder_colors_map)

        self._search_index = {
            g.id: normalize_search_text(
                f"{g.title} {' '.join(g.tags)} {g.platform} {g.notes} "
                f"{COMPLETION_STATUSES.get(g.completion_status, {}).get('label', '')} "
                f"{' '.join(game_folder_names.get(g.id, []))}"
            )
            for g in self._games_cache if g.id is not None
        }

        running_ids = self.launcher.running_game_ids()

        self.sidebar.update_counts(
            total=len(visible_ids),
            recent=recent_cnt,
            favorites=fav_cnt,
            running=len(running_ids),
            hidden=hidden_cnt,
            platform_counts=platform_counts,
            tag_counts=tag_counts,
            launcher_count=len(self._launchers_cache),
            folders=[(f, folder_counts.get(f.id, 0)) for f in self._folders_cache if f.id is not None],
            stats_count=played_cnt,
        )
        self.tray.update_recent_games(self._games_cache)
        self.tray.update_launchers(self._launchers_cache)
        self.launcher_dock.set_launchers(self._launchers_cache)
        self._launchers_view_dirty = True
        if self._launchers_view is not None and self._stack.currentIndex() == 3:
            self._launchers_view.set_launchers(self._launchers_cache)
            self._launchers_view_dirty = False

        if missing_art > 0 and (self._art_worker is None or not self._art_worker.isRunning()):
            self._btn_fetch_missing.setText(f"Tải ảnh bìa thiếu ({missing_art})")
            self._btn_fetch_missing.setEnabled(True)
            self._btn_fetch_missing.show()
        elif self._art_worker is None or not self._art_worker.isRunning():
            self._btn_fetch_missing.hide()

        self._apply_filter_and_render()

        if self._selected_game_id is not None:
            sel = self._get_game(self._selected_game_id)
            if sel is not None and self.detail_panel.isVisible():
                self.detail_panel.set_game(
                    sel,
                    running=self.launcher.is_running(sel.id),
                    elapsed_seconds=self.launcher.get_elapsed_seconds(sel.id),
                    folders=self._get_game_folders(sel.id),
                )
            elif sel is None:
                self._selected_game_id = None
                self.detail_panel.hide()

        if schedule_sync:
            self._schedule_cloud_sync()

    def _get_game(self, game_id: int) -> Optional[Game]:
        return self._games_by_id.get(game_id)

    def _get_folder(self, folder_id: Optional[int]) -> Optional[GameFolder]:
        if folder_id is None:
            return None
        return self._folders_by_id.get(folder_id)

    def _get_game_folders(self, game_id: Optional[int]) -> list[GameFolder]:
        if game_id is None:
            return []
        return [
            f for f in self._folders_cache
            if f.id is not None and game_id in self._folder_games_map.get(f.id, set())
        ]

    def _get_launcher(self, launcher_id: int) -> Optional[GameLauncherApp]:
        return self._launchers_by_id.get(launcher_id)

    def _apply_filter_and_render(self) -> None:
        show_dock = bool(self.db.get_setting("show_launcher_dock", True))
        if (
            self._filter.collection == "launchers"
            and not self._filter.platform
            and not self._filter.tag
            and self._filter.folder_id is None
        ):
            self.launcher_dock.hide()
            self._banner_wrap.hide()
            self._sub_bar_widget.hide()
            self._filter_bar_widget.hide()
            self._folder_bar_widget.hide()
            self.detail_panel.hide()
            lv = self._ensure_launchers_view()
            if self._launchers_view_dirty:
                lv.set_launchers(self._launchers_cache)
                self._launchers_view_dirty = False
            self._stack.setCurrentIndex(3)
            return

        if (
            self._filter.collection == "stats"
            and not self._filter.platform
            and not self._filter.tag
            and self._filter.folder_id is None
        ):
            self.launcher_dock.hide()
            self._banner_wrap.hide()
            self._sub_bar_widget.hide()
            self._filter_bar_widget.hide()
            self._folder_bar_widget.hide()
            self.detail_panel.hide()
            self._ensure_stats_view()
            self._refresh_stats_view()
            self._stack.setCurrentIndex(4)
            self._reschedule_social_poll()
            return

        if (
            self._filter.collection == "friends"
            and not self._filter.platform
            and not self._filter.tag
            and self._filter.folder_id is None
        ):
            self.launcher_dock.hide()
            self._banner_wrap.hide()
            self._sub_bar_widget.hide()
            self._filter_bar_widget.hide()
            self._folder_bar_widget.hide()
            self.detail_panel.hide()
            fv = self._ensure_friends_view()
            fv.refresh_auth_state()
            self._stack.setCurrentIndex(5)
            if os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
                fv.refresh_snapshot()
            self._reschedule_social_poll()
            return

        if (
            self._filter.collection == "media"
            and not self._filter.platform
            and not self._filter.tag
            and self._filter.folder_id is None
        ):
            self.launcher_dock.hide()
            self._banner_wrap.hide()
            self._sub_bar_widget.hide()
            self._filter_bar_widget.hide()
            self._folder_bar_widget.hide()
            self.detail_panel.hide()
            mv = self._ensure_media_view()
            mv.refresh()
            self._stack.setCurrentIndex(6)
            return

        if (
            self._filter.collection == "storage"
            and not self._filter.platform
            and not self._filter.tag
            and self._filter.folder_id is None
        ):
            self.launcher_dock.hide()
            self._banner_wrap.hide()
            self._sub_bar_widget.hide()
            self._filter_bar_widget.hide()
            self._folder_bar_widget.hide()
            self.detail_panel.hide()
            stv = self._ensure_storage_view()
            stv.refresh()
            self._stack.setCurrentIndex(7)
            return

        self.launcher_dock.setVisible(show_dock)
        self._sub_bar_widget.show()
        if hasattr(self, "_btn_smart_filter"):
            self._filter_bar_widget.setVisible(self._btn_smart_filter.isChecked())

        f = self._filter
        running_ids = self.launcher.running_game_ids()
        heading = "Tất cả game"
        active_folder: Optional[GameFolder] = None

        if f.collection == "hidden":
            pool = [g for g in self._games_cache if g.is_hidden]
            heading = "Game đã ẩn"
        else:
            pool = [g for g in self._games_cache if not g.is_hidden]
            if f.collection == "recent":
                pool = [g for g in pool if g.last_played_at]
                heading = "Chơi gần đây"
            elif f.collection == "favorites":
                pool = [g for g in pool if g.is_favorite]
                heading = "Yêu thích"
            elif f.collection == "running":
                pool = [g for g in pool if g.id in running_ids]
                heading = "Đang chạy"

        if f.folder_id is not None:
            active_folder = self._get_folder(f.folder_id)
            if active_folder is None:
                f.folder_id = None
                self.sidebar.select_collection("all")
            else:
                member_ids = self._folder_games_map.get(active_folder.id, set())
                pool = [g for g in pool if g.id in member_ids]
                heading = active_folder.name

        if f.platform:
            pool = [g for g in pool if g.platform == f.platform]
            heading = get_platform_info(f.platform)["label"]

        if f.tag:
            pool = [g for g in pool if any(t.lower() == f.tag.lower() for t in g.tags)]
            heading = f"Thể loại: {f.tag}"

        if f.unassigned_only:
            assigned_ids = set().union(*self._folder_games_map.values()) if self._folder_games_map else set()
            pool = [g for g in pool if g.id not in assigned_ids]

        if f.status_filter == "unplayed":
            pool = [g for g in pool if g.total_playtime_seconds == 0 and g.play_count == 0]
        elif f.status_filter:
            pool = [g for g in pool if (g.completion_status or "none") == f.status_filter]

        if f.min_rating > 0:
            pool = [g for g in pool if g.rating >= f.min_rating]

        # Show Continue Playing spotlight only on clean "All Games" view (skipped in Ultra-Lite mode)
        show_banner_pref = bool(self.db.get_setting("show_continue_banner", True)) and not self._low_ram_mode
        is_clean_all = (
            f.collection == "all"
            and not f.platform
            and not f.tag
            and f.folder_id is None
            and not f.unassigned_only
            and not f.status_filter
            and f.min_rating == 0
            and not f.query.strip()
        )
        if show_banner_pref and is_clean_all:
            visible_all = [g for g in self._games_cache if not g.is_hidden]
            recent_games = [g for g in visible_all if g.last_played_at]
            if recent_games:
                recent_games.sort(key=lambda g: g.last_played_at or "", reverse=True)
                self.continue_banner.set_game(recent_games[0], is_recent=True)
                self._banner_wrap.show()
            elif visible_all:
                favs = [g for g in visible_all if g.is_favorite]
                self.continue_banner.set_game((favs or visible_all)[0], is_recent=False)
                self._banner_wrap.show()
            else:
                self.continue_banner.release_memory()
                self._banner_wrap.hide()
        else:
            self.continue_banner.release_memory()
            self._banner_wrap.hide()

        in_folder = active_folder is not None
        self._folder_dot_lbl.setVisible(in_folder)
        if in_folder and active_folder is not None:
            self._folder_dot_lbl.setStyleSheet(
                f"background-color: {active_folder.color or '#38BDF8'}; border-radius: 5px;"
            )
            self._folder_desc_lbl.setText(active_folder.description or "")
            self._folder_desc_lbl.setVisible(bool(active_folder.description))
        else:
            self._folder_desc_lbl.clear()
            self._folder_desc_lbl.hide()
        self._folder_bar_widget.setVisible(in_folder)
        self._btn_folder_games.setVisible(in_folder)
        self._btn_folder_edit.setVisible(in_folder)
        self._btn_folder_delete.setVisible(in_folder)

        q_norm = normalize_search_text(f.query)
        if q_norm:
            pool = [
                g for g in pool
                if g.id is not None and q_norm in self._search_index.get(g.id, "")
            ]

        if f.sort_by == "recent":
            pool.sort(key=lambda g: (g.last_played_at or "", g.added_at or ""), reverse=True)
        elif f.sort_by == "title_asc":
            pool.sort(key=lambda g: normalize_search_text(g.title))
        elif f.sort_by == "title_desc":
            pool.sort(key=lambda g: normalize_search_text(g.title), reverse=True)
        elif f.sort_by == "playtime":
            pool.sort(key=lambda g: (g.total_playtime_seconds, g.play_count), reverse=True)
        elif f.sort_by == "rating":
            pool.sort(key=lambda g: (g.rating, g.total_playtime_seconds), reverse=True)
        elif f.sort_by == "size_desc":
            pool.sort(key=lambda g: (int(g.install_size_bytes or 0), g.total_playtime_seconds), reverse=True)
        elif f.sort_by == "added":
            pool.sort(key=lambda g: g.added_at or "", reverse=True)

        # Stable pin-to-top pass (preserves active sort order within pinned & unpinned groups)
        pool.sort(key=lambda g: 0 if g.is_pinned else 1)

        self._filtered_games = pool
        self._heading_lbl.setText(heading)
        self._count_lbl.setText(f"{len(pool)} trò chơi")
        self._render_games()

    def _render_games(self) -> None:
        if not self._filtered_games:
            has_any = len(self._games_cache) > 0
            active_folder = self._get_folder(self._filter.folder_id)
            if active_folder is not None and not self._filter.query.strip():
                self._empty_state.set_mode(filter_empty=True, folder_name=active_folder.name)
            else:
                self._empty_state.set_mode(filter_empty=has_any)
            self._stack.setCurrentIndex(2)
            return

        running_ids = self.launcher.running_game_ids()
        running_map = {gid: self.launcher.get_elapsed_seconds(gid) for gid in running_ids}

        if self._view_mode == "list":
            self.list_view.selected_game_id = self._selected_game_id
            self.list_view.set_games(self._filtered_games, running_map=running_map)
            self._stack.setCurrentIndex(1)
        else:
            self.grid_view.selected_game_id = self._selected_game_id
            self.grid_view.set_games(self._filtered_games, running_map=running_map)
            self._stack.setCurrentIndex(0)

    # ---------- Auto-Fetch Missing Artwork ----------
    def _fetch_missing_artwork(self) -> None:
        if self._art_worker and self._art_worker.isRunning():
            return
        targets = [
            g for g in self._games_cache
            if not g.is_hidden and not has_image_file(g.cover_path)
        ]
        if not targets:
            self.show_toast("Tất cả game đều đã có ảnh bìa đầy đủ!", "success")
            return
        self._btn_fetch_missing.setEnabled(False)
        self._btn_fetch_missing.setText(f"Đang tải 0/{len(targets)}...")
        self._btn_fetch_missing.show()
        self._art_worker = _AutoArtWorker(targets, db=self.db)
        self._art_worker.progress.connect(
            lambda done, total, title: self._btn_fetch_missing.setText(f"Đang tải {done}/{total}...")
        )
        self._art_worker.item_updated.connect(self._on_auto_art_item)
        self._art_worker.finished_all.connect(self._on_auto_art_finished)
        self._art_worker.start()

    def _on_auto_art_item(self, game_id: int, cover: str, hero: str) -> None:
        g = self.db.get_game(game_id)
        if not g:
            return
        if cover:
            g.cover_path = cover
            get_pixmap_cache().invalidate(cover)
        if hero:
            g.hero_path = hero
            get_pixmap_cache().invalidate(hero)
        self.db.update_game(g)
        cached = self._get_game(game_id)
        if cached:
            if cover:
                cached.cover_path = cover
            if hero:
                cached.hero_path = hero
            self.grid_view.update_game(cached)
            if self._list_view is not None:
                self._list_view.update_game(cached)
            if self._selected_game_id == game_id and self.detail_panel.isVisible():
                self.detail_panel.set_game(
                    cached,
                    running=self.launcher.is_running(game_id),
                    elapsed_seconds=self.launcher.get_elapsed_seconds(game_id),
                    folders=self._get_game_folders(game_id),
                )

    def _on_auto_art_finished(self, updated: int, total: int) -> None:
        self.reload_library()
        if updated > 0:
            self.show_toast(f"Đã tự động tải ảnh bìa cho {updated}/{total} game!", "success")
        else:
            self.show_toast("Không tìm thêm được ảnh mới (kiểm tra kết nối mạng).", "info")

    # ---------- Filter Slots ----------
    def _on_sidebar_filter(self, kind: str, value) -> None:
        self._filter.platform = None
        self._filter.tag = None
        self._filter.folder_id = None
        if kind == "collection":
            self._filter.collection = str(value)
        elif kind == "folder":
            self._filter.collection = "all"
            self._filter.folder_id = int(value)
        elif kind == "platform":
            self._filter.collection = "all"
            self._filter.platform = str(value)
        elif kind == "tag":
            self._filter.collection = "all"
            self._filter.tag = str(value)
        if not (kind == "collection" and str(value) == "running"):
            self.db.set_setting("last_section_kind", kind)
            self.db.set_setting("last_section_value", value)
        self._apply_filter_and_render()

    def _open_launchers_hub(self) -> None:
        self._filter.platform = None
        self._filter.tag = None
        self._filter.folder_id = None
        self._filter.collection = "launchers"
        self.sidebar.select_collection("launchers")
        self._apply_filter_and_render()

    def _on_search_changed(self, text: str) -> None:
        self._pending_query = text
        if not text:
            self._search_timer.stop()
            self._flush_search_filter()
        else:
            self._search_timer.start()

    def _flush_search_filter(self) -> None:
        self._filter.query = self._pending_query
        if self._filter.collection in ("launchers", "stats", "friends", "media", "storage"):
            self._filter.collection = "all"
            self.sidebar.select_collection("all")
        self._apply_filter_and_render()

    def _on_sort_changed(self, sort_by: str) -> None:
        self._filter.sort_by = sort_by
        self.db.set_setting("sort_by", sort_by)
        self._apply_filter_and_render()

    def _on_view_mode_changed(self, mode: str) -> None:
        self._view_mode = mode
        self.db.set_setting("view_mode", mode)
        if mode == "list":
            self._btn_list.setChecked(True)
            self._size_group.setVisible(False)
        else:
            self._btn_grid.setChecked(True)
            self._size_group.setVisible(True)
        self._render_games()

    def _on_card_size_changed(self, size_key: str) -> None:
        self._card_size = size_key
        self.db.set_setting("card_size", size_key)
        self.grid_view.set_card_size(size_key)

    def _reset_filters(self) -> None:
        self.topbar.search_input.clear()
        self._filter.collection = "all"
        self._filter.platform = None
        self._filter.tag = None
        self._filter.folder_id = None
        self._filter.status_filter = None
        self._filter.min_rating = 0
        self._filter.unassigned_only = False
        self._filter.query = ""
        if hasattr(self, "_smart_chip_btns"):
            for k, btn in self._smart_chip_btns.items():
                btn.setChecked(k == "all")
        self._sync_smart_filter_badge()
        self.sidebar.select_collection("all")
        self._apply_filter_and_render()

    # ---------- Custom Game Folders Actions ----------
    def _open_create_folder(self, initial_game_id: Optional[int] = None) -> None:
        from .dialogs.folder_dialog import FolderEditorDialog

        init_ids = {initial_game_id} if initial_game_id is not None else set()
        dlg = FolderEditorDialog(
            all_games=self._games_cache,
            folder=None,
            selected_game_ids=init_ids,
            existing_names={f.name for f in self._folders_cache},
            parent=self,
        )
        if dlg.exec_() and dlg.result_folder is not None:
            created = self.db.add_folder(dlg.result_folder)
            if created.id is not None:
                self.db.set_folder_games(created.id, dlg.result_game_ids)
                if initial_game_id is None:
                    self._filter.collection = "all"
                    self._filter.platform = None
                    self._filter.tag = None
                    self._filter.folder_id = created.id
                    self.sidebar.select_folder(created.id)
            self.reload_library()
            self.show_toast(
                f"Đã tạo thư mục '{created.name}' ({len(dlg.result_game_ids)} trò chơi)!",
                "success",
            )

    def _open_edit_folder(self, folder_id: int) -> None:
        from .dialogs.folder_dialog import FolderEditorDialog

        folder = self.db.get_folder(folder_id)
        if not folder:
            return
        cur_ids = self.db.get_folder_game_ids(folder_id)
        dlg = FolderEditorDialog(
            all_games=self._games_cache,
            folder=folder,
            selected_game_ids=cur_ids,
            existing_names={f.name for f in self._folders_cache},
            parent=self,
        )
        if dlg.exec_() and dlg.result_folder is not None:
            self.db.update_folder(dlg.result_folder)
            self.db.set_folder_games(folder_id, dlg.result_game_ids)
            self.reload_library()
            self.show_toast(
                f"Đã cập nhật thư mục '{dlg.result_folder.name}' ({len(dlg.result_game_ids)} trò chơi)",
                "success",
            )

    def _open_folder_manager(self, initial_folder_id: Optional[int] = None) -> None:
        from .dialogs.folder_dialog import FolderManagerDialog

        dlg = FolderManagerDialog(
            self.db,
            initial_folder_id=(initial_folder_id if initial_folder_id is not None else self._filter.folder_id),
            parent=self,
        )
        dlg.folders_changed.connect(self.reload_library)
        dlg.exec_()
        self.reload_library()

    def _delete_folder(self, folder_id: int) -> None:
        folder = self._get_folder(folder_id) or self.db.get_folder(folder_id)
        if not folder:
            return
        ans = QMessageBox.question(
            self,
            "Xóa thư mục",
            f"Xóa thư mục '{folder.name}'?\n(Các trò chơi bên trong vẫn được giữ nguyên trong 'Tất cả game'.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            from ..supabase_sync import record_cloud_tombstone

            record_cloud_tombstone(self.db, "folders", folder.name)
            self.db.delete_folder(folder_id)
            if self._filter.folder_id == folder_id:
                self._filter.folder_id = None
                self._filter.collection = "all"
                self.sidebar.select_collection("all")
            self.reload_library()
            self.show_toast(f"Đã xóa thư mục '{folder.name}'", "info")

    def _toggle_game_in_folder(self, game_id: int, folder_id: int) -> None:
        folder = self._get_folder(folder_id)
        game = self._get_game(game_id)
        if not folder or not game:
            return
        if game_id in self._folder_games_map.get(folder_id, set()):
            self.db.remove_game_from_folder(game_id, folder_id)
            self.show_toast(f"Đã gỡ '{game.title}' khỏi '{folder.name}'", "info")
        else:
            self.db.add_game_to_folder(game_id, folder_id)
            self.show_toast(f"Đã thêm '{game.title}' vào '{folder.name}'", "success")
        self.reload_library()

    def _remove_game_from_folder(self, game_id: int, folder_id: int) -> None:
        folder = self._get_folder(folder_id)
        game = self._get_game(game_id)
        self.db.remove_game_from_folder(game_id, folder_id)
        self.reload_library()
        if folder and game:
            self.show_toast(f"Đã gỡ '{game.title}' khỏi '{folder.name}'", "info")

    def _populate_folder_menu(self, menu: QMenu, game_id: int) -> None:
        from .dialogs.folder_dialog import make_color_dot_icon

        if self._folders_cache:
            for f in self._folders_cache:
                if f.id is None:
                    continue
                act = QAction(make_color_dot_icon(f.color, 10), f.name.replace("&", "&&"), menu)
                act.setCheckable(True)
                act.setChecked(game_id in self._folder_games_map.get(f.id, set()))
                act.triggered.connect(
                    lambda checked=False, gid=game_id, fid=f.id: self._toggle_game_in_folder(gid, fid)
                )
                menu.addAction(act)
            menu.addSeparator()

        a_new = QAction("+ Tạo thư mục mới và thêm game này...", menu)
        a_new.triggered.connect(lambda: self._open_create_folder(initial_game_id=game_id))
        menu.addAction(a_new)

        a_mgr = QAction("Quản lý thư mục...", menu)
        a_mgr.triggered.connect(lambda: self._open_folder_manager())
        menu.addAction(a_mgr)

    def _show_game_folder_menu(self, game_id: int) -> None:
        menu = QMenu(self)
        self._populate_folder_menu(menu, game_id)
        menu.exec_(QCursor.pos())

    def _open_folder_from_palette(self, folder_id: int) -> None:
        if self._get_folder(folder_id) is None:
            return
        self.show_and_raise()
        self._filter.platform = None
        self._filter.tag = None
        self._filter.collection = "all"
        self._filter.folder_id = folder_id
        self.sidebar.select_folder(folder_id)
        self._apply_filter_and_render()

    def _move_folder(self, folder_id: int, delta: int) -> None:
        ordered = [f.id for f in self._folders_cache if f.id is not None]
        if folder_id not in ordered:
            return
        idx = ordered.index(folder_id)
        new_idx = idx + delta
        if not (0 <= new_idx < len(ordered)):
            return
        ordered[idx], ordered[new_idx] = ordered[new_idx], ordered[idx]
        self.db.reorder_folders(ordered)
        self.reload_library()

    def _on_game_dropped_on_folder(self, game_id: int, folder_id: int) -> None:
        game = self._get_game(game_id)
        folder = self._get_folder(folder_id)
        if not game or not folder:
            return
        if game_id in self._folder_games_map.get(folder_id, set()):
            self.show_toast(f"'{game.title}' đã có sẵn trong '{folder.name}'", "info")
            return
        self.db.add_game_to_folder(game_id, folder_id)
        self.reload_library()
        self.show_toast(f"Đã kéo '{game.title}' vào thư mục '{folder.name}'!", "success")

    # ---------- Playtime Statistics, Achievements, Telemetry & Wrapped ----------
    def _refresh_stats_view(self) -> None:
        from ..achievements import evaluate_achievements

        summary = self.db.get_playtime_summary()
        daily = self.db.get_daily_playtime(self._stats_days)
        top_games = self.db.get_top_games_by_playtime(limit=8)
        breakdown = self.db.get_platform_playtime_breakdown()
        history = self.db.get_recent_play_history(limit=40)
        sessions = self.db.list_all_play_sessions(limit=500)
        achs = evaluate_achievements(self._games_cache, sessions, friends_count=self._last_friends_count)
        tel_rows = self.db.get_game_telemetry_summary(limit=8)
        sv = self.stats_view
        sv.set_data(summary, daily, top_games, breakdown, history, days=self._stats_days)
        sv.set_extras(achs, tel_rows)

    def _export_wrapped_card(self) -> None:
        from ..achievements import render_wrapped_card_png

        fp, _ = QFileDialog.getSaveFileName(
            self, "Lưu Thẻ Game thủ Nexus", "nexus_gamer_card.png", "Ảnh PNG (*.png)"
        )
        if not fp:
            return
        try:
            out = render_wrapped_card_png(self.db, Path(fp), friends_count=self._last_friends_count)
            self.show_toast(f"Đã xuất Thẻ Game thủ: {out.name}", "success")
            open_folder_in_explorer(str(out))
        except Exception as exc:
            self.show_toast(f"Không xuất được ảnh thẻ: {exc}", "error")

    def _on_session_telemetry_ready(self, game_id: int, summary: dict) -> None:
        if int(summary.get("samples") or 0) <= 0:
            return
        g = self._get_game(game_id)
        name = g.title if g else "game"
        cpu = float(summary.get("avg_cpu") or 0.0)
        ram = float(summary.get("peak_ram_pct") or 0.0)
        parts = [f"CPU TB {cpu:.0f}%", f"RAM đỉnh {ram:.0f}%"]
        drain = summary.get("battery_drain")
        if drain is not None and int(drain) > 0:
            parts.append(f"Pin -{int(drain)}%")
        self.show_toast(f"Thống kê phiên {name}: " + " • ".join(parts), "info", 4200)

    def _on_stats_range_changed(self, days: int) -> None:
        self._stats_days = days
        self._refresh_stats_view()

    def _delete_play_session(self, session_id: int) -> None:
        ans = QMessageBox.question(
            self,
            "Xóa phiên chơi",
            "Xóa phiên chơi này khỏi lịch sử?\n(Thời lượng tương ứng sẽ được trừ khỏi tổng giờ chơi của game.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            if self.db.delete_play_session(session_id):
                self.reload_library()
                self.show_toast("Đã xóa phiên chơi khỏi lịch sử.", "info")

    # ---------- Game Launchers Actions ----------
    def _open_launcher_app(self, launcher_id: int) -> None:
        app = self._get_launcher(launcher_id)
        if not app:
            return
        ltype = (app.launch_type or "exe").lower()
        exe = (app.executable_path or "").strip()
        try:
            if ltype == "exe":
                p = Path(exe)
                if not p.is_file():
                    self.show_toast(f"Không tìm thấy tệp Launcher: {exe}", "error")
                    return
                cmd = [str(p)]
                if app.launch_args.strip():
                    try:
                        cmd.extend(shlex.split(app.launch_args, posix=False))
                    except ValueError:
                        cmd.append(app.launch_args.strip())
                cwd = app.working_dir if app.working_dir and Path(app.working_dir).is_dir() else str(p.parent)
                subprocess.Popen(cmd, cwd=cwd)
            elif ltype in ("uri", "lnk"):
                os.startfile(exe)
            elif ltype == "uwp":
                subprocess.Popen(["explorer.exe", exe])
            else:
                self.show_toast(f"Kiểu khởi chạy không hỗ trợ: {ltype}", "error")
                return
            self.db.record_launcher_open(launcher_id)
            self.reload_library()
            self.show_toast(f"Đang mở {app.name}...", "success")
        except Exception as exc:
            self.show_toast(f"Không thể mở {app.name}: {exc}", "error")

    def _scan_installed_launchers(self) -> None:
        if self._launcher_scan_worker and self._launcher_scan_worker.isRunning():
            return
        self.show_toast("Đang quét các trình khởi chạy trên laptop...", "info")
        self._launcher_scan_worker = _LauncherScanWorker()
        self._launcher_scan_worker.finished_scan.connect(self._on_launchers_scanned)
        self._launcher_scan_worker.start()

    def _on_launchers_scanned(self, found: list) -> None:
        added = 0
        for d in found:
            if self.db.find_duplicate_launcher(d.executable_path, d.launch_args, d.name):
                continue
            icon_out = ""
            if d.icon_path and Path(d.icon_path).is_file():
                icon_out = extract_exe_icon(d.icon_path, ICONS_DIR) or ""
            self.db.add_launcher(
                GameLauncherApp(
                    name=d.name,
                    category=d.category,
                    launch_type=d.launch_type,
                    executable_path=d.executable_path,
                    launch_args=d.launch_args,
                    working_dir=d.working_dir,
                    icon_path=icon_out,
                    accent_color=d.accent_color,
                    is_pinned=d.is_pinned,
                )
            )
            added += 1
        self.reload_library()
        if added > 0:
            self.show_toast(f"Đã tìm thấy & thêm {added} trình khởi chạy!", "success")
        else:
            self.show_toast("Tất cả trình khởi chạy trên máy đều đã có trong danh sách.", "info")

    def _open_add_launcher(self) -> None:
        from .dialogs.launcher_editor import LauncherEditorDialog

        dlg = LauncherEditorDialog(None, self)
        if dlg.exec_() and dlg.result_launcher:
            saved = self.db.add_launcher(dlg.result_launcher)
            self.reload_library()
            self.show_toast(f"Đã thêm launcher '{saved.name}'!", "success")

    def _open_edit_launcher(self, launcher_id: int) -> None:
        from .dialogs.launcher_editor import LauncherEditorDialog

        app = self._get_launcher(launcher_id)
        if not app:
            return
        dlg = LauncherEditorDialog(app, self)
        if dlg.exec_() and dlg.result_launcher:
            self.db.update_launcher(dlg.result_launcher)
            self.reload_library()
            self.show_toast(f"Đã cập nhật '{dlg.result_launcher.name}'", "success")

    def _toggle_pin_launcher(self, launcher_id: int) -> None:
        app = self._get_launcher(launcher_id)
        if not app:
            return
        app.is_pinned = not app.is_pinned
        self.db.update_launcher(app)
        self.reload_library()
        self.show_toast(
            f"Đã ghim '{app.name}' lên thanh nhanh" if app.is_pinned else f"Đã bỏ ghim '{app.name}'",
            "info",
        )

    def _open_launcher_folder(self, launcher_id: int) -> None:
        app = self._get_launcher(launcher_id)
        if not app:
            return
        target = app.working_dir or app.executable_path
        if not open_folder_in_explorer(target):
            self.show_toast("Không tìm thấy thư mục cài đặt Launcher.", "error")

    def _delete_launcher(self, launcher_id: int) -> None:
        app = self._get_launcher(launcher_id)
        if not app:
            return
        ans = QMessageBox.question(
            self,
            "Xóa trình khởi chạy",
            f"Xóa '{app.name}' khỏi Nexus?\n(Ứng dụng gốc trên máy vẫn được giữ nguyên.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            from ..supabase_sync import compute_launcher_key, record_cloud_tombstone

            record_cloud_tombstone(self.db, "launchers", compute_launcher_key(app))
            self.db.delete_launcher(launcher_id)
            self.reload_library()
            self.show_toast(f"Đã xóa '{app.name}'", "info")

    # ---------- Game Selection & Actions ----------
    def _select_game(self, game_id: int) -> None:
        self._selected_game_id = game_id
        self.grid_view.set_selected_id(game_id)
        if self._list_view is not None:
            self._list_view.set_selected_id(game_id)

        g = self._get_game(game_id)
        if g:
            self.detail_panel.set_game(
                g,
                running=self.launcher.is_running(game_id),
                elapsed_seconds=self.launcher.get_elapsed_seconds(game_id),
                folders=self._get_game_folders(game_id),
            )

    def _close_detail_panel(self) -> None:
        self.detail_panel.release_memory()
        self.detail_panel.hide()
        self._selected_game_id = None
        self.grid_view.set_selected_id(None)
        if self._list_view is not None:
            self._list_view.set_selected_id(None)

    def _launch_game(self, game_id: int) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        if self.launcher.is_running(game_id):
            self._select_game(game_id)
            return
        # Smart Laptop Guard (non-blocking warning toast)
        warn_msg = self._check_laptop_launch_warning()
        ok = self.launcher.launch_game(g)
        if ok:
            if warn_msg:
                self.show_toast(warn_msg, "info", 4500)
            if self.db.get_setting("minimize_to_tray_on_launch", True):
                self.hide()
                self.tray.notify("Nexus Game Launcher", warn_msg or f"Đang mở {g.title}...")

    def _check_laptop_launch_warning(self) -> str:
        notes: list[str] = []
        try:
            if self.db.get_setting("battery_warning_enabled", True):
                batt = psutil.sensors_battery()
                thr = int(self.db.get_setting("battery_warning_threshold", 20) or 20)
                if batt is not None and not batt.power_plugged and batt.percent <= thr:
                    notes.append(f"Pin còn {int(round(batt.percent))}% chưa cắm sạc")
        except Exception:
            pass
        try:
            if self.db.get_setting("ram_warning_enabled", True):
                ram_pct = psutil.virtual_memory().percent
                thr_r = int(self.db.get_setting("ram_warning_threshold", 85) or 85)
                if ram_pct >= thr_r:
                    notes.append(f"RAM đang dùng {int(round(ram_pct))}%")
        except Exception:
            pass
        return ("Lưu ý laptop: " + " • ".join(notes)) if notes else ""

    def _set_game_status(self, game_id: int, status_key: str) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        g.completion_status = status_key
        self.db.update_game(g)
        label = COMPLETION_STATUSES.get(status_key, {}).get("label", status_key)
        self.reload_library()
        self.show_toast(f"Đã đặt trạng thái '{g.title}' → {label}", "info")

    # ---------- Multi-Select & Bulk Operations ----------
    def _on_multi_mode_toggled(self, checked: bool) -> None:
        self.grid_view.set_multi_select_mode(checked)
        self._sync_bulk_bar()

    def _on_multi_selection_changed(self, ids: list) -> None:
        self._sync_bulk_bar(len(ids))

    def _sync_bulk_bar(self, count: Optional[int] = None) -> None:
        n = count if count is not None else len(self.grid_view.multi_selected_ids)
        self._bulk_count_lbl.setText(f"Đã chọn {n} trò chơi")
        show = bool(self.grid_view.multi_select_mode or n > 0)
        self._bulk_bar_widget.setVisible(show)

    def _exit_multi_select(self) -> None:
        self._btn_multi_select.blockSignals(True)
        self._btn_multi_select.setChecked(False)
        self._btn_multi_select.blockSignals(False)
        self.grid_view.set_multi_select_mode(False)
        self._bulk_bar_widget.hide()

    def _bulk_folder_menu(self, anchor_btn: QPushButton) -> None:
        ids = sorted(self.grid_view.multi_selected_ids)
        if not ids:
            self.show_toast("Hãy chọn ít nhất 1 trò chơi trước.", "info")
            return
        from .dialogs.folder_dialog import make_color_dot_icon

        menu = QMenu(self)
        if self._folders_cache:
            for f in self._folders_cache:
                if f.id is None:
                    continue
                act = QAction(make_color_dot_icon(f.color, 10), f.name.replace("&", "&&"), menu)
                act.triggered.connect(lambda checked=False, fid=f.id, fn=f.name: self._apply_bulk_folder(ids, fid, fn))
                menu.addAction(act)
        else:
            empty = QAction("(Chưa có thư mục nào)", menu)
            empty.setEnabled(False)
            menu.addAction(empty)
        menu.exec_(anchor_btn.mapToGlobal(anchor_btn.rect().bottomLeft()))

    def _apply_bulk_folder(self, game_ids: list[int], folder_id: int, folder_name: str) -> None:
        cnt = self.db.bulk_add_to_folder(game_ids, folder_id)
        self._exit_multi_select()
        self.reload_library()
        self.show_toast(f"Đã thêm {cnt} game vào thư mục '{folder_name}'!", "success")

    def _bulk_status_menu(self, anchor_btn: QPushButton) -> None:
        ids = sorted(self.grid_view.multi_selected_ids)
        if not ids:
            self.show_toast("Hãy chọn ít nhất 1 trò chơi trước.", "info")
            return
        menu = QMenu(self)
        for skey, sinfo in COMPLETION_STATUSES.items():
            act = QAction(sinfo["label"], menu)
            act.triggered.connect(lambda checked=False, k=skey, lbl=sinfo["label"]: self._apply_bulk_status(ids, k, lbl))
            menu.addAction(act)
        menu.exec_(anchor_btn.mapToGlobal(anchor_btn.rect().bottomLeft()))

    def _apply_bulk_status(self, game_ids: list[int], status_key: str, label: str) -> None:
        cnt = self.db.bulk_update_status(game_ids, status_key)
        self._exit_multi_select()
        self.reload_library()
        self.show_toast(f"Đã đổi trạng thái {cnt} game → {label}", "success")

    def _bulk_hide_selected(self) -> None:
        ids = sorted(self.grid_view.multi_selected_ids)
        if not ids:
            self.show_toast("Hãy chọn ít nhất 1 trò chơi trước.", "info")
            return
        cnt = self.db.bulk_set_hidden(ids, True)
        self._exit_multi_select()
        self.reload_library()
        self.show_toast(f"Đã ẩn {cnt} trò chơi.", "info")

    def _on_game_started(self, game_id: int, title: str) -> None:
        thr_list = parse_exe_name_list(str(self.db.get_setting("game_mode_throttle_list", "")))
        actions = self.game_mode.on_game_started(
            enable_power_boost=bool(self.db.get_setting("game_mode_power_boost", False)),
            allow_on_battery=bool(self.db.get_setting("game_mode_on_battery", False)),
            enable_ram_trim=bool(self.db.get_setting("game_mode_trim_ram", True)),
            enable_app_throttle=bool(self.db.get_setting("game_mode_throttle_apps", False)),
            throttle_exe_names=thr_list,
        )
        self.discord_rpc.set_playing(title)
        if os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
            self._send_presence_heartbeat()
            self._reschedule_social_poll()
        note = f" ({', '.join(actions)})" if actions else ""
        self.show_toast(f"Đang khởi chạy {title}...{note}", "success")
        self.grid_view.set_running_state(game_id, True, 0)
        if self._list_view is not None:
            self._list_view.set_running_state(game_id, True, 0)
        if self._selected_game_id == game_id:
            self.detail_panel.set_running_state(True, 0)
        if bool(self.db.get_setting("auto_hibernate_while_playing", True)):
            self.hibernate_memory()
        self.reload_library(schedule_sync=False)

    def _on_game_stopped(self, game_id: int, duration: int) -> None:
        self._reminded_milestones.pop(game_id, None)
        self.grid_view.set_running_state(game_id, False, 0)
        if self._list_view is not None:
            self._list_view.set_running_state(game_id, False, 0)
        restored = False
        if not self.launcher.running_game_ids():
            restored = self.game_mode.on_all_games_stopped()
            self.discord_rpc.clear()
        if os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
            self._send_presence_heartbeat()
            self._reschedule_social_poll()
        self.reload_library()
        g = self._get_game(game_id)
        if g and g.save_dir and duration >= 30 and self.db.get_setting("auto_backup_saves", True):
            c_raw = str(self.db.get_setting("cloud_sync_dir", "") or "").strip()
            c_dir = Path(c_raw) if (c_raw and self.db.get_setting("cloud_sync_enabled", False)) else None
            self._save_backup_worker = _SaveBackupWorker(g, c_dir)
            self._save_backup_worker.start()
        if g and duration >= 60:
            extra = " • Đã khôi phục Power Plan" if restored else ""
            self.show_toast(f"Đã lưu phiên chơi {g.title} ({duration // 60} phút){extra}", "info")

    def _check_play_reminder(self, game_id: int, elapsed: int) -> Optional[str]:
        interval_min = int(self.db.get_setting("play_reminder_minutes", 0) or 0)
        if interval_min <= 0 or elapsed <= 0:
            return None
        interval_sec = interval_min * 60
        milestone = elapsed // interval_sec
        if milestone <= 0 or milestone <= self._reminded_milestones.get(game_id, 0):
            return None
        self._reminded_milestones[game_id] = milestone
        total_min = milestone * interval_min
        g = self._get_game(game_id)
        name = g.title if g else "game"
        msg = f"Bạn đã chơi {name} liên tục {total_min} phút — nhớ nghỉ mắt và uống nước nhé!"
        self.tray.notify("Nhắc nghỉ ngơi — Nexus", msg)
        if self.isVisible():
            self.show_toast(msg, "info", 4500)
        return msg

    def _on_playtime_tick(self, game_id: int, elapsed: int) -> None:
        self.grid_view.set_running_state(game_id, True, elapsed)
        if self._list_view is not None:
            self._list_view.set_running_state(game_id, True, elapsed)
        if self._selected_game_id == game_id:
            self.detail_panel.set_running_state(True, elapsed)
        self._check_play_reminder(game_id, elapsed)

    def _on_launch_failed(self, game_id: int, msg: str) -> None:
        self.show_and_raise()
        self.show_toast(msg, "error", 4000)

    def _toggle_favorite(self, game_id: int) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        g.is_favorite = not g.is_favorite
        self.db.update_game(g)
        self.show_toast(
            f"Đã thêm '{g.title}' vào Yêu thích" if g.is_favorite else f"Đã bỏ Yêu thích '{g.title}'",
            "info",
        )
        self.reload_library()

    def _toggle_pin_game(self, game_id: int) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        g.is_pinned = not g.is_pinned
        self.db.update_game(g)
        self.show_toast(
            f"Đã ghim '{g.title}' lên đầu danh sách!" if g.is_pinned else f"Đã bỏ ghim '{g.title}'",
            "success" if g.is_pinned else "info",
        )
        self.reload_library()

    def _on_detail_artwork_dropped(self, game_id: int, img_path: str) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        copied = cache_image_copy(img_path, COVERS_DIR, max_size=(900, 1350), prefix=f"drop_{game_id}_cov")
        if not copied:
            self.show_toast("Không đọc được ảnh đã kéo thả.", "error")
            return
        if g.cover_path:
            get_pixmap_cache().invalidate(g.cover_path)
        get_pixmap_cache().invalidate(copied)
        g.cover_path = copied
        self.db.update_game(g)
        self.reload_library()
        self.show_toast(f"Đã đổi ảnh bìa mới cho '{g.title}'!", "success")

    def _set_rating(self, game_id: int, rating: int) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        g.rating = rating
        self.db.update_game(g)
        self.reload_library()

    def _set_notes(self, game_id: int, notes: str) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        g.notes = notes
        self.db.update_game(g)
        self._schedule_cloud_sync()

    def _set_tags(self, game_id: int, tags: list[str]) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        g.tags = tags
        self.db.update_game(g)
        self.reload_library()

    def _toggle_hide_game(self, game_id: int) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        g.is_hidden = not g.is_hidden
        self.db.update_game(g)
        self.show_toast(
            f"Đã ẩn '{g.title}'" if g.is_hidden else f"Đã hiện lại '{g.title}'", "info"
        )
        if g.is_hidden and self._filter.collection != "hidden":
            self.detail_panel.hide()
            self._selected_game_id = None
            self.grid_view.set_selected_id(None)
        self.reload_library()

    def _open_game_folder(self, game_id: int) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        target = g.install_dir or g.working_dir or g.executable_path
        if not open_folder_in_explorer(target):
            self.show_toast("Không tìm thấy thư mục cài đặt game.", "error")

    def _delete_game(self, game_id: int) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        ans = QMessageBox.question(
            self,
            "Xóa khỏi thư viện",
            f"Xóa '{g.title}' khỏi Nexus Launcher?\n(Tệp game gốc trên laptop vẫn được giữ nguyên.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            from ..supabase_sync import compute_game_key, record_cloud_tombstone

            record_cloud_tombstone(self.db, "games", compute_game_key(g))
            self.db.delete_game(game_id)
            if self._selected_game_id == game_id:
                self._selected_game_id = None
                self.detail_panel.hide()
                self.grid_view.set_selected_id(None)
            self.show_toast(f"Đã xóa '{g.title}' khỏi danh sách", "info")
            self.reload_library()

    def _show_context_menu(self, game_id: int, global_pos: QPoint) -> None:
        g = self._get_game(game_id)
        if not g:
            return
        menu = QMenu(self)
        if self.launcher.is_running(game_id):
            a_stop = QAction("■  Dừng theo dõi phiên chơi", menu)
            a_stop.triggered.connect(lambda: self.launcher.stop_tracking(game_id))
            menu.addAction(a_stop)
        else:
            a_play = QAction("▶  Chơi ngay", menu)
            a_play.triggered.connect(lambda: self._launch_game(game_id))
            menu.addAction(a_play)

        a_fav = QAction("★  Bỏ Yêu thích" if g.is_favorite else "☆  Thêm vào Yêu thích", menu)
        a_fav.triggered.connect(lambda: self._toggle_favorite(game_id))
        menu.addAction(a_fav)

        a_pin = QAction("Bỏ ghim đầu" if g.is_pinned else "Ghim lên đầu danh sách", menu)
        a_pin.triggered.connect(lambda: self._toggle_pin_game(game_id))
        menu.addAction(a_pin)

        a_folder = QAction("Mở thư mục cài đặt", menu)
        a_folder.triggered.connect(lambda: self._open_game_folder(game_id))
        menu.addAction(a_folder)

        fld_menu = QMenu("Thư mục", menu)
        self._populate_folder_menu(fld_menu, game_id)
        menu.addMenu(fld_menu)

        if self._filter.folder_id is not None:
            active_folder = self._get_folder(self._filter.folder_id)
            if active_folder is not None and active_folder.id is not None:
                safe_fname = active_folder.name.replace("&", "&&")
                a_rem_f = QAction(f"Gỡ khỏi thư mục '{safe_fname}'", menu)
                a_rem_f.triggered.connect(
                    lambda gid=game_id, fid=active_folder.id: self._remove_game_from_folder(gid, fid)
                )
                menu.addAction(a_rem_f)

        menu.addSeparator()
        a_art = QAction("Đổi / Tìm ảnh bìa online", menu)
        a_art.triggered.connect(lambda: self._open_artwork_for_game(game_id))
        menu.addAction(a_art)

        a_edit = QAction("Chỉnh sửa thông tin", menu)
        a_edit.triggered.connect(lambda: self._open_edit_game(game_id))
        menu.addAction(a_edit)

        a_hide = QAction("Hiện lại game" if g.is_hidden else "Ẩn game", menu)
        a_hide.triggered.connect(lambda: self._toggle_hide_game(game_id))
        menu.addAction(a_hide)

        menu.addSeparator()
        a_del = QAction("Xóa khỏi thư viện", menu)
        a_del.triggered.connect(lambda: self._delete_game(game_id))
        menu.addAction(a_del)

        menu.exec_(global_pos)

    # ---------- Lazy-Loaded Dialogs ----------
    def _open_add_game(self) -> None:
        from .dialogs.game_editor import GameEditorDialog

        init_fids = [self._filter.folder_id] if self._filter.folder_id is not None else []
        dlg = GameEditorDialog(
            None,
            self,
            all_folders=self._folders_cache,
            selected_folder_ids=init_fids,
            available_launchers=self._launchers_cache,
        )
        if dlg.exec_() and dlg.result_game:
            saved = self.db.add_game(dlg.result_game)
            if saved.id is not None and dlg.selected_folder_ids:
                self.db.set_game_folders(saved.id, dlg.selected_folder_ids)
            self.reload_library()
            if saved.id is not None:
                self._select_game(saved.id)
            self.show_toast(f"Đã thêm '{saved.title}'", "success")

    def _open_edit_game(self, game_id: int) -> None:
        from .dialogs.game_editor import GameEditorDialog

        g = self._get_game(game_id)
        if not g:
            return
        cur_fids = self.db.get_game_folder_ids(game_id)
        dlg = GameEditorDialog(
            g,
            self,
            all_folders=self._folders_cache,
            selected_folder_ids=cur_fids,
            available_launchers=self._launchers_cache,
        )
        if dlg.exec_() and dlg.result_game:
            self.db.update_game(dlg.result_game)
            self.db.set_game_folders(game_id, dlg.selected_folder_ids)
            if dlg.result_game.cover_path:
                get_pixmap_cache().invalidate(dlg.result_game.cover_path)
            self.reload_library()
            self._select_game(game_id)
            self.show_toast(f"Đã cập nhật '{dlg.result_game.title}'", "success")

    def _open_artwork_for_game(self, game_id: int) -> None:
        from .dialogs.artwork_dialog import ArtworkDialog

        g = self._get_game(game_id)
        if not g:
            return
        can_reset_icon = (g.launch_type or "exe").lower() == "exe" and bool(g.executable_path)
        dlg = ArtworkDialog(g.title, self, has_exe_icon=can_reset_icon)
        if dlg.exec_():
            if dlg.use_exe_icon:
                if g.cover_path:
                    get_pixmap_cache().invalidate(g.cover_path)
                g.cover_path = ""
                new_icon = extract_exe_icon(g.executable_path, ICONS_DIR)
                if new_icon:
                    g.icon_path = new_icon
                    get_pixmap_cache().invalidate(new_icon)
                self.db.update_game(g)
                self.reload_library()
                self.show_toast(f"Đã đặt lại icon .exe gốc cho '{g.title}'", "info")
                return
            if dlg.selected_cover:
                g.cover_path = dlg.selected_cover
                get_pixmap_cache().invalidate(dlg.selected_cover)
            if dlg.selected_hero:
                g.hero_path = dlg.selected_hero
                get_pixmap_cache().invalidate(dlg.selected_hero)
            self.db.update_game(g)
            self.reload_library()
            self.show_toast(f"Đã cập nhật ảnh bìa cho '{g.title}'", "success")

    def _open_game_extras(self, game_id: int) -> None:
        from .dialogs.media_saves_dialog import GameExtrasDialog

        g = self._get_game(game_id)
        if not g:
            return
        dlg = GameExtrasDialog(self.db, g, parent=self)
        dlg.game_paths_changed.connect(lambda *_: self.reload_library(schedule_sync=False))
        dlg.exec_()

    def _open_scanner(self, initial_folder: Optional[str] = None) -> None:
        from .dialogs.scanner_dialog import ScannerDialog

        dlg = ScannerDialog(self.db, initial_folder=initial_folder, auto_start=False, parent=self)
        if dlg.exec_() and dlg.imported_count > 0:
            self.reload_library()
            self.show_toast(f"Đã nhập {dlg.imported_count} trò chơi mới!", "success")
            if dlg.should_fetch_art:
                QTimer.singleShot(300, self._fetch_missing_artwork)

    def _quick_scan_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục chứa game")
        if folder:
            self._open_scanner(initial_folder=folder)

    def _open_random_picker(self) -> None:
        from .dialogs.random_dialog import RandomPickerDialog

        if not any(not g.is_hidden for g in self._games_cache):
            self.show_toast("Chưa có game nào để quay ngẫu nhiên!", "info")
            return
        dlg = RandomPickerDialog(
            self._games_cache,
            self,
            avg_session_by_game=self.db.get_average_session_seconds_by_game(),
            online_friend_games=self._last_online_friend_games,
        )
        if dlg.exec_() and dlg.launch_game_id is not None:
            self._launch_game(dlg.launch_game_id)

    def _open_settings(self) -> None:
        from .dialogs.settings_dialog import SettingsDialog

        dlg = SettingsDialog(self.db, update_result=self._update_result, parent=self)
        dlg.library_changed.connect(self.reload_library)
        dlg.theme_changed.connect(self.apply_theme)
        dlg.customize_theme_requested.connect(self._open_theme_customizer)
        dlg.hotkey_changed.connect(lambda hk: self._apply_global_hotkey(hk, notify=True))
        dlg.check_updates_requested.connect(lambda: self._open_update_dialog(force_check=True))
        dlg.open_palette_requested.connect(self._open_quick_palette)
        dlg.open_doctor_requested.connect(self._open_library_doctor)
        dlg.perf_settings_changed.connect(lambda: self._apply_performance_settings(trim_now=True))
        dlg.account_requested.connect(lambda: (self._open_account_dialog(), dlg.refresh_account_summary()))
        dlg.exec_()
        self._apply_performance_settings(trim_now=False)
        if os.environ.get("NEXUS_NO_HOTKEY") != "1":
            self._apply_screenshot_hotkey(
                str(self.db.get_setting("screenshot_hotkey", "alt+shift+s")), notify=False
            )
        if not bool(self.db.get_setting("free_games_radar_enabled", True)):
            self._free_radar_bar.hide()
        elif not self._epic_free_games and os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
            self._refresh_free_games_radar()
        self._apply_filter_and_render()

    def _open_theme_customizer(self) -> None:
        from .dialogs.theme_dialog import ThemeCustomizerDialog

        old_theme = self._theme_name
        old_colors = dict(self.db.get_setting("custom_theme_colors", {}) or {})
        old_wp = str(self.db.get_setting("wallpaper_path", "") or "")
        old_dim = int(self.db.get_setting("wallpaper_dim", 72))
        old_blur = int(self.db.get_setting("wallpaper_blur", 8))
        dlg = ThemeCustomizerDialog(
            initial_colors=old_colors,
            initial_wallpaper=old_wp,
            initial_dim=old_dim,
            initial_blur=old_blur,
            parent=self,
        )

        def _preview(cols: dict) -> None:
            set_custom_theme_colors(cols)
            self.apply_theme(CUSTOM_THEME_KEY)

        dlg.preview_changed.connect(_preview)
        dlg.wallpaper_preview_changed.connect(
            lambda p, d, b: self._refresh_wallpaper(override_path=p, override_dim=d, override_blur=b)
        )
        if dlg.exec_():
            self.db.set_setting("custom_theme_colors", dlg.result_colors)
            self.db.set_setting("wallpaper_path", dlg.result_wallpaper_path)
            self.db.set_setting("wallpaper_dim", dlg.result_wallpaper_dim)
            self.db.set_setting("wallpaper_blur", dlg.result_wallpaper_blur)
            set_custom_theme_colors(dlg.result_colors)
            self.topbar.refresh_custom_swatch()
            self.apply_theme(CUSTOM_THEME_KEY)
            self.show_toast("Đã lưu & áp dụng bộ màu và ảnh nền tùy chỉnh!", "success")
        else:
            set_custom_theme_colors(old_colors)
            self.topbar.refresh_custom_swatch()
            self.apply_theme(old_theme)
            self._refresh_wallpaper(override_path=old_wp, override_dim=old_dim, override_blur=old_blur)

    def _open_library_doctor(self) -> None:
        from .dialogs.library_doctor_dialog import LibraryDoctorDialog

        dlg = LibraryDoctorDialog(self.db, parent=self)
        dlg.library_changed.connect(self.reload_library)
        dlg.exec_()

    def _check_updates_silently(self) -> None:
        if self._update_check_worker and self._update_check_worker.isRunning():
            return
        self._update_check_worker = _UpdateCheckWorker()
        self._update_check_worker.checked.connect(lambda res: self._on_update_checked(res, notify=True))
        self._update_check_worker.start()

    def _on_update_checked(self, result, notify: bool = True) -> None:
        self._update_result = result
        if result.has_update:
            badge = result.badge_label
            tip = f"Có bản cập nhật mới ({badge}) — bấm để cập nhật & khởi động lại ngay!"
            self.sidebar.set_update_status(True, badge, tip)
            self.topbar.show_update_available(badge, tip)
            if notify:
                msg = f"Có bản cập nhật mới ({badge})! Bấm nút 'Cập nhật' ở góc trên hoặc thanh bên."
                self.show_toast(msg, "info", 4500)
                if not self.isVisible():
                    self.tray.notify("Nexus Game Launcher", msg)
        else:
            self.sidebar.set_update_status(False, f"v{APP_VERSION}")
            if not result.error:
                self.topbar.hide_update_available()

    def _on_tray_update_requested(self) -> None:
        self.show_and_raise()
        self._open_update_dialog(force_check=True)

    def _open_update_dialog(self, force_check: bool = True) -> None:
        from .dialogs.update_dialog import UpdateDialog

        dlg = UpdateDialog(
            check_result=self._update_result,
            auto_check=(force_check or self._update_result is None),
            parent=self,
        )
        dlg.check_completed.connect(lambda res: self._on_update_checked(res, notify=False))
        dlg.restart_requested.connect(self._on_update_restart)
        dlg.exec_()

    def _on_update_restart(self, need_relaunch: bool) -> None:
        if need_relaunch:
            from ..updater import relaunch_app

            relaunch_app(APP_ROOT, current_pid=os.getpid())
        self._quit_app()

    # ---------- Drag & Drop ----------
    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if not urls:
            return
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        dirs = [p for p in paths if p.is_dir()]
        files = [p for p in paths if p.is_file() and p.suffix.lower() in (".exe", ".lnk", ".url")]

        if self._filter.collection == "launchers" and files:
            lnks = [f for f in files if f.suffix.lower() == ".lnk"]
            lnk_map = resolve_lnk_batch(lnks) if lnks else {}
            added_l = 0
            for f in files:
                exe_path = str(f)
                args = ""
                wdir = str(f.parent)
                ltype = "exe"
                if f.suffix.lower() == ".lnk":
                    info = lnk_map.get(str(f))
                    if info and info.get("target") and Path(info["target"]).is_file():
                        exe_path = info["target"]
                        args = info.get("arguments", "")
                        wdir = info.get("working_dir") or str(Path(exe_path).parent)
                    else:
                        ltype = "lnk"
                elif f.suffix.lower() == ".url":
                    continue
                if self.db.find_duplicate_launcher(exe_path, args, clean_game_title(f.stem)):
                    continue
                icon_out = extract_exe_icon(exe_path, ICONS_DIR) if ltype == "exe" else ""
                self.db.add_launcher(
                    GameLauncherApp(
                        name=clean_game_title(f.stem),
                        category="client",
                        launch_type=ltype,
                        executable_path=exe_path,
                        launch_args=args,
                        working_dir=wdir,
                        icon_path=icon_out or "",
                        accent_color=get_current_theme()["accent"],
                        is_pinned=True,
                    )
                )
                added_l += 1
            if added_l > 0:
                self.reload_library()
                self.show_toast(f"Đã thêm {added_l} trình khởi chạy từ kéo thả!", "success")
            else:
                self.show_toast("Launcher này đã có sẵn trong danh sách.", "info")
            return

        added = 0
        lnks = [f for f in files if f.suffix.lower() == ".lnk"]
        lnk_map = resolve_lnk_batch(lnks) if lnks else {}

        for f in files:
            suf = f.suffix.lower()
            title = clean_game_title(f.stem)
            launch_type = "exe"
            exe_path = str(f)
            args = ""
            inst_dir = str(f.parent)
            platform = "pc"
            ext_id = ""

            if suf == ".url":
                info = parse_url_shortcut(f)
                if not info:
                    continue
                url = info["url"]
                exe_path = url
                launch_type = "uri"
                inst_dir = ""
                if "steam://" in url.lower():
                    platform = "steam"
                elif "epicgames" in url.lower():
                    platform = "epic"
                elif "uplay://" in url.lower():
                    platform = "ubisoft"
            elif suf == ".lnk":
                info = lnk_map.get(str(f))
                if info and info.get("target") and Path(info["target"]).is_file():
                    exe_path = info["target"]
                    args = info.get("arguments", "")
                    inst_dir = info.get("working_dir") or str(Path(exe_path).parent)
                else:
                    launch_type = "lnk"

            if self.db.find_duplicate(platform, ext_id, exe_path, inst_dir, args):
                continue

            icon_out = extract_exe_icon(exe_path, ICONS_DIR) if launch_type == "exe" else ""
            g = Game(
                title=title,
                sort_title=title.lower(),
                platform=platform,
                external_id=ext_id,
                launch_type=launch_type,
                executable_path=exe_path,
                launch_args=args,
                working_dir=inst_dir,
                install_dir=inst_dir,
                icon_path=icon_out or "",
            )
            saved_g = self.db.add_game(g)
            if saved_g.id is not None and self._filter.folder_id is not None:
                self.db.add_game_to_folder(saved_g.id, self._filter.folder_id)
            added += 1

        if added > 0:
            self.reload_library()
            self.show_toast(f"Đã thêm {added} trò chơi từ kéo thả!", "success")
        elif files:
            self.show_toast("Các trò chơi này đã có sẵn trong thư viện.", "info")

        if dirs:
            self._open_scanner(initial_folder=str(dirs[0]))

    # ---------- Window Lifecycle ----------
    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _cleanup_resources(self) -> None:
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self._save_window_state()
        if hasattr(self, "_periodic_update_timer"):
            self._periodic_update_timer.stop()
        if hasattr(self, "_social_poll_timer"):
            self._social_poll_timer.stop()
        if hasattr(self, "_presence_heartbeat_timer"):
            self._presence_heartbeat_timer.stop()
        if self._art_worker and self._art_worker.isRunning():
            self._art_worker.requestInterruption()
            self._art_worker.wait(500)
        if self._update_check_worker and self._update_check_worker.isRunning():
            self._update_check_worker.requestInterruption()
            self._update_check_worker.wait(500)
        if self._save_backup_worker and self._save_backup_worker.isRunning():
            self._save_backup_worker.wait(1000)
        if self._supabase_sync_worker and self._supabase_sync_worker.isRunning():
            self._supabase_sync_worker.wait(2500)
        if self._presence_worker and self._presence_worker.isRunning():
            self._presence_worker.wait(1000)
        if self._social_poll_worker and self._social_poll_worker.isRunning():
            self._social_poll_worker.wait(1000)
        if self._epic_radar_worker and self._epic_radar_worker.isRunning():
            self._epic_radar_worker.wait(800)
        if self._big_picture_win is not None:
            self._big_picture_win.close()
            self._big_picture_win.deleteLater()
            self._big_picture_win = None
        if self._friends_view is not None:
            self._friends_view.stop_workers()
        if os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
            try:
                from ..social_sync import SocialSyncClient

                sc = SocialSyncClient()
                try:
                    sc.mark_offline(self.db)
                finally:
                    sc.close()
            except Exception:
                pass
        self.gamepad.stop()
        self.discord_rpc.close()
        self._flush_cloud_sync()
        self.game_mode.on_all_games_stopped()
        self.hotkey_mgr.cleanup()
        self.launcher.shutdown()
        self.monitor.stop()
        self.tray.hide()
        self.db.close()

    def _quit_app(self) -> None:
        self._force_quit = True
        self._cleanup_resources()
        QApplication.quit()

    def hideEvent(self, event):
        super().hideEvent(event)
        if not self._force_quit:
            self.hibernate_memory()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._force_quit:
            self.wake_memory()

    def changeEvent(self, event):
        super().changeEvent(event)
        if self._force_quit:
            return
        if event.type() == QEvent.WindowStateChange:
            if self.isMinimized():
                self.hibernate_memory()
            elif self.isVisible():
                self.wake_memory()

    def closeEvent(self, event):
        if (
            not self._force_quit
            and self.db.get_setting("close_to_tray", True)
            and self.tray._tray.isVisible()
        ):
            event.ignore()
            self._save_window_state()
            self.hide()
            self.tray.notify(
                "Nexus Game Launcher",
                "Đang chạy ngầm ở khay hệ thống. Nhấn Alt+Space để tìm nhanh game!",
            )
            return
        self._cleanup_resources()
        event.accept()
