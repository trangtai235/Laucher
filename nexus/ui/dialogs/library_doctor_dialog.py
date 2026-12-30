import os
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...database import GameDatabase
from ...library_doctor import clean_orphan_cache_files, scan_library_health
from ...utils import (
    compute_dir_size_bytes,
    format_disk_size,
    get_fixed_drives_usage,
    open_folder_in_explorer,
)
from ..theme import get_current_theme, get_ui_glyph_url


def _fmt_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


class _SizeScanWorker(QThread):
    progress = pyqtSignal(int, int, str)  # done, total, title
    item_measured = pyqtSignal(int, int)  # game_id, size_bytes
    finished_all = pyqtSignal(int)        # total_measured

    def __init__(self, targets: list[tuple[int, str, str]]):
        super().__init__()
        self._targets = targets

    def run(self):
        total = len(self._targets)
        measured = 0
        for idx, (gid, title, folder) in enumerate(self._targets, start=1):
            if self.isInterruptionRequested():
                break
            self.progress.emit(idx, total, title)
            sz = compute_dir_size_bytes(folder, cancel_check=self.isInterruptionRequested)
            if self.isInterruptionRequested():
                break
            if sz > 0:
                self.item_measured.emit(gid, sz)
                measured += 1
        self.finished_all.emit(measured)


