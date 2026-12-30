from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from ... import APP_VERSION
from ...artwork_fetcher import download_artwork, search_game_artwork
from ...config import APP_ROOT, ASSETS_DIR, COVERS_DIR, HEROES_DIR
from ...database import GameDatabase
from ...icon_extractor import is_valid_image_file
from ...utils import (
    create_desktop_shortcut,
    ensure_app_icons,
    is_windows_startup_enabled,
    set_windows_startup,
)
from ..theme import THEMES, get_current_theme_name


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
            pct = int(((idx) / total) * 100)
            self.progress.emit(pct, f"Đang tìm ảnh cho: {g.title}...")
            try:
                results = search_game_artwork(g.title, timeout=6.0)
                if results:
                    first = results[0]
                    cover = download_artwork(first["cover_urls"], COVERS_DIR, f"auto_{g.id}_cov", (900, 1350), timeout=8.0)
                    hero = download_artwork(first["hero_urls"], HEROES_DIR, f"auto_{g.id}_hero", (1920, 700), timeout=8.0)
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
    check_updates_requested = pyqtSignal()

    def __init__(self, db: GameDatabase, parent=None):
        super().__init__(parent)
        self.db = db
        self._art_worker: Optional[_BatchArtworkWorker] = None

        self.setWindowTitle("Cài đặt — Nexus Game Launcher")
        self.resize(580, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(14)

        hdr = QLabel("Cài đặt ứng dụng")
        hdr.setStyleSheet("font-size: 18px; font-weight: 800; color: #F8FAFC;")
        layout.addWidget(hdr)

        # Behavior card
        beh_card = QFrame()
        beh_card.setObjectName("MonitorCard")
        bl = QVBoxLayout(beh_card)
        bl.setContentsMargins(16, 14, 16, 14)
        bl.setSpacing(10)
        bt = QLabel("HÀNH VI & KHỞI ĐỘNG")
        bt.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; letter-spacing: 0.6px;")
        bl.addWidget(bt)

        self.chk_min_launch = QCheckBox("Thu nhỏ xuống khay hệ thống (System Tray) khi bấm Chơi game")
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

        self.chk_launcher_dock = QCheckBox("Hiển thị thanh Trình khởi chạy nhanh (Steam, Epic, Riot...) ở màn hình chính")
        self.chk_launcher_dock.setChecked(bool(self.db.get_setting("show_launcher_dock", True)))
        bl.addWidget(self.chk_launcher_dock)

        self.chk_auto_update = QCheckBox("Tự động kiểm tra bản cập nhật mới từ GitHub khi mở app")
        self.chk_auto_update.setChecked(bool(self.db.get_setting("auto_check_updates", True)))
        bl.addWidget(self.chk_auto_update)

        theme_row = QHBoxLayout()
        tlbl = QLabel("Tông màu giao diện:")
        tlbl.setStyleSheet("font-size: 13px; color: #F1F5F9;")
        self.theme_combo = QComboBox()
        for tkey, tinfo in THEMES.items():
            self.theme_combo.addItem(tinfo["label"], tkey)
        tidx = self.theme_combo.findData(str(self.db.get_setting("theme_name", get_current_theme_name())))
        if tidx >= 0:
            self.theme_combo.setCurrentIndex(tidx)
        theme_row.addWidget(tlbl)
        theme_row.addWidget(self.theme_combo, 1)
        bl.addLayout(theme_row)

        layout.addWidget(beh_card)

        # Quick Desktop Shortcut + Version Updates card
        sc_card = QFrame()
        sc_card.setObjectName("MonitorCard")
        sl = QHBoxLayout(sc_card)
        sl.setContentsMargins(16, 12, 16, 12)
        sl_text = QVBoxLayout()
        st = QLabel(f"LỐI TẮT & PHIÊN BẢN (v{APP_VERSION})")
        st.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; letter-spacing: 0.6px;")
        sd = QLabel("Tạo biểu tượng ngoài Desktop hoặc kiểm tra bản Release mới nhất từ GitHub.")
        sd.setWordWrap(True)
        sd.setStyleSheet("font-size: 12px; color: #CBD5E1;")
        sl_text.addWidget(st)
        sl_text.addWidget(sd)
        sl.addLayout(sl_text, 1)

        btn_check_upd = QPushButton("Kiểm tra cập nhật")
        btn_check_upd.setObjectName("SecondaryButton")
        btn_check_upd.setCursor(Qt.PointingHandCursor)
        btn_check_upd.clicked.connect(self.check_updates_requested.emit)
        sl.addWidget(btn_check_upd)

        btn_shortcut = QPushButton("Tạo lối tắt Desktop")
        btn_shortcut.setObjectName("AccentButton")
        btn_shortcut.setCursor(Qt.PointingHandCursor)
        btn_shortcut.clicked.connect(self._create_shortcut)
        sl.addWidget(btn_shortcut)
        layout.addWidget(sc_card)

        # Scan folders card
        fld_card = QFrame()
        fld_card.setObjectName("MonitorCard")
        fl = QVBoxLayout(fld_card)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(8)
        fh = QHBoxLayout()
        ft = QLabel("THƯ MỤC GAME ĐÃ LƯU")
        ft.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; letter-spacing: 0.6px;")
        fh.addWidget(ft)
        fh.addStretch()
        b_add_f = QPushButton("+ Thêm")
        b_add_f.clicked.connect(self._add_folder)
        b_rem_f = QPushButton("− Xóa")
        b_rem_f.clicked.connect(self._remove_folder)
        fh.addWidget(b_add_f)
        fh.addWidget(b_rem_f)
        fl.addLayout(fh)
        self._folders = QListWidget()
        self._folders.setFixedHeight(78)
        for p in self.db.get_scan_folders():
            self._folders.addItem(p)
        fl.addWidget(self._folders)
        layout.addWidget(fld_card)

        # Library Tools card
        tools_card = QFrame()
        tools_card.setObjectName("MonitorCard")
        tl = QVBoxLayout(tools_card)
        tl.setContentsMargins(16, 14, 16, 14)
        tl.setSpacing(10)
        tt = QLabel("CÔNG CỤ THƯ VIỆN & SAO LƯU")
        tt.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; letter-spacing: 0.6px;")
        tl.addWidget(tt)

        tr = QHBoxLayout()
        self._btn_auto_art = QPushButton("Tự tải ảnh bìa còn thiếu")
        self._btn_auto_art.clicked.connect(self._fetch_missing_art)
        btn_exp = QPushButton("Xuất sao lưu JSON")
        btn_exp.clicked.connect(self._export_json)
        btn_imp = QPushButton("Nhập sao lưu JSON")
        btn_imp.clicked.connect(self._import_json)
        tr.addWidget(self._btn_auto_art)
        tr.addWidget(btn_exp)
        tr.addWidget(btn_imp)
        tl.addLayout(tr)

        self._art_progress = QProgressBar()
        self._art_progress.hide()
        self._art_status = QLabel("")
        self._art_status.setStyleSheet("font-size: 11px; color: #94A3B8;")
        self._art_status.hide()
        tl.addWidget(self._art_progress)
        tl.addWidget(self._art_status)
        layout.addWidget(tools_card)

        layout.addStretch()

        # Footer Save/Close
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
        layout.addLayout(footer)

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
        chosen_theme = str(self.theme_combo.currentData())
        self.db.set_setting("theme_name", chosen_theme)
        self.theme_changed.emit(chosen_theme)

        want_startup = self.chk_startup.isChecked()
        if want_startup != is_windows_startup_enabled():
            ok, msg = set_windows_startup(want_startup, APP_ROOT)
            if not ok:
                QMessageBox.warning(self, "Lưu ý khởi động cùng Windows", msg)
            else:
                self.db.set_setting("start_with_windows", want_startup)
        self.accept()
