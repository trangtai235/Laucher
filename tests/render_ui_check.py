import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["NEXUS_NO_AUTO_FETCH"] = "1"
os.environ["NEXUS_NO_HOTKEY"] = "1"
os.environ["NEXUS_NO_GAMEPAD"] = "1"

OUT_DIR = Path(
    os.environ.get("NEXUS_SCREENSHOT_DIR", str(Path(tempfile.gettempdir()) / "nexus_screenshots"))
)
OUT_DIR.mkdir(parents=True, exist_ok=True)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

tmp_data = tempfile.TemporaryDirectory()
os.environ["NEXUS_DATA_DIR"] = tmp_data.name

from PIL import Image, ImageDraw
from PyQt5.QtGui import QFontDatabase, QIcon
from PyQt5.QtWidgets import QApplication

from nexus import APP_VERSION
from nexus.config import ASSETS_DIR, COVERS_DIR, ensure_directories
from nexus.database import GameDatabase
from nexus.models import Game, GameFolder, GameLauncherApp
from nexus.ui.dialogs.folder_dialog import FolderEditorDialog, FolderManagerDialog
from nexus.ui.dialogs.library_doctor_dialog import LibraryDoctorDialog
from nexus.ui.dialogs.media_saves_dialog import GameExtrasDialog
from nexus.ui.dialogs.settings_dialog import SettingsDialog
from nexus.ui.dialogs.theme_dialog import ThemeCustomizerDialog
from nexus.ui.dialogs.update_dialog import UpdateDialog
from nexus.ui.main_window import MainWindow
from nexus.ui.theme import CUSTOM_THEME_KEY, get_stylesheet, set_custom_theme_colors
from nexus.updater import GitUpdateInfo, ReleaseInfo, UpdateCheckResult
from nexus.utils import ensure_app_icons