class LibraryDoctorDialog(QDialog):
    library_changed = pyqtSignal()

    def __init__(self, db: GameDatabase, initial_tab: int = 0, parent=None):
        super().__init__(parent)
        self.db = db
        self._report: dict = {}
        self._size_worker: Optional[_SizeScanWorker] = None
        self._changed = False

        self.setWindowTitle("Kiểm tra, Dọn rác & Dung lượng ổ đĩa (Library Doctor)")
        self.resize(690, 560)
        self.setMinimumSize(560, 450)
        theme = get_current_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        hdr = QLabel("Library Doctor — Kiểm tra & Dọn rác")
        hdr.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {theme['text_primary']};")
        root.addWidget(hdr)

        sub = QLabel(
            "Tìm game mất tệp .exe, dọn ảnh rác và theo dõi dung lượng cài đặt từng game cùng ổ cứng trống."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet(f"font-size: 12px; color: {theme['text_secondary']};")
        root.addWidget(sub)

        self.tabs = QTabWidget()
        self.tabs.tabBar().setElideMode(Qt.ElideNone)
        self.tabs.tabBar().setUsesScrollButtons(False)
        self.tabs.addTab(self._build_health_tab(), "Sức khỏe && Dọn rác")
        self.tabs.addTab(self._build_storage_tab(), "Ổ đĩa && Dung lượng")
        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)
        root.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        btn_rescan = QPushButton("Quét lại")
        btn_rescan.setObjectName("SecondaryButton")
        btn_rescan.setCursor(Qt.PointingHandCursor)
        btn_rescan.clicked.connect(self._rescan_all)
        footer.addWidget(btn_rescan)
        footer.addStretch()
        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        root.addLayout(footer)

        self.rescan()
        self._refresh_storage_tab()

    # ---------- Tab 1: Health & Orphan Cleaner ----------
    def _build_health_tab(self) -> QWidget:
        theme = get_current_theme()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(12)

        miss_card = QFrame()
        miss_card.setObjectName("MonitorCard")
        ml = QVBoxLayout(miss_card)
        ml.setContentsMargins(16, 13, 16, 13)
        ml.setSpacing(8)
        self._miss_hdr = QLabel("GAME MẤT TỆP KHỞI CHẠY (.EXE / .LNK)")
        self._miss_hdr.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        ml.addWidget(self._miss_hdr)

        check_url = get_ui_glyph_url("check_light")
        self._miss_list = QListWidget()
        self._miss_list.setStyleSheet(
            f"QListWidget {{ background-color: {theme['bg']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 4px; }}"
            f"QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}"
            f"QListWidget::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1.5px solid {theme['border_strong']}; background-color: {theme['surface']}; }}"
            f"QListWidget::indicator:checked {{ background-color: {theme['danger']}; border-color: {theme['danger']}; image: url(\"{check_url}\"); }}"
        )
        ml.addWidget(self._miss_list, 1)

        m_row = QHBoxLayout()
        m_row.addStretch()
        self._btn_remove_miss = QPushButton("Xóa các game đã chọn khỏi thư viện")
        self._btn_remove_miss.setObjectName("DangerButton")
        self._btn_remove_miss.setCursor(Qt.PointingHandCursor)
        self._btn_remove_miss.clicked.connect(self._remove_missing_selected)
        m_row.addWidget(self._btn_remove_miss)
        ml.addLayout(m_row)
        lay.addWidget(miss_card, 1)

        cache_card = QFrame()
        cache_card.setObjectName("MonitorCard")
        cl = QVBoxLayout(cache_card)
        cl.setContentsMargins(16, 13, 16, 13)
        cl.setSpacing(8)
        ct = QLabel("ẢNH BÌA & ICON THỪA (ORPHAN CACHE)")
        ct.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        cl.addWidget(ct)

        crow = QHBoxLayout()
        self._orphan_lbl = QLabel("Đang quét...")
        self._orphan_lbl.setWordWrap(True)
        self._orphan_lbl.setStyleSheet(f"font-size: 13px; color: {theme['text_primary']};")
        crow.addWidget(self._orphan_lbl, 1)
        self._btn_clean_orphans = QPushButton("Dọn ảnh rác ngay")
        self._btn_clean_orphans.setObjectName("AccentButton")
        self._btn_clean_orphans.setCursor(Qt.PointingHandCursor)
        self._btn_clean_orphans.clicked.connect(self._clean_orphans)
        crow.addWidget(self._btn_clean_orphans)
        cl.addLayout(crow)
        lay.addWidget(cache_card)
        return page

    # ---------- Tab 2: Disk Drives & Game Install Sizes ----------
    def _build_storage_tab(self) -> QWidget:
        theme = get_current_theme()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(12)

        drv_card = QFrame()
        drv_card.setObjectName("MonitorCard")
        dl = QVBoxLayout(drv_card)
        dl.setContentsMargins(16, 12, 16, 12)
        dl.setSpacing(7)
        dt = QLabel("DUNG LƯỢNG Ổ ĐĨA TRỐNG TRÊN LAPTOP")
        dt.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        dl.addWidget(dt)
        self._drives_lay = QVBoxLayout()
        self._drives_lay.setSpacing(6)
        dl.addLayout(self._drives_lay)
        lay.addWidget(drv_card)

        size_card = QFrame()
        size_card.setObjectName("MonitorCard")
        sl = QVBoxLayout(size_card)
        sl.setContentsMargins(16, 12, 16, 12)
        sl.setSpacing(8)
        sh = QHBoxLayout()
        st = QLabel("DUNG LƯỢNG CÀI ĐẶT TỪNG GAME")
        st.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        sh.addWidget(st)
        sh.addStretch()
        self._btn_measure = QPushButton("Đo dung lượng các game")
        self._btn_measure.setObjectName("AccentButton")
        self._btn_measure.setCursor(Qt.PointingHandCursor)
        self._btn_measure.clicked.connect(self._start_size_scan)
        sh.addWidget(self._btn_measure)
        sl.addLayout(sh)

        self._size_progress = QProgressBar()
        self._size_progress.setFixedHeight(8)
        self._size_progress.setTextVisible(False)
        self._size_progress.hide()
        sl.addWidget(self._size_progress)

        self._size_status = QLabel("Bấm 'Đo dung lượng các game' để tính toán chạy nền (không làm đơ giao diện).")
        self._size_status.setStyleSheet(f"font-size: 11px; color: {theme['text_muted']};")
        sl.addWidget(self._size_status)

        self._size_list = QListWidget()
        self._size_list.setStyleSheet(
            f"QListWidget {{ background-color: {theme['bg']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 4px; }}"
            f"QListWidget::item {{ padding: 6px 9px; border-radius: 6px; }}"
        )
        sl.addWidget(self._size_list, 1)

        s_act = QHBoxLayout()
        btn_open = QPushButton("Mở thư mục game")
        btn_open.setObjectName("SecondaryButton")
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.clicked.connect(self._open_selected_game_folder)
        btn_uninst = QPushButton("Gỡ ứng dụng (Windows)")
        btn_uninst.setObjectName("SecondaryButton")
        btn_uninst.setCursor(Qt.PointingHandCursor)
        btn_uninst.clicked.connect(self._open_windows_apps)
        s_act.addWidget(btn_open)
        s_act.addWidget(btn_uninst)
        s_act.addStretch()
        sl.addLayout(s_act)
        lay.addWidget(size_card, 1)
        return page

    def _clear_drives(self) -> None:
        while self._drives_lay.count():
            item = self._drives_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _refresh_storage_tab(self) -> None:
        theme = get_current_theme()
        self._clear_drives()
        drives = get_fixed_drives_usage()
        if not drives:
            lbl = QLabel("Không đọc được thông tin ổ đĩa.")
            lbl.setStyleSheet(f"font-size: 12px; color: {theme['text_muted']};")
            self._drives_lay.addWidget(lbl)
        else:
            for d in drives:
                row_w = QWidget()
                rl = QVBoxLayout(row_w)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(3)
                top = QHBoxLayout()
                dlbl = QLabel(f"Ổ {d['drive']}")
                dlbl.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {theme['text_primary']};")
                vtxt = f"Còn trống {d['free_gb']:.1f} GB / {d['total_gb']:.1f} GB ({d['percent']:.0f}% đã dùng)"
                vlbl = QLabel(vtxt)
                vlbl.setStyleSheet(f"font-size: 11px; color: {theme['text_secondary']};")
                top.addWidget(dlbl)
                top.addStretch()
                top.addWidget(vlbl)
                rl.addLayout(top)
                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setValue(max(0, min(100, int(round(d["percent"])))))
                bar.setTextVisible(False)
                bar.setFixedHeight(6)
                bcol = "#EF4444" if d["percent"] >= 88 else ("#F59E0B" if d["percent"] >= 75 else theme["accent"])
                bar.setStyleSheet(
                    f"QProgressBar {{ background-color: {theme['bg']}; border: none; border-radius: 3px; }}"
                    f"QProgressBar::chunk {{ background-color: {bcol}; border-radius: 3px; }}"
                )
                rl.addWidget(bar)
                self._drives_lay.addWidget(row_w)

        games = self.db.list_games(include_hidden=False)
        games.sort(key=lambda g: (int(g.install_size_bytes or 0), g.title.lower()), reverse=True)
        self._size_list.clear()
        total_measured = sum(max(0, int(g.install_size_bytes or 0)) for g in games)
        for g in games:
            sz_txt = format_disk_size(g.install_size_bytes) or "Chưa đo"
            item = QListWidgetItem(f"{g.title}   —   {sz_txt}")
            item.setData(Qt.UserRole, g.id)
            self._size_list.addItem(item)
        if total_measured > 0:
            self._size_status.setText(f"Tổng dung lượng đã đo: {format_disk_size(total_measured)} ({len(games)} trò chơi).")

    def _start_size_scan(self) -> None:
        if self._size_worker and self._size_worker.isRunning():
            return
        targets: list[tuple[int, str, str]] = []
        for g in self.db.list_games(include_hidden=False):
            if g.id is None:
                continue
            folder = (g.install_dir or "").strip()
            if not folder and (g.launch_type or "exe").lower() == "exe" and g.executable_path:
                folder = str(Path(g.executable_path).parent)
            if folder and Path(folder).is_dir():
                targets.append((g.id, g.title, folder))
        if not targets:
            self._size_status.setText("Không có game nào có thư mục cài đặt hợp lệ để đo.")
            return
        self._btn_measure.setEnabled(False)
        self._size_progress.setRange(0, len(targets))
        self._size_progress.setValue(0)
        self._size_progress.show()
        self._size_worker = _SizeScanWorker(targets)
        self._size_worker.progress.connect(
            lambda done, tot, title: (
                self._size_progress.setValue(done),
                self._size_status.setText(f"Đang đo ({done}/{tot}): {title}..."),
            )
        )
        self._size_worker.item_measured.connect(self._on_item_measured)
        self._size_worker.finished_all.connect(self._on_size_scan_done)
        self._size_worker.start()

    def _on_item_measured(self, gid: int, size_bytes: int) -> None:
        self.db.update_game_install_size(gid, size_bytes)
        self._changed = True

    def _on_size_scan_done(self, count: int) -> None:
        self._btn_measure.setEnabled(True)
        self._size_progress.hide()
        self._refresh_storage_tab()
        self._size_status.setText(f"Đã đo xong dung lượng cho {count} trò chơi!")
        if self._changed:
            self.library_changed.emit()

    def _open_selected_game_folder(self) -> None:
        item = self._size_list.currentItem()
        if not item:
            return
        gid = item.data(Qt.UserRole)
        g = self.db.get_game(int(gid)) if gid is not None else None
        if g:
            open_folder_in_explorer(g.install_dir or g.working_dir or g.executable_path)

    def _open_windows_apps(self) -> None:
        try:
            os.startfile("ms-settings:appsfeatures")
        except Exception:
            pass

    def _rescan_all(self) -> None:
        self.rescan()
        self._refresh_storage_tab()

    def rescan(self) -> None:
        self._report = scan_library_health(self.db)
        missing = self._report.get("missing_games", [])
        orphans = self._report.get("orphan_files", [])
        obytes = int(self._report.get("orphan_bytes", 0))

        self._miss_list.clear()
        self._miss_hdr.setText(f"GAME MẤT TỆP KHỞI CHẠY ({len(missing)} game)")
        if not missing:
            ok_item = QListWidgetItem("✓ Tất cả game trong thư viện đều còn tệp khởi chạy hợp lệ!")
            ok_item.setFlags(Qt.NoItemFlags)
            self._miss_list.addItem(ok_item)
            self._btn_remove_miss.setEnabled(False)
        else:
            for g in missing:
                item = QListWidgetItem(f"{g.title}   —   {g.executable_path}")
                item.setData(Qt.UserRole, g.id)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked)
                self._miss_list.addItem(item)
            self._btn_remove_miss.setEnabled(True)

        if orphans:
            self._orphan_lbl.setText(
                f"Phát hiện {len(orphans)} tệp ảnh không còn game nào sử dụng ({_fmt_bytes(obytes)})."
            )
            self._btn_clean_orphans.setEnabled(True)
        else:
            self._orphan_lbl.setText("✓ Bộ nhớ đệm ảnh đang rất sạch — không có ảnh rác thừa!")
            self._btn_clean_orphans.setEnabled(False)

    def _remove_missing_selected(self) -> None:
        ids: list[int] = []
        for i in range(self._miss_list.count()):
            it = self._miss_list.item(i)
            gid = it.data(Qt.UserRole)
            if gid is not None and it.checkState() == Qt.Checked:
                ids.append(int(gid))
        if not ids:
            return
        ans = QMessageBox.question(
            self,
            "Xác nhận xóa",
            f"Xóa {len(ids)} trò chơi bị mất tệp khỏi Nexus?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            for gid in ids:
                self.db.delete_game(gid)
            self.library_changed.emit()
            self.rescan()
            self._refresh_storage_tab()

    def _clean_orphans(self) -> None:
        files: list[Path] = self._report.get("orphan_files", [])
        if not files:
            return
        deleted, freed = clean_orphan_cache_files(files)
        QMessageBox.information(
            self,
            "Đã dọn rác xong",
            f"Đã xóa {deleted} ảnh thừa, giải phóng {_fmt_bytes(freed)}.",
        )
        self.rescan()

    def closeEvent(self, event):
        if self._size_worker and self._size_worker.isRunning():
            self._size_worker.requestInterruption()
            self._size_worker.wait(1000)
        super().closeEvent(event)
