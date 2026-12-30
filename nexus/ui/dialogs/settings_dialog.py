import webbrowser
from pathlib import Path
from typing import Optional

import psutil
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ... import APP_VERSION
from ...artwork_fetcher import download_artwork, search_game_artwork
from ...cloud_sync import CloudSyncManager, detect_cloud_folders
from ...config import APP_ROOT, ASSETS_DIR, COVERS_DIR, HEROES_DIR
from ...database import GameDatabase
from ...game_mode import get_process_memory_mb, trim_process_memory
from ...hotkey import HOTKEY_PRESETS
from ...icon_extractor import is_valid_image_file
from ...pixmap_cache import get_pixmap_cache
from ...supabase_sync import (
    SUPABASE_SCHEMA_SQL,
    SupabaseSyncClient,
    get_sql_editor_url,
    load_session_from_db,
    save_session_to_db,
)
from ...utils import (
    create_desktop_shortcut,
    ensure_app_icons,
    is_windows_startup_enabled,
    set_windows_startup,
)
from ..theme import get_all_themes, get_current_theme_name


class _BatchArtworkWorker(QThread):
    progress = pyqtSignal(int, str)
    done = pyqtSignal(int)

    def __init__(self, db: GameDatabase):
        super().__init__()
        self.db = db

    def run(self):
        games = [g for g in self.db.list_games(include_hidden=True) if not is_valid_image_file(g.cover_path)]
        total = len(games)
        if total == 0:
            self.done.emit(0)
            return
        updated = 0
        for idx, g in enumerate(games):
            pct = int((idx / total) * 100)
            self.progress.emit(pct, f"Đang tìm ảnh cho: {g.title}...")
            try:
                results = search_game_artwork(g.title, timeout=6.0)
                if results:
                    first = results[0]
                    cover = download_artwork(
                        first["cover_urls"], COVERS_DIR, f"auto_{g.id}_cov", (900, 1350), timeout=8.0
                    )
                    hero = download_artwork(
                        first["hero_urls"], HEROES_DIR, f"auto_{g.id}_hero", (1920, 700), timeout=8.0
                    )
                    if cover:
                        g.cover_path = cover
                    if hero and not is_valid_image_file(g.hero_path):
                        g.hero_path = hero
                    if cover or hero:
                        self.db.update_game(g)
                        updated += 1
            except Exception:
                continue
        self.progress.emit(100, f"Hoàn tất! Đã cập nhật ảnh bìa cho {updated}/{total} game.")
        self.done.emit(updated)


class _SupabaseTaskWorker(QThread):
    done = pyqtSignal(str, bool, str, object)  # action, ok, message, payload

    def __init__(self, action: str, db: GameDatabase, url: str, key: str, email: str = "", password: str = ""):
        super().__init__()
        self._action = action
        self._db = db
        self._url = url
        self._key = key
        self._email = email
        self._password = password

    def run(self):
        client = SupabaseSyncClient(self._url, self._key)
        try:
            if self._action == "test":
                sess = load_session_from_db(self._db)
                ok, msg, info = client.test_connection(sess.access_token if sess else "")
                self.done.emit(self._action, ok, msg, info)
            elif self._action == "signin":
                ok, msg, sess = client.sign_in(self._email, self._password)
                if ok and sess is not None:
                    save_session_to_db(self._db, sess)
                self.done.emit(self._action, ok, msg, sess)
            elif self._action == "signup":
                ok, msg, sess = client.sign_up(self._email, self._password)
                if ok and sess is not None:
                    save_session_to_db(self._db, sess)
                self.done.emit(self._action, ok, msg, sess)
            elif self._action == "signout":
                sess = load_session_from_db(self._db)
                if sess and sess.access_token:
                    client.sign_out(sess.access_token)
                save_session_to_db(self._db, None)
                self.done.emit(self._action, True, "Đã đăng xuất khỏi Supabase.", None)
            elif self._action == "push":
                ok, msg = client.push_library(self._db, app_version=APP_VERSION)
                self.done.emit(self._action, ok, msg, None)
            elif self._action == "pull":
                ok, msg = client.pull_library(self._db)
                self.done.emit(self._action, ok, msg, None)
        except Exception as exc:
            self.done.emit(self._action, False, str(exc), None)


