from pathlib import Path
from typing import Optional

import psutil
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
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
from ...hotkey import HOTKEY_PRESETS, SCREENSHOT_HOTKEY_PRESETS
from ...icon_extractor import is_valid_image_file
from ...pixmap_cache import get_pixmap_cache
from ...supabase_sync import load_profile_from_db, load_session_from_db
from ...utils import (
    create_desktop_shortcut,
    ensure_app_icons,
    is_windows_startup_enabled,
    set_windows_startup,
)
from ..theme import get_all_themes, get_current_theme_name
from .account_dialog import format_sync_time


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


class SettingsDialog(QDialog):
    library_changed = pyqtSignal()
    theme_changed = pyqtSignal(str)
    customize_theme_requested = pyqtSignal()
    hotkey_changed = pyqtSignal(str)
    check_updates_requested = pyqtSignal()
    open_palette_requested = pyqtSignal()
    open_doctor_requested = pyqtSignal()
    perf_settings_changed = pyqtSignal()
    account_requested = pyqtSignal()

    def __init__(self, db: GameDatabase, initial_tab: int = 0, update_result=None, parent=None):
        super().__init__(parent)
        self.db = db
        self._update_result = update_result
        self._art_worker: Optional[_BatchArtworkWorker] = None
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

        self.chk_social_notif = QCheckBox(
            "Thông báo tin nhắn && lời mời kết bạn ở khay hệ thống (tự tắt khi Đang bận / đang chơi)"
        )
        self.chk_social_notif.setChecked(bool(self.db.get_setting("social_notifications_enabled", True)))
        bl.addWidget(self.chk_social_notif)

        self.chk_free_radar = QCheckBox("Hiển thị Radar Game miễn phí hàng tuần từ Epic Games Store")
        self.chk_free_radar.setChecked(bool(self.db.get_setting("free_games_radar_enabled", True)))
        bl.addWidget(self.chk_free_radar)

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

        self.chk_play_hibernate = QCheckBox("Đóng băng toàn bộ UI khi đang chơi game để nhường 100% RAM/CPU")
        self.chk_play_hibernate.setChecked(bool(self.db.get_setting("auto_hibernate_while_playing", True)))
        ll.addWidget(self.chk_play_hibernate)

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

        ss_row = QHBoxLayout()
        ss_row.addWidget(QLabel("Phím chụp ảnh màn hình nhanh:"))
        self.ss_hotkey_combo = QComboBox()
        for key, (label, _, _) in SCREENSHOT_HOTKEY_PRESETS.items():
            self.ss_hotkey_combo.addItem(label, key)
        cur_ss = str(self.db.get_setting("screenshot_hotkey", "alt+shift+s"))
        sidx = self.ss_hotkey_combo.findData(cur_ss)
        if sidx >= 0:
            self.ss_hotkey_combo.setCurrentIndex(sidx)
        ss_row.addWidget(self.ss_hotkey_combo, 1)
        hl.addLayout(ss_row)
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

        # Sleek 1-row Nexus Account Summary Card
        acct_card, al = self._card("TÀI KHOẢN NEXUS")
        acct_row = QHBoxLayout()
        acct_row.setSpacing(12)
        acct_info = QVBoxLayout()
        acct_info.setSpacing(2)
        self._acct_summary_lbl = QLabel()
        self._acct_summary_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #F8FAFC;")
        self._acct_sub_lbl = QLabel()
        self._acct_sub_lbl.setWordWrap(True)
        self._acct_sub_lbl.setStyleSheet("font-size: 12px; color: #94A3B8;")
        acct_info.addWidget(self._acct_summary_lbl)
        acct_info.addWidget(self._acct_sub_lbl)
        acct_row.addLayout(acct_info, 1)

        self._btn_manage_account = QPushButton("Đăng nhập / Đăng ký")
        self._btn_manage_account.setObjectName("AccentButton")
        self._btn_manage_account.setCursor(Qt.PointingHandCursor)
        self._btn_manage_account.setFixedHeight(34)
        self._btn_manage_account.clicked.connect(self.account_requested.emit)
        acct_row.addWidget(self._btn_manage_account)
        al.addLayout(acct_row)
        self.refresh_account_summary()
        lay.addWidget(acct_card)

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
    def refresh_account_summary(self) -> None:
        if not hasattr(self, "_acct_summary_lbl"):
            return
        sess = load_session_from_db(self.db)
        if sess is not None:
            prof = load_profile_from_db(self.db)
            self._acct_summary_lbl.setText(f"Đã đăng nhập: {prof.display_name}")
            self._acct_summary_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #34D399;")
            last_txt = format_sync_time(prof.last_synced_at)
            sub_parts = [p for p in (prof.email, f"Đồng bộ: {last_txt}") if p]
            self._acct_sub_lbl.setText("  •  ".join(sub_parts))
            self._btn_manage_account.setText("Quản lý tài khoản...")
        else:
            self._acct_summary_lbl.setText("Chưa đăng nhập (Chế độ Khách)")
            self._acct_summary_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #F8FAFC;")
            self._acct_sub_lbl.setText(
                "Đăng nhập để lưu hồ sơ game thủ & đồng bộ thư viện tự động qua mọi máy tính."
            )
            self._btn_manage_account.setText("Đăng nhập / Đăng ký")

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
        self.db.set_setting("social_notifications_enabled", self.chk_social_notif.isChecked())
        self.db.set_setting("free_games_radar_enabled", self.chk_free_radar.isChecked())

        chosen_theme = str(self.theme_combo.currentData())
        self.db.set_setting("theme_name", chosen_theme)
        self.theme_changed.emit(chosen_theme)

        chosen_hk = str(self.hotkey_combo.currentData())
        old_hk = str(self.db.get_setting("global_hotkey", "alt+space"))
        self.db.set_setting("global_hotkey", chosen_hk)
        if chosen_hk != old_hk:
            self.hotkey_changed.emit(chosen_hk)
        self.db.set_setting("screenshot_hotkey", str(self.ss_hotkey_combo.currentData()))

        self.db.set_setting("low_ram_mode", self.chk_low_ram.isChecked())
        self.db.set_setting("trim_ram_on_tray", self.chk_trim_tray.isChecked())
        self.db.set_setting("auto_hibernate_while_playing", self.chk_play_hibernate.isChecked())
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

        want_startup = self.chk_startup.isChecked()
        if want_startup != is_windows_startup_enabled():
            ok, msg = set_windows_startup(want_startup, APP_ROOT)
            if not ok:
                QMessageBox.warning(self, "Lưu ý khởi động cùng Windows", msg)
            else:
                self.db.set_setting("start_with_windows", want_startup)
        self.accept()