def make_bright_cover(path: Path) -> str:
    w, h = 400, 600
    img = Image.new("RGB", (w, h), (235, 220, 190))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, w // 2, h // 2], fill=(245, 195, 80))
    draw.rectangle([w // 2, 0, w, h // 2], fill=(210, 80, 60))
    draw.rectangle([0, h // 2, w // 2, h], fill=(240, 240, 240))
    draw.rectangle([w // 2, h // 2, w, h], fill=(100, 170, 220))
    img.save(path, format="JPEG", quality=92)
    return str(path)


def pump(app: QApplication, ticks: int = 16) -> None:
    for _ in range(ticks):
        app.processEvents()


def main():
    ensure_directories()
    _, ico = ensure_app_icons(ASSETS_DIR)
    app = QApplication(sys.argv)
    for fn in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "seguisym.ttf", "arial.ttf"):
        fp = Path(r"C:\Windows\Fonts") / fn
        if fp.is_file():
            QFontDatabase.addApplicationFont(str(fp))
    app.setStyleSheet(get_stylesheet("cyber_nebula"))
    app_icon = QIcon(str(ico))

    db = GameDatabase(Path(tmp_data.name) / "demo_v002.db")
    for dl in [
        GameLauncherApp(name="Steam", category="store", executable_path=r"C:\Steam\steam.exe", accent_color="#38BDF8", is_pinned=True, launch_count=24),
        GameLauncherApp(name="Riot Client", category="client", executable_path=r"D:\Riot\RiotClientServices.exe", accent_color="#F43F5E", is_pinned=True, launch_count=41),
        GameLauncherApp(name="Epic Games", category="store", executable_path=r"C:\Epic\Epic.exe", accent_color="#E2E8F0", is_pinned=True, launch_count=12),
        GameLauncherApp(name="Discord", category="utility", executable_path=r"C:\Discord\Discord.exe", accent_color="#818CF8", is_pinned=True, launch_count=52),
    ]:
        db.add_launcher(dl)

    bright_gta = make_bright_cover(COVERS_DIR / "gta_bright.jpg")
    db.add_game(Game(title="Grand Theft Auto V Legacy", platform="steam", external_id="271590", launch_type="uri", executable_path="steam://rungameid/271590", cover_path=bright_gta, is_favorite=True, rating=5))
    db.add_game(Game(title="Liên Minh Huyền Thoại", platform="riot", external_id="league_of_legends.live", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe", is_favorite=True, rating=5))
    db.add_game(Game(title="Liên Minh Huyền Thoại (PBE)", platform="riot", external_id="league_of_legends.pbe", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe"))
    db.add_game(Game(title="Đấu Trường Chân Lý", platform="riot", external_id="teamfighttactics.live", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe"))
    db.add_game(Game(title="Đấu Trường Chân Lý (PBE)", platform="riot", external_id="teamfighttactics.pbe", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe"))
    db.add_game(Game(title="VALORANT", platform="riot", external_id="valorant.live", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe"))
    for i in range(1, 25):
        db.add_game(Game(title=f"Game Demo #{i}", platform="steam" if i % 2 == 0 else "epic", executable_path=rf"C:\Games\G{i}.exe"))

    f_gta = db.add_folder(GameFolder(name="GTA & Roleplay", color="#F59E0B", description="Các game GTA & RP"))
    f_riot = db.add_folder(GameFolder(name="Riot & TFT", color="#F43F5E", description="Liên Minh, ĐTCL, VALORANT"))
    db.set_folder_games(f_gta.id, [1])
    db.set_folder_games(f_riot.id, [2, 3, 4, 5, 6])

    # Seed realistic play sessions over the last 10 days for Stats dashboard screenshot
    today = datetime.now()
    sample_sessions = [
        (1, 0, 5400),
        (2, 0, 3200),
        (6, 1, 6900),
        (1, 2, 4200),
        (4, 3, 3600),
        (2, 5, 5100),
        (6, 6, 4800),
        (1, 8, 7800),
        (4, 9, 2700),
        (2, 11, 3900),
    ]
    for gid, days_ago, dur in sample_sessions:
        st = (today - timedelta(days=days_ago)).replace(hour=20, minute=15, second=0)
        en = st + timedelta(seconds=dur)
        db.record_play_session(gid, st.isoformat(timespec="seconds"), en.isoformat(timespec="seconds"), dur)

    win = MainWindow(db, app_icon=app_icon)
    win.resize(1360, 820)
    win.show()
    win._select_game(1)
    pump(app, 24)
    # Force synchronous cache warmup so offscreen grab shows the cover image immediately
    from nexus.pixmap_cache import get_pixmap_cache
    get_pixmap_cache().get_sync(bright_gta, 184, 276)
    win.grid_view.viewport().update()
    pump(app, 12)
    win.grab().save(str(OUT_DIR / "ui_v002_virtual_grid.png"))

    win._open_quick_palette()
    pump(app, 12)
    win.quick_palette.grab().save(str(OUT_DIR / "ui_v002_quick_palette.png"))
    win.quick_palette.hide()

    sd_perf = SettingsDialog(db, initial_tab=1, parent=win)
    sd_perf.show()
    pump(app, 10)
    sd_perf.grab().save(str(OUT_DIR / "ui_v002_settings_perf.png"))
    sd_perf.close()

    sd_cloud = SettingsDialog(db, initial_tab=2, parent=win)
    sd_cloud.show()
    pump(app, 10)
    sd_cloud.grab().save(str(OUT_DIR / "ui_v002_settings_cloud.png"))
    sd_cloud.close()

    sample_update = UpdateCheckResult(
        current_version=APP_VERSION,
        release=ReleaseInfo(
            version="0.0.4",
            tag_name="v0.0.4",
            name="Nexus Game Launcher v0.0.4",
            body=(
                "Tính năng mới:\n"
                "- Kiểm tra & cập nhật trực tiếp 1 chạm từ Sidebar, TopBar, Settings và System Tray\n"
                "- Tự động khởi động lại sau khi cập nhật an toàn\n"
                "- Hiển thị tốc độ tải MB/s và nút Hủy tải\n"
            ),
            html_url="https://github.com/trangtai235/Laucher/releases/tag/v0.0.4",
            published_at="2026-12-30T08:00:00Z",
            installer_url="https://example.com/NexusGameLauncher-Setup-v0.0.4.exe",
            installer_name="NexusGameLauncher-Setup-v0.0.4.exe",
            installer_size=39845888,
            sha256sums_url="https://example.com/SHA256SUMS.txt",
        ),
        has_release_update=True,
        git_info=GitUpdateInfo(
            is_git=True,
            branch="main",
            local_sha="b4647f9",
            remote_sha="e71c4a2",
            behind_count=2,
            commits=[
                "e71c4a2 feat: direct in-app update checking and auto-relaunch",
                "9f10bc4 fix: reliable silent installer restart on Windows",
            ],
        ),
        checked_at="15:05:12 30/12/2026",
    )

    win._on_update_checked(sample_update, notify=False)
    pump(app, 12)
    win.grab().save(str(OUT_DIR / "ui_v003_main_update_badge.png"))

    udlg = UpdateDialog(check_result=sample_update, auto_check=False, parent=win)
    udlg.show()
    pump(app, 12)
    udlg.grab().save(str(OUT_DIR / "ui_v003_update_dialog.png"))
    udlg.close()

    sd_gen = SettingsDialog(db, initial_tab=0, update_result=sample_update, parent=win)
    sd_gen.show()
    pump(app, 10)
    sd_gen.grab().save(str(OUT_DIR / "ui_v003_settings_general.png"))
    sd_gen.close()

    # v0.0.4 Custom Folders screenshots
    win.sidebar.select_folder(f_gta.id)
    win._on_sidebar_filter("folder", f_gta.id)
    win._select_game(1)
    pump(app, 12)
    win.grab().save(str(OUT_DIR / "ui_v004_main_folders.png"))

    fm_dlg = FolderManagerDialog(db, initial_folder_id=f_riot.id, parent=win)
    fm_dlg.show()
    pump(app, 10)
    fm_dlg.grab().save(str(OUT_DIR / "ui_v004_folder_manager.png"))
    fm_dlg.close()

    fe_dlg = FolderEditorDialog(
        all_games=db.list_games(include_hidden=True),
        folder=f_gta,
        selected_game_ids={1},
        parent=win,
    )
    fe_dlg.show()
    pump(app, 10)
    fe_dlg.grab().save(str(OUT_DIR / "ui_v004_folder_editor.png"))
    fe_dlg.close()

    # v0.0.5 Cards with folder dots + Stats dashboard + Quick Palette with folders
    win._reset_filters()
    win._close_detail_panel()
    pump(app, 12)
    win.grab().save(str(OUT_DIR / "ui_v005_cards_folder_dots.png"))

    win._open_quick_palette()
    win.quick_palette._set_scope("all")
    win.quick_palette._search.setText("riot")
    pump(app, 10)
    win.quick_palette.grab().save(str(OUT_DIR / "ui_v005_palette_folders.png"))
    win.quick_palette.hide()

    win.sidebar.select_collection("stats")
    win._on_sidebar_filter("collection", "stats")
    pump(app, 14)
    win.grab().save(str(OUT_DIR / "ui_v005_stats_dashboard.png"))

    # v0.0.7 Theme Studio, Custom Theme + Multi-Select Main Window, and Library Doctor
    neon_cols = {"bg": "#080716", "surface": "#161233", "accent": "#EC4899", "accent2": "#06B6D4", "play": "#10B981"}
    set_custom_theme_colors(neon_cols)
    win.topbar.refresh_custom_swatch()
    win.apply_theme(CUSTOM_THEME_KEY)

    g1 = db.get_game(1)
    g1.completion_status = "playing"
    g1.cpu_priority = "high"
    g1.companion_apps = [{"name": "MetaTFT", "path": r"C:\Apps\MetaTFT.exe", "args": "", "auto_close": True}]
    db.update_game(g1)
    win.reload_library(schedule_sync=False)

    tdlg = ThemeCustomizerDialog(initial_colors=neon_cols, parent=win)
    tdlg.show()
    pump(app, 10)
    tdlg.grab().save(str(OUT_DIR / "ui_v007_theme_studio.png"))
    tdlg.close()

    win.sidebar.select_collection("all")
    win._on_sidebar_filter("collection", "all")
    win._select_game(1)
    win._btn_multi_select.setChecked(True)
    win.grid_view.toggle_multi_select(1)
    win.grid_view.toggle_multi_select(2)
    pump(app, 14)
    win.grab().save(str(OUT_DIR / "ui_v007_custom_theme_main.png"))
    win._exit_multi_select()

    doc_dlg = LibraryDoctorDialog(db, parent=win)
    doc_dlg.show()
    pump(app, 10)
    doc_dlg.grab().save(str(OUT_DIR / "ui_v007_library_doctor.png"))
    doc_dlg.close()

    # v0.0.8 Console Wallpaper + Continue Banner + Smart Filters + Saves/Screenshots + Theme Wallpaper
    wp_path = Path(tmp_data.name) / "neon_wp.png"
    wp_img = Image.new("RGB", (1280, 720), (18, 12, 46))
    wp_draw = ImageDraw.Draw(wp_img)
    wp_draw.ellipse([160, 80, 720, 620], fill=(236, 72, 153))
    wp_draw.ellipse([540, 120, 1180, 680], fill=(6, 182, 212))
    wp_img.save(wp_path, "PNG")

    shot_dir = Path(tmp_data.name) / "shots"
    shot_dir.mkdir(exist_ok=True)
    for si, col in enumerate(((245, 158, 11), (56, 189, 248), (16, 185, 129))):
        sim = Image.new("RGB", (640, 360), col)
        ImageDraw.Draw(sim).rectangle([40, 40, 600, 320], outline=(255, 255, 255), width=6)
        sim.save(shot_dir / f"gta_shot_{si}.png", "PNG")

    save_dir = Path(tmp_data.name) / "gta_saves"
    save_dir.mkdir(exist_ok=True)
    (save_dir / "SGTA50000").write_bytes(b"DEMO_SAVE_DATA" * 128)
    g1_obj = db.get_game(1)
    g1_obj.save_dir = str(save_dir)
    g1_obj.screenshots_dir = str(shot_dir)
    db.update_game(g1_obj)
    from nexus.save_backup import backup_game_save
    backup_game_save(g1_obj)

    db.set_setting("wallpaper_path", str(wp_path))
    db.set_setting("wallpaper_dim", 76)
    db.set_setting("wallpaper_blur", 18)
    win._close_detail_panel()
    win._refresh_wallpaper()
    win._btn_smart_filter.setChecked(True)
    win.reload_library(schedule_sync=False)
    pump(app, 14)
    win.grab().save(str(OUT_DIR / "ui_v008_console_banner_filters.png"))

    ex_dlg = GameExtrasDialog(db, g1_obj, initial_tab=0, parent=win)
    ex_dlg.show()
    pump(app, 10)
    ex_dlg.grab().save(str(OUT_DIR / "ui_v008_saves_screenshots.png"))
    ex_dlg.close()

    tw_dlg = ThemeCustomizerDialog(initial_colors=neon_cols, initial_wallpaper=str(wp_path), initial_dim=76, initial_blur=18, parent=win)
    tw_dlg.show()
    pump(app, 10)
    tw_dlg.grab().save(str(OUT_DIR / "ui_v008_theme_wallpaper.png"))
    tw_dlg.close()

    # v0.0.9 Virtualized List View + Ultra-Lite Mode + Upgraded Settings Perf Tab
    win._on_view_mode_changed("list")
    get_pixmap_cache().get_sync(bright_gta, 46, 54)
    pump(app, 14)
    win.grab().save(str(OUT_DIR / "ui_v009_list_virtual.png"))

    win._on_view_mode_changed("grid")
    win._on_low_ram_toggled(True)
    get_pixmap_cache().get_sync(bright_gta, 184, 276)
    pump(app, 14)
    win.grab().save(str(OUT_DIR / "ui_v009_ultralite_main.png"))

    sd_v009 = SettingsDialog(db, initial_tab=1, parent=win)
    sd_v009.show()
    pump(app, 12)
    sd_v009.grab().save(str(OUT_DIR / "ui_v009_settings_perf.png"))
    sd_v009.close()

    # v0.1.0 Shortcuts Dialog, Library Doctor Storage Tab, Pinned Compact 1366x768 View
    from nexus.ui.dialogs.shortcuts_dialog import ShortcutsDialog

    win._on_low_ram_toggled(False)
    g1_pin = db.get_game(1)
    g1_pin.is_pinned = True
    g1_pin.install_size_bytes = 94 * 1024 ** 3
    db.update_game(g1_pin)
    win.reload_library(schedule_sync=False)
    win.resize(1320, 720)
    win._select_game(1)
    get_pixmap_cache().get_sync(bright_gta, 184, 276)
    pump(app, 14)
    win.grab().save(str(OUT_DIR / "ui_v010_compact_pinned.png"))

    sh_dlg = ShortcutsDialog(parent=win)
    sh_dlg.show()
    pump(app, 10)
    sh_dlg.grab().save(str(OUT_DIR / "ui_v010_shortcuts.png"))
    sh_dlg.close()

    doc_st = LibraryDoctorDialog(db, initial_tab=1, parent=win)
    doc_st.show()
    pump(app, 10)
    doc_st.grab().save(str(OUT_DIR / "ui_v010_doctor_storage.png"))
    doc_st.close()

    # v0.3.0 Pro UI + Circular Photo Avatar + Level Badge + Devices + Cloud Saves
    import time
    from nexus.supabase_sync import SupabaseSession, save_session_to_db
    from nexus.ui.dialogs.account_dialog import AccountDialog

    # Generate a crisp sample avatar photo for visual verification
    av_path = Path(tmp_data.name) / "demo_avatar.jpg"
    av_img = Image.new("RGB", (200, 200), (14, 165, 233))
    av_draw = ImageDraw.Draw(av_img)
    av_draw.ellipse([20, 20, 180, 180], fill=(236, 72, 153))
    av_draw.ellipse([58, 52, 142, 136], fill=(248, 250, 252))
    av_draw.arc([40, 118, 160, 210], 180, 360, fill=(248, 250, 252), width=18)
    av_img.save(av_path, "JPEG", quality=92)

    save_session_to_db(
        db,
        SupabaseSession(
            access_token="demo_tok",
            refresh_token="demo_ref",
            expires_at=int(time.time()) + 3600,
            user_id="demo-uid-1",
            email="tai.gamer@nexus.vn",
        ),
    )
    db.set_setting("account_display_name", "TaiGamer")
    db.set_setting("account_avatar_color", "#38BDF8")
    db.set_setting("account_avatar_local", str(av_path))
    db.set_setting("account_bio", "GTA V • VALORANT • RPG")
    db.set_setting("supabase_last_sync", datetime.now().isoformat(timespec="seconds"))

    win._refresh_sidebar_account()
    win.resize(1320, 720)
    win._select_game(1)
    get_pixmap_cache().get_sync(bright_gta, 184, 276)
    pump(app, 18)
    win.grab().save(str(OUT_DIR / "ui_v030_main_pro.png"))

    acc_prof = AccountDialog(db, parent=win)
    acc_prof._update_devices_label(
        [
            {"device_name": "LAPTOP-TAI", "app_version": APP_VERSION},
            {"device_name": "DESKTOP-HOME", "app_version": APP_VERSION},
        ]
    )
    acc_prof.show()
    pump(app, 12)
    acc_prof.grab().save(str(OUT_DIR / "ui_v030_account_profile_pro.png"))
    acc_prof.close()

    ex_cloud = GameExtrasDialog(db, db.get_game(1), initial_tab=0, parent=win)
    ex_cloud.show()
    pump(app, 12)
    ex_cloud.grab().save(str(OUT_DIR / "ui_v030_saves_cloud.png"))
    ex_cloud.close()

    win._force_quit = True
    win._cleanup_resources()
    tmp_data.cleanup()
    print("Rendered v0.3.0 screenshots to:", OUT_DIR)


if __name__ == "__main__":
    main()