class SettingsDialog(QDialog):
    library_changed = pyqtSignal()
    theme_changed = pyqtSignal(str)
    customize_theme_requested = pyqtSignal()
    hotkey_changed = pyqtSignal(str)
    check_updates_requested = pyqtSignal()
    open_palette_requested = pyqtSignal()
    open_doctor_requested = pyqtSignal()
    perf_settings_changed = pyqtSignal()

    def __init__(self, db: GameDatabase, initial_tab: int = 0, update_result=None, parent=None):
        super().__init__(parent)
        self.db = db
        self._update_result = update_result
        self._art_worker: Optional[_BatchArtworkWorker] = None
        self._sb_worker: Optional[_SupabaseTaskWorker] = None
        self._cloud_mgr = CloudSyncManager()

        self.setWindowTitle(f"Cài đặt — Nexus Game Launcher v{APP_VERSION}")
        self.resize(650, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        hdr = QLabel("Cài đặt ứng dụng")
        hdr.setStyleSheet("font-size: 18px; font-weight: 800; color: #F8FAFC;")
        root.addWidget(hdr)

        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(False)
        self.tabs.addTab(self._build_general_tab(), "Chung && Giao diện")
        self.tabs.addTab(self._build_perf_tab(), "Hiệu năng")
        self.tabs.addTab(self._build_library_tab(), "Thư viện && Cloud")
        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)
        root.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        btn_cancel = QPushButton("Đóng")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Lưu cài đặt")
        btn_save.setObjectName("PlayButton")
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_save.clicked.connect(self._save)
        footer.addWidget(btn_cancel)
        footer.addWidget(btn_save)
        root.addLayout(footer)

    def _card(self, title: str):
        card = QFrame()
        card.setObjectName("MonitorCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 13, 16, 13)
        lay.setSpacing(9)
        lbl = QLabel(title)
        lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #7A88A8; letter-spacing: 0.6px;")
        lay.addWidget(lbl)
        return card, lay

    # ---------- Tab 1: General & Appearance ----------
    def _build_general_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)

        beh_card, bl = self._card("HÀNH VI & KHỞI ĐỘNG")
        self.chk_min_launch = QCheckBox("Thu nhỏ xuống khay hệ thống khi bấm Chơi game")
        self.chk_min_launch.setChecked(bool(self.db.get_setting("minimize_to_tray_on_launch", True)))
        bl.addWidget(self.chk_min_launch)

        self.chk_close_tray = QCheckBox("Đóng cửa sổ sẽ thu nhỏ xuống khay thay vì thoát hẳn")
        self.chk_close_tray.setChecked(bool(self.db.get_setting("close_to_tray", True)))
        bl.addWidget(self.chk_close_tray)

        self.chk_auto_scan = QCheckBox("Tự động mở trình quét game mỗi khi khởi động")
        self.chk_auto_scan.setChecked(bool(self.db.get_setting("auto_scan_on_startup", False)))
        bl.addWidget(self.chk_auto_scan)

        self.chk_startup = QCheckBox("Tự khởi động Nexus cùng Windows (chạy ngầm ở khay hệ thống)")
        self.chk_startup.setChecked(is_windows_startup_enabled())
        bl.addWidget(self.chk_startup)

        self.chk_launcher_dock = QCheckBox("Hiển thị thanh Trình khởi chạy nhanh ở màn hình chính")
        self.chk_launcher_dock.setChecked(bool(self.db.get_setting("show_launcher_dock", True)))
        bl.addWidget(self.chk_launcher_dock)

        self.chk_auto_update = QCheckBox("Tự động kiểm tra bản cập nhật mới từ GitHub khi mở app")
        self.chk_auto_update.setChecked(bool(self.db.get_setting("auto_check_updates", True)))
        bl.addWidget(self.chk_auto_update)

        self.chk_continue_banner = QCheckBox("Hiển thị banner 'Tiếp tục chơi' ở đầu trang Tất cả game")
        self.chk_continue_banner.setChecked(bool(self.db.get_setting("show_continue_banner", True)))
        bl.addWidget(self.chk_continue_banner)

        self.chk_discord_rpc = QCheckBox("Hiển thị game đang chơi trên Discord Rich Presence")
        self.chk_discord_rpc.setChecked(bool(self.db.get_setting("discord_rpc_enabled", True)))
        bl.addWidget(self.chk_discord_rpc)

        theme_row = QHBoxLayout()
        tlbl = QLabel("Tông màu giao diện:")
        self.theme_combo = QComboBox()
        for tkey, tinfo in get_all_themes().items():
            self.theme_combo.addItem(tinfo["label"], tkey)
        tidx = self.theme_combo.findData(str(self.db.get_setting("theme_name", get_current_theme_name())))
        if tidx >= 0:
            self.theme_combo.setCurrentIndex(tidx)
        btn_cust_theme = QPushButton("Tùy chỉnh màu...")
        btn_cust_theme.setObjectName("SecondaryButton")
        btn_cust_theme.setCursor(Qt.PointingHandCursor)
        btn_cust_theme.clicked.connect(self.customize_theme_requested.emit)
        theme_row.addWidget(tlbl)
        theme_row.addWidget(self.theme_combo, 1)
        theme_row.addWidget(btn_cust_theme)
        bl.addLayout(theme_row)
        lay.addWidget(beh_card)

        sc_card, sl = self._card(f"LỐI TẮT & PHIÊN BẢN (v{APP_VERSION})")
        upd_has_new = bool(self._update_result and getattr(self._update_result, "has_update", False))
        if upd_has_new:
            badge = getattr(self._update_result, "badge_label", "")
            sd = QLabel(f"Có bản cập nhật mới ({badge}) sẵn sàng tải & tự khởi động lại.")
            sd.setStyleSheet("font-size: 12px; color: #34D399; font-weight: 600;")
        elif self._update_result and getattr(self._update_result, "checked_at", ""):
            sd = QLabel(
                f"Đã kiểm tra lúc {self._update_result.checked_at} — "
                + (
                    f"Lỗi: {self._update_result.error}"
                    if getattr(self._update_result, "error", "")
                    else "bạn đang dùng phiên bản mới nhất."
                )
            )
            sd.setStyleSheet("font-size: 12px; color: #A8B3CF;")
        else:
            sd = QLabel("Tạo biểu tượng ngoài Desktop hoặc kiểm tra và cập nhật trực tiếp từ GitHub.")
            sd.setStyleSheet("font-size: 12px; color: #A8B3CF;")
        sd.setWordWrap(True)
        sl.addWidget(sd)
        btn_row = QHBoxLayout()
        btn_check_upd = QPushButton("Kiểm tra && Cập nhật")
        btn_check_upd.setObjectName("PlayButton" if upd_has_new else "AccentButton")
        btn_check_upd.setCursor(Qt.PointingHandCursor)
        btn_check_upd.clicked.connect(self.check_updates_requested.emit)
        btn_shortcut = QPushButton("Tạo lối tắt Desktop")
        btn_shortcut.setObjectName("SecondaryButton")
        btn_shortcut.setCursor(Qt.PointingHandCursor)
        btn_shortcut.clicked.connect(self._create_shortcut)
        btn_row.addWidget(btn_check_upd)
        btn_row.addWidget(btn_shortcut)
        btn_row.addStretch()
        sl.addLayout(btn_row)
        lay.addWidget(sc_card)
        lay.addStretch()
        return page

    # ---------- Tab 2: Performance, Ultra-Lite Mode, Game Mode & Global Hotkey ----------
    def _build_perf_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)

        # Ultra-Lite / Low-RAM card
        lite_card, ll = self._card("CHẾ ĐỘ MÁY YẾU / SIÊU NHẸ (ULTRA-LITE)")
        self._ram_status_lbl = QLabel()
        self._ram_status_lbl.setWordWrap(True)
        self._ram_status_lbl.setStyleSheet("font-size: 12px; color: #34D399; font-weight: 600;")
        ll.addWidget(self._ram_status_lbl)

        try:
            total_gb = psutil.virtual_memory().total / (1024 ** 3)
            if total_gb <= 8.5:
                tip_lbl = QLabel(
                    f"Gợi ý: Laptop của bạn có {total_gb:.1f} GB RAM — nên bật Chế độ Máy yếu để chạy mượt và ít ăn RAM nhất!"
                )
                tip_lbl.setWordWrap(True)
                tip_lbl.setStyleSheet("font-size: 11px; color: #FBBF24; font-weight: 600;")
                ll.addWidget(tip_lbl)
        except Exception:
            pass

        self.chk_low_ram = QCheckBox("Bật Chế độ Máy yếu (Siêu nhẹ && Ít RAM nhất)")
        self.chk_low_ram.setChecked(bool(self.db.get_setting("low_ram_mode", False)))
        ll.addWidget(self.chk_low_ram)

        lite_sub = QLabel(
            "Giới hạn cache ảnh 10 MB, 1 luồng giải mã, tắt ảnh nền mờ & banner, cuộn nhanh cho GPU tích hợp."
        )
        lite_sub.setWordWrap(True)
        lite_sub.setStyleSheet("font-size: 11px; color: #94A3B8; padding-left: 22px;")
        ll.addWidget(lite_sub)

        self.chk_trim_tray = QCheckBox("Tự động ngủ đông RAM khi thu nhỏ xuống khay hệ thống (còn ~15-25 MB)")
        self.chk_trim_tray.setChecked(bool(self.db.get_setting("trim_ram_on_tray", True)))
        ll.addWidget(self.chk_trim_tray)

        self.chk_pause_mon = QCheckBox("Tắt theo dõi CPU/RAM/Pin liên tục để tiết kiệm tối đa CPU nền")
        self.chk_pause_mon.setChecked(bool(self.db.get_setting("pause_hardware_monitor", False)))
        ll.addWidget(self.chk_pause_mon)

        self.chk_auto_art_start = QCheckBox("Tự động tải ảnh bìa còn thiếu khi mở ứng dụng")
        self.chk_auto_art_start.setChecked(bool(self.db.get_setting("auto_fetch_art_on_startup", True)))
        ll.addWidget(self.chk_auto_art_start)

        free_row = QHBoxLayout()
        btn_free_ram = QPushButton("Giải phóng RAM ngay")
        btn_free_ram.setObjectName("AccentButton")
        btn_free_ram.setCursor(Qt.PointingHandCursor)
        btn_free_ram.clicked.connect(self._free_ram_now)
        free_row.addWidget(btn_free_ram)
        free_row.addStretch()
        ll.addLayout(free_row)
        lay.addWidget(lite_card)

        hk_card, hl = self._card("PHÍM TẮT MỞ NHANH TOÀN CỤC (SPOTLIGHT PALETTE)")
        hk_desc = QLabel(
            "Nhấn tổ hợp phím này ở bất kỳ đâu trên Windows để bật thanh tìm nhanh game & launcher "
            "kiểu Spotlight — gõ vài chữ rồi Enter là vào game ngay."
        )
        hk_desc.setWordWrap(True)
        hk_desc.setStyleSheet("font-size: 12px; color: #A8B3CF;")
        hl.addWidget(hk_desc)

        hk_row = QHBoxLayout()
        self.hotkey_combo = QComboBox()
        for key, (label, _, _) in HOTKEY_PRESETS.items():
            self.hotkey_combo.addItem(label, key)
        cur_hk = str(self.db.get_setting("global_hotkey", "alt+space"))
        hidx = self.hotkey_combo.findData(cur_hk)
        if hidx >= 0:
            self.hotkey_combo.setCurrentIndex(hidx)
        hk_row.addWidget(self.hotkey_combo, 1)

        btn_test_pal = QPushButton("Mở thử Quick Palette")
        btn_test_pal.setObjectName("AccentButton")
        btn_test_pal.setCursor(Qt.PointingHandCursor)
        btn_test_pal.clicked.connect(self.open_palette_requested.emit)
        hk_row.addWidget(btn_test_pal)
        hl.addLayout(hk_row)
        lay.addWidget(hk_card)

        gm_card, gl = self._card("CHẾ ĐỘ GAME MODE CHO LAPTOP")
        self.chk_gm_trim = QCheckBox("Tự động giải phóng RAM nền && cắt bớt cache ảnh khi bấm Chơi game")
        self.chk_gm_trim.setChecked(bool(self.db.get_setting("game_mode_trim_ram", True)))
        gl.addWidget(self.chk_gm_trim)

        self.chk_gm_power = QCheckBox("Tự chuyển Windows Power Plan sang High Performance khi chơi (tự khôi phục khi thoát)")
        self.chk_gm_power.setChecked(bool(self.db.get_setting("game_mode_power_boost", False)))
        gl.addWidget(self.chk_gm_power)

        self.chk_gm_batt = QCheckBox("Cho phép bật hiệu năng cao cả khi đang dùng Pin (mặc định chỉ bật khi cắm sạc)")
        self.chk_gm_batt.setChecked(bool(self.db.get_setting("game_mode_on_battery", False)))
        gl.addWidget(self.chk_gm_batt)
        lay.addWidget(gm_card)

        guard_card, grl = self._card("BẢO VỆ LAPTOP THÔNG MINH")
        self.chk_batt_warn = QCheckBox("Cảnh báo trước khi chơi nếu Pin yếu (< 20%) và chưa cắm sạc")
        self.chk_batt_warn.setChecked(bool(self.db.get_setting("battery_warning_enabled", True)))
        grl.addWidget(self.chk_batt_warn)

        self.chk_ram_warn = QCheckBox("Cảnh báo trước khi chơi nếu RAM đang sử dụng cao (> 85%)")
        self.chk_ram_warn.setChecked(bool(self.db.get_setting("ram_warning_enabled", True)))
        grl.addWidget(self.chk_ram_warn)

        rem_row = QHBoxLayout()
        rem_lbl = QLabel("Nhắc nghỉ ngơi khi chơi liên tục:")
        self.reminder_combo = QComboBox()
        for mins, rlbl in (
            (0, "Tắt"),
            (45, "Mỗi 45 phút"),
            (60, "Mỗi 60 phút"),
            (90, "Mỗi 90 phút"),
            (120, "Mỗi 120 phút"),
        ):
            self.reminder_combo.addItem(rlbl, mins)
        cur_rem = int(self.db.get_setting("play_reminder_minutes", 0) or 0)
        ridx = self.reminder_combo.findData(cur_rem)
        if ridx >= 0:
            self.reminder_combo.setCurrentIndex(ridx)
        rem_row.addWidget(rem_lbl)
        rem_row.addWidget(self.reminder_combo, 1)
        grl.addLayout(rem_row)

        self.chk_gm_throttle = QCheckBox("Tự hạ ưu tiên CPU các app nền nặng khi chơi (không tắt tab)")
        self.chk_gm_throttle.setChecked(bool(self.db.get_setting("game_mode_throttle_apps", False)))
        grl.addWidget(self.chk_gm_throttle)

        self.throttle_list_edit = QLineEdit(str(self.db.get_setting("game_mode_throttle_list", "chrome.exe, msedge.exe, firefox.exe, wallpaper32.exe, wallpaper64.exe")))
        self.throttle_list_edit.setPlaceholderText("VD: chrome.exe, msedge.exe, wallpaper64.exe")
        grl.addWidget(self.throttle_list_edit)

        self.chk_gamepad = QCheckBox("Hỗ trợ điều khiển bằng Tay cầm Xbox / XInput (A/B/Y/LB/RB/D-Pad)")
        self.chk_gamepad.setChecked(bool(self.db.get_setting("gamepad_enabled", True)))
        grl.addWidget(self.chk_gamepad)
        lay.addWidget(guard_card)

        cache_card, cl = self._card("BỘ NHỚ ĐỆM ẢNH (LRU THUMBNAIL CACHE)")
        c_row = QHBoxLayout()
        self._cache_lbl = QLabel()
        self._refresh_cache_label()
        c_row.addWidget(self._cache_lbl, 1)
        btn_clear_cache = QPushButton("Dọn cache RAM ngay")
        btn_clear_cache.setObjectName("SecondaryButton")
        btn_clear_cache.setCursor(Qt.PointingHandCursor)
        btn_clear_cache.clicked.connect(self._clear_cache)
        c_row.addWidget(btn_clear_cache)
        cl.addLayout(c_row)
        lay.addWidget(cache_card)
        lay.addStretch()
        scroll.setWidget(page)
        return scroll

    # ---------- Tab 3: Library, Scan Folders & Cloud Sync ----------
    def _build_library_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)

        # Supabase Cloud Sync Card (Postgres + Auth + RLS)
        sb_card, sbl = self._card("ĐỒNG BỘ CLOUD QUA SUPABASE (POSTGRES + AUTH + RLS)")
        sb_desc = QLabel(
            "Đồng bộ thư viện game, thư mục, ghi chú & giờ chơi an toàn qua tài khoản Supabase "
            "(dữ liệu mỗi người dùng được khóa riêng bằng Row Level Security, 0 thư viện ngoài)."
        )
        sb_desc.setWordWrap(True)
        sb_desc.setStyleSheet("font-size: 12px; color: #A8B3CF;")
        sbl.addWidget(sb_desc)

        url_row = QHBoxLayout()
        u_lbl = QLabel("Project URL:")
        u_lbl.setFixedWidth(96)
        self.sb_url_edit = QLineEdit(str(self.db.get_setting("supabase_url", "") or ""))
        self.sb_url_edit.setPlaceholderText("https://<project-ref>.supabase.co")
        url_row.addWidget(u_lbl)
        url_row.addWidget(self.sb_url_edit, 1)
        sbl.addLayout(url_row)

        key_row = QHBoxLayout()
        k_lbl = QLabel("Publishable Key:")
        k_lbl.setFixedWidth(96)
        self.sb_key_edit = QLineEdit(str(self.db.get_setting("supabase_key", "") or ""))
        self.sb_key_edit.setPlaceholderText("sb_publishable_...")
        self.sb_key_edit.setEchoMode(QLineEdit.Password)
        self._btn_sb_reveal = QPushButton("Hiện")
        self._btn_sb_reveal.setCheckable(True)
        self._btn_sb_reveal.setFixedWidth(60)
        self._btn_sb_reveal.toggled.connect(self._toggle_sb_key_echo)
        key_row.addWidget(k_lbl)
        key_row.addWidget(self.sb_key_edit, 1)
        key_row.addWidget(self._btn_sb_reveal)
        sbl.addLayout(key_row)

        cfg_btns = QHBoxLayout()
        cfg_btns.setSpacing(6)
        self._btn_sb_test = QPushButton("Kiểm tra kết nối")
        self._btn_sb_test.setObjectName("SecondaryButton")
        self._btn_sb_test.setCursor(Qt.PointingHandCursor)
        self._btn_sb_test.clicked.connect(lambda: self._run_sb_task("test"))
        btn_copy_sql = QPushButton("Sao chép SQL tạo bảng")
        btn_copy_sql.setObjectName("ChipButton")
        btn_copy_sql.setCursor(Qt.PointingHandCursor)
        btn_copy_sql.clicked.connect(self._copy_supabase_sql)
        btn_open_sql = QPushButton("Mở SQL Editor")
        btn_open_sql.setObjectName("ChipButton")
        btn_open_sql.setCursor(Qt.PointingHandCursor)
        btn_open_sql.clicked.connect(lambda: webbrowser.open(get_sql_editor_url(self.sb_url_edit.text().strip())))
        cfg_btns.addWidget(self._btn_sb_test)
        cfg_btns.addWidget(btn_copy_sql)
        cfg_btns.addWidget(btn_open_sql)
        cfg_btns.addStretch()
        sbl.addLayout(cfg_btns)

        # Auth form (signed-out)
        self._sb_auth_form = QWidget()
        af_lay = QHBoxLayout(self._sb_auth_form)
        af_lay.setContentsMargins(0, 2, 0, 0)
        af_lay.setSpacing(6)
        self.sb_email_edit = QLineEdit(str(self.db.get_setting("supabase_email", "") or ""))
        self.sb_email_edit.setPlaceholderText("Email tài khoản...")
        self.sb_pass_edit = QLineEdit()
        self.sb_pass_edit.setPlaceholderText("Mật khẩu (≥ 6 ký tự)...")
        self.sb_pass_edit.setEchoMode(QLineEdit.Password)
        self._btn_sb_signin = QPushButton("Đăng nhập")
        self._btn_sb_signin.setObjectName("AccentButton")
        self._btn_sb_signin.setCursor(Qt.PointingHandCursor)
        self._btn_sb_signin.clicked.connect(lambda: self._run_sb_task("signin"))
        self._btn_sb_signup = QPushButton("Đăng ký")
        self._btn_sb_signup.setObjectName("SecondaryButton")
        self._btn_sb_signup.setCursor(Qt.PointingHandCursor)
        self._btn_sb_signup.clicked.connect(lambda: self._run_sb_task("signup"))
        af_lay.addWidget(self.sb_email_edit, 1)
        af_lay.addWidget(self.sb_pass_edit, 1)
        af_lay.addWidget(self._btn_sb_signin)
        af_lay.addWidget(self._btn_sb_signup)
        sbl.addWidget(self._sb_auth_form)

        # Signed-in bar
        self._sb_signed_in_bar = QWidget()
        si_lay = QHBoxLayout(self._sb_signed_in_bar)
        si_lay.setContentsMargins(0, 2, 0, 0)
        si_lay.setSpacing(8)
        self._sb_user_lbl = QLabel("")
        self._sb_user_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #34D399;")
        self._btn_sb_signout = QPushButton("Đăng xuất")
        self._btn_sb_signout.setObjectName("DangerButton")
        self._btn_sb_signout.setCursor(Qt.PointingHandCursor)
        self._btn_sb_signout.clicked.connect(lambda: self._run_sb_task("signout"))
        si_lay.addWidget(self._sb_user_lbl, 1)
        si_lay.addWidget(self._btn_sb_signout)
        sbl.addWidget(self._sb_signed_in_bar)

        self.chk_sb_auto = QCheckBox("Tự động đồng bộ lên Supabase khi thư viện thay đổi")
        self.chk_sb_auto.setChecked(bool(self.db.get_setting("supabase_auto_sync", False)))
        sbl.addWidget(self.chk_sb_auto)

        sb_act_row = QHBoxLayout()
        self._sb_status_lbl = QLabel("")
        self._sb_status_lbl.setWordWrap(True)
        self._sb_status_lbl.setStyleSheet("font-size: 11px; color: #7A88A8;")
        self._btn_sb_push = QPushButton("Đẩy lên Supabase")
        self._btn_sb_push.setObjectName("PlayButton")
        self._btn_sb_push.setCursor(Qt.PointingHandCursor)
        self._btn_sb_push.clicked.connect(lambda: self._run_sb_task("push"))
        self._btn_sb_pull = QPushButton("Tải từ Supabase")
        self._btn_sb_pull.setObjectName("SecondaryButton")
        self._btn_sb_pull.setCursor(Qt.PointingHandCursor)
        self._btn_sb_pull.clicked.connect(lambda: self._run_sb_task("pull"))
        sb_act_row.addWidget(self._sb_status_lbl, 1)
        sb_act_row.addWidget(self._btn_sb_push)
        sb_act_row.addWidget(self._btn_sb_pull)
        sbl.addLayout(sb_act_row)
        self._refresh_sb_auth_ui()
        lay.addWidget(sb_card)

        # Cloud Sync Card
        cs_card, csl = self._card("ĐỒNG BỘ ĐÁM MÂY QUA THƯ MỤC (ONEDRIVE / GOOGLE DRIVE / DROPBOX)")
        cs_desc = QLabel(
            "Tự động sao lưu danh sách game, launcher, ghi chú & thống kê giờ chơi vào thư mục cloud sẵn có "
            "(giữ 3 bản sao lưu gần nhất)."
        )
        cs_desc.setWordWrap(True)
        cs_desc.setStyleSheet("font-size: 12px; color: #A8B3CF;")
        csl.addWidget(cs_desc)

        dir_row = QHBoxLayout()
        self.cloud_dir_edit = QLineEdit(str(self.db.get_setting("cloud_sync_dir", "")))
        self.cloud_dir_edit.setPlaceholderText("Chọn thư mục OneDrive / Google Drive / Dropbox...")
        self.cloud_dir_edit.textChanged.connect(self._refresh_cloud_status)
        btn_pick_cloud = QPushButton("Chọn...")
        btn_pick_cloud.clicked.connect(self._pick_cloud_dir)
        dir_row.addWidget(self.cloud_dir_edit, 1)
        dir_row.addWidget(btn_pick_cloud)
        csl.addLayout(dir_row)

        # Quick-pick chips for detected cloud folders
        detected = detect_cloud_folders()
        if detected:
            chips_row = QHBoxLayout()
            chips_row.setSpacing(6)
            for label, path in detected[:3]:
                cb = QPushButton(f"Dùng {label}")
                cb.setObjectName("ChipButton")
                cb.setCursor(Qt.PointingHandCursor)
                cb.clicked.connect(lambda checked=False, p=path: self.cloud_dir_edit.setText(p))
                chips_row.addWidget(cb)
            chips_row.addStretch()
            csl.addLayout(chips_row)

        self.chk_cloud_auto = QCheckBox("Tự động đồng bộ khi thư viện thay đổi hoặc khi thoát app")
        self.chk_cloud_auto.setChecked(bool(self.db.get_setting("cloud_sync_enabled", False)))
        csl.addWidget(self.chk_cloud_auto)

        self.chk_auto_save_backup = QCheckBox("Tự động sao lưu Save Game (giữ 5 bản ZIP) sau mỗi phiên chơi")
        self.chk_auto_save_backup.setChecked(bool(self.db.get_setting("auto_backup_saves", True)))
        csl.addWidget(self.chk_auto_save_backup)

        act_row = QHBoxLayout()
        self._cloud_status_lbl = QLabel()
        self._cloud_status_lbl.setStyleSheet("font-size: 12px; color: #7A88A8;")
        self._refresh_cloud_status()
        act_row.addWidget(self._cloud_status_lbl, 1)
        btn_sync_now = QPushButton("Đồng bộ ngay")
        btn_sync_now.setObjectName("AccentButton")
        btn_sync_now.setCursor(Qt.PointingHandCursor)
        btn_sync_now.clicked.connect(self._cloud_push_now)
        btn_restore_cloud = QPushButton("Khôi phục từ Cloud")
        btn_restore_cloud.setObjectName("SecondaryButton")
        btn_restore_cloud.setCursor(Qt.PointingHandCursor)
        btn_restore_cloud.clicked.connect(self._cloud_pull_now)
        act_row.addWidget(btn_sync_now)
        act_row.addWidget(btn_restore_cloud)
        csl.addLayout(act_row)
        lay.addWidget(cs_card)

        # Saved scan folders
        fld_card, fl = self._card("THƯ MỤC GAME ĐÃ LƯU")
        fh = QHBoxLayout()
        fh.addStretch()
        b_add_f = QPushButton("+ Thêm")
        b_add_f.clicked.connect(self._add_folder)
        b_rem_f = QPushButton("− Xóa")
        b_rem_f.clicked.connect(self._remove_folder)
        fh.addWidget(b_add_f)
        fh.addWidget(b_rem_f)
        fl.addLayout(fh)
        self._folders = QListWidget()
        self._folders.setFixedHeight(68)
        for p in self.db.get_scan_folders():
            self._folders.addItem(p)
        fl.addWidget(self._folders)
        lay.addWidget(fld_card)

        # Artwork & JSON Backup
        tools_card, tl = self._card("CÔNG CỤ THƯ VIỆN & SAO LƯU THỦ CÔNG")
        tr = QHBoxLayout()
        self._btn_auto_art = QPushButton("Tự tải ảnh bìa còn thiếu")
        self._btn_auto_art.clicked.connect(self._fetch_missing_art)
        btn_exp = QPushButton("Xuất JSON")
        btn_exp.clicked.connect(self._export_json)
        btn_imp = QPushButton("Nhập JSON")
        btn_imp.clicked.connect(self._import_json)
        btn_doc = QPushButton("Kiểm tra && Dọn rác")
        btn_doc.setObjectName("SecondaryButton")
        btn_doc.setCursor(Qt.PointingHandCursor)
        btn_doc.clicked.connect(self.open_doctor_requested.emit)
        tr.addWidget(self._btn_auto_art)
        tr.addWidget(btn_doc)
        tr.addWidget(btn_exp)
        tr.addWidget(btn_imp)
        tl.addLayout(tr)

        self._art_progress = QProgressBar()
        self._art_progress.hide()
        self._art_status = QLabel("")
        self._art_status.setStyleSheet("font-size: 11px; color: #A8B3CF;")
        self._art_status.hide()
        tl.addWidget(self._art_progress)
        tl.addWidget(self._art_status)
        lay.addWidget(tools_card)
        lay.addStretch()
        scroll.setWidget(page)
        return scroll

    # ---------- Helpers ----------
    def _toggle_sb_key_echo(self, shown: bool) -> None:
        self.sb_key_edit.setEchoMode(QLineEdit.Normal if shown else QLineEdit.Password)
        self._btn_sb_reveal.setText("Ẩn" if shown else "Hiện")

    def _copy_supabase_sql(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(SUPABASE_SCHEMA_SQL)
        self._sb_status_lbl.setStyleSheet("font-size: 11px; color: #34D399;")
        self._sb_status_lbl.setText("Đã sao chép SQL! Dán vào SQL Editor trên Supabase rồi bấm Run (chạy 1 lần).")

    def _refresh_sb_auth_ui(self) -> None:
        sess = load_session_from_db(self.db)
        signed_in = sess is not None
        self._sb_auth_form.setVisible(not signed_in)
        self._sb_signed_in_bar.setVisible(signed_in)
        self._btn_sb_push.setEnabled(signed_in)
        self._btn_sb_pull.setEnabled(signed_in)
        if signed_in and sess is not None:
            self._sb_user_lbl.setText(f"✓ Đã đăng nhập: {sess.email or sess.user_id[:8]}")
            last = str(self.db.get_setting("supabase_last_sync", "") or "")
            if last and not self._sb_status_lbl.text():
                self._sb_status_lbl.setText(f"Lần đồng bộ cuối: {last}")
        elif not self._sb_status_lbl.text():
            self._sb_status_lbl.setText("Đăng nhập hoặc đăng ký tài khoản để bắt đầu đồng bộ.")

    def _set_sb_busy(self, busy: bool) -> None:
        for b in (
            self._btn_sb_test,
            self._btn_sb_signin,
            self._btn_sb_signup,
            self._btn_sb_signout,
            self._btn_sb_push,
            self._btn_sb_pull,
        ):
            b.setEnabled(not busy)

    def _run_sb_task(self, action: str) -> None:
        if self._sb_worker is not None and self._sb_worker.isRunning():
            return
        url = self.sb_url_edit.text().strip()
        key = self.sb_key_edit.text().strip()
        self.db.set_setting("supabase_url", url)
        self.db.set_setting("supabase_key", key)
        self.db.set_setting("supabase_auto_sync", self.chk_sb_auto.isChecked())
        email = self.sb_email_edit.text().strip()
        password = self.sb_pass_edit.text()

        self._set_sb_busy(True)
        self._sb_status_lbl.setStyleSheet("font-size: 11px; color: #38BDF8;")
        self._sb_status_lbl.setText("Đang kết nối Supabase...")
        self._sb_worker = _SupabaseTaskWorker(action, self.db, url, key, email=email, password=password)
        self._sb_worker.done.connect(self._on_sb_task_done)
        self._sb_worker.start()

    def _on_sb_task_done(self, action: str, ok: bool, msg: str, _payload) -> None:
        self._set_sb_busy(False)
        self._sb_status_lbl.setStyleSheet(
            f"font-size: 11px; color: {'#34D399' if ok else '#FCA5A5'};"
        )
        self._sb_status_lbl.setText(msg)
        if action in ("signin", "signup") and ok:
            self.sb_pass_edit.clear()
        if action == "pull" and ok:
            self.library_changed.emit()
        self._refresh_sb_auth_ui()
    def _refresh_cache_label(self) -> None:
        st = get_pixmap_cache().stats()
        self._cache_lbl.setText(
            f"Đang giữ {st['count']}/{st['max_items']} ảnh thu nhỏ ({st['mb']} / {st['max_mb']} MB RAM)"
        )
        if hasattr(self, "_ram_status_lbl"):
            rss = get_process_memory_mb()
            mode_txt = "Siêu nhẹ" if st.get("low_ram") else "Tiêu chuẩn"
            self._ram_status_lbl.setText(
                f"RAM thực tế Nexus đang dùng: {rss:.1f} MB  •  Cache ảnh: {st['mb']} / {st['max_mb']} MB  •  Chế độ: {mode_txt}"
            )

    def _free_ram_now(self) -> None:
        before = get_process_memory_mb()
        get_pixmap_cache().clear()
        self.db.optimize_memory()
        trim_process_memory()
        after = get_process_memory_mb()
        self._refresh_cache_label()
        if hasattr(self, "_ram_status_lbl"):
            self._ram_status_lbl.setText(
                f"Đã giải phóng RAM: {before:.1f} MB → {after:.1f} MB  •  Cache ảnh đã dọn sạch (0 MB)"
            )

    def _clear_cache(self) -> None:
        get_pixmap_cache().clear()
        self._refresh_cache_label()

    def _refresh_cloud_status(self) -> None:
        if hasattr(self, "_cloud_status_lbl"):
            self._cloud_status_lbl.setText(self._cloud_mgr.get_sync_status(self.cloud_dir_edit.text().strip()))

    def _pick_cloud_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục đồng bộ Cloud")
        if folder:
            self.cloud_dir_edit.setText(folder)

    def _cloud_push_now(self) -> None:
        d = self.cloud_dir_edit.text().strip()
        if not d:
            QMessageBox.warning(self, "Chưa chọn thư mục", "Vui lòng chọn thư mục OneDrive / Google Drive trước.")
            return
        ok, msg = self._cloud_mgr.push_sync(self.db, Path(d))
        self._refresh_cloud_status()
        if ok:
            QMessageBox.information(self, "Đồng bộ thành công", msg)
        else:
            QMessageBox.warning(self, "Đồng bộ thất bại", msg)

    def _cloud_pull_now(self) -> None:
        d = self.cloud_dir_edit.text().strip()
        if not d:
            QMessageBox.warning(self, "Chưa chọn thư mục", "Vui lòng chọn thư mục OneDrive / Google Drive trước.")
            return
        ok, msg = self._cloud_mgr.pull_restore(self.db, Path(d))
        if ok:
            self.library_changed.emit()
            QMessageBox.information(self, "Khôi phục thành công", msg)
        else:
            QMessageBox.warning(self, "Khôi phục thất bại", msg)

    def _create_shortcut(self) -> None:
        _, ico_path = ensure_app_icons(ASSETS_DIR)
        ok, msg = create_desktop_shortcut(APP_ROOT, ico_path)
        if ok:
            QMessageBox.information(self, "Thành công", f"Đã tạo lối tắt trên Desktop:\n{msg}")
        else:
            QMessageBox.warning(self, "Không thể tạo lối tắt", msg)

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục chứa game")
        if folder:
            self.db.add_scan_folder(folder)
            self._folders.clear()
            for p in self.db.get_scan_folders():
                self._folders.addItem(p)

    def _remove_folder(self) -> None:
        row = self._folders.currentRow()
        if row >= 0:
            item = self._folders.takeItem(row)
            if item:
                self.db.remove_scan_folder(item.text())

    def _fetch_missing_art(self) -> None:
        self._btn_auto_art.setEnabled(False)
        self._art_progress.setValue(0)
        self._art_progress.show()
        self._art_status.setText("Đang kiểm tra các game chưa có ảnh bìa...")
        self._art_status.show()
        self._art_worker = _BatchArtworkWorker(self.db)
        self._art_worker.progress.connect(lambda p, t: (self._art_progress.setValue(p), self._art_status.setText(t)))
        self._art_worker.done.connect(self._on_art_done)
        self._art_worker.start()

    def _on_art_done(self, updated: int) -> None:
        self._btn_auto_art.setEnabled(True)
        if updated > 0:
            self.library_changed.emit()
        elif self._art_progress.value() == 0:
            self._art_status.setText("Tất cả game đều đã có ảnh bìa.")
            self._art_progress.setValue(100)

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Xuất sao lưu thư viện", str(APP_ROOT / "nexus_backup.json"), "JSON (*.json)"
        )
        if not path:
            return
        try:
            count = self.db.export_to_json(Path(path))
            QMessageBox.information(self, "Xuất thành công", f"Đã sao lưu {count} trò chơi vào:\n{path}")
        except Exception as exc:
            QMessageBox.warning(self, "Lỗi xuất file", str(exc))

    def _import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file sao lưu JSON", "", "JSON (*.json)")
        if not path:
            return
        try:
            imported, skipped = self.db.import_from_json(Path(path))
            self.library_changed.emit()
            QMessageBox.information(
                self,
                "Nhập thành công",
                f"Đã nhập {imported} trò chơi mới (bỏ qua {skipped} mục trùng/không hợp lệ).",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Lỗi nhập file", str(exc))

    def _save(self) -> None:
        self.db.set_setting("minimize_to_tray_on_launch", self.chk_min_launch.isChecked())
        self.db.set_setting("close_to_tray", self.chk_close_tray.isChecked())
        self.db.set_setting("auto_scan_on_startup", self.chk_auto_scan.isChecked())
        self.db.set_setting("show_launcher_dock", self.chk_launcher_dock.isChecked())
        self.db.set_setting("auto_check_updates", self.chk_auto_update.isChecked())
        self.db.set_setting("show_continue_banner", self.chk_continue_banner.isChecked())
        self.db.set_setting("discord_rpc_enabled", self.chk_discord_rpc.isChecked())

        chosen_theme = str(self.theme_combo.currentData())
        self.db.set_setting("theme_name", chosen_theme)
        self.theme_changed.emit(chosen_theme)

        chosen_hk = str(self.hotkey_combo.currentData())
        old_hk = str(self.db.get_setting("global_hotkey", "alt+space"))
        self.db.set_setting("global_hotkey", chosen_hk)
        if chosen_hk != old_hk:
            self.hotkey_changed.emit(chosen_hk)

        self.db.set_setting("low_ram_mode", self.chk_low_ram.isChecked())
        self.db.set_setting("trim_ram_on_tray", self.chk_trim_tray.isChecked())
        self.db.set_setting("pause_hardware_monitor", self.chk_pause_mon.isChecked())
        self.db.set_setting("auto_fetch_art_on_startup", self.chk_auto_art_start.isChecked())
        self.db.set_setting("game_mode_trim_ram", self.chk_gm_trim.isChecked())
        self.db.set_setting("game_mode_power_boost", self.chk_gm_power.isChecked())
        self.db.set_setting("game_mode_on_battery", self.chk_gm_batt.isChecked())
        self.db.set_setting("battery_warning_enabled", self.chk_batt_warn.isChecked())
        self.db.set_setting("ram_warning_enabled", self.chk_ram_warn.isChecked())
        self.db.set_setting("play_reminder_minutes", int(self.reminder_combo.currentData() or 0))
        self.db.set_setting("game_mode_throttle_apps", self.chk_gm_throttle.isChecked())
        self.db.set_setting("game_mode_throttle_list", self.throttle_list_edit.text().strip())
        self.db.set_setting("gamepad_enabled", self.chk_gamepad.isChecked())
        self.perf_settings_changed.emit()

        self.db.set_setting("cloud_sync_dir", self.cloud_dir_edit.text().strip())
        self.db.set_setting("cloud_sync_enabled", self.chk_cloud_auto.isChecked())
        self.db.set_setting("auto_backup_saves", self.chk_auto_save_backup.isChecked())
        self.db.set_setting("supabase_url", self.sb_url_edit.text().strip())
        self.db.set_setting("supabase_key", self.sb_key_edit.text().strip())
        self.db.set_setting("supabase_auto_sync", self.chk_sb_auto.isChecked())

        want_startup = self.chk_startup.isChecked()
        if want_startup != is_windows_startup_enabled():
            ok, msg = set_windows_startup(want_startup, APP_ROOT)
            if not ok:
                QMessageBox.warning(self, "Lưu ý khởi động cùng Windows", msg)
            else:
                self.db.set_setting("start_with_windows", want_startup)
        self.accept()

    def _stop_sb_worker(self) -> None:
        if self._sb_worker is not None and self._sb_worker.isRunning():
            self._sb_worker.wait(1500)

    def reject(self) -> None:
        self._stop_sb_worker()
        super().reject()

    def closeEvent(self, event) -> None:
        self._stop_sb_worker()
        super().closeEvent(event)
