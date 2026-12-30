from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ...config import COVERS_DIR, HEROES_DIR, ICONS_DIR, get_platform_info
from ...database import GameDatabase
from ...icon_extractor import cache_image_copy, extract_exe_icon, find_local_folder_art
from ...models import DiscoveredGame, Game
from ...scanners import SCANNER_LABELS, ScannerManager


class _ScanWorker(QThread):
    progress = pyqtSignal(int, str)
    finished_scan = pyqtSignal(list)

    def __init__(
        self,
        db: GameDatabase,
        sources: list[str],
        custom_folders: list[str],
        include_common: bool,
    ):
        super().__init__()
        self.db = db
        self.sources = sources
        self.custom_folders = custom_folders
        self.include_common = include_common

    def run(self):
        mgr = ScannerManager(self.db)
        results = mgr.scan_all(
            sources=self.sources,
            custom_folders=self.custom_folders,
            include_common_folders=self.include_common,
            progress_cb=lambda pct, text: self.progress.emit(pct, text),
        )
        self.finished_scan.emit(results)


class ScannerDialog(QDialog):
    def __init__(
        self,
        db: GameDatabase,
        initial_folder: Optional[str] = None,
        auto_start: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.db = db
        self.imported_count = 0
        self.should_fetch_art = True
        self._discovered: list[DiscoveredGame] = []
        self._worker: Optional[_ScanWorker] = None
        self._source_checks: dict[str, QCheckBox] = {}

        if initial_folder:
            self.db.add_scan_folder(initial_folder)

        self.setWindowTitle("Quét trò chơi tự động trên laptop")
        self.resize(840, 640)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel("Quét & Nhập game tự động")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #F8FAFC;")
        layout.addWidget(title)

        sub = QLabel(
            "Chọn các nền tảng hoặc thư mục chứa game trên laptop. Nexus sẽ tự phát hiện, "
            "lấy ảnh bìa/icon và bỏ qua các game đã có sẵn trong thư viện."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("font-size: 12px; color: #94A3B8;")
        layout.addWidget(sub)

        # Sources checkbox grid
        src_grid = QGridLayout()
        src_grid.setSpacing(8)
        for idx, (key, label) in enumerate(SCANNER_LABELS.items()):
            cb = QCheckBox(label)
            cb.setChecked(True if not initial_folder else key == "custom")
            self._source_checks[key] = cb
            src_grid.addWidget(cb, idx // 4, idx % 4)
        layout.addLayout(src_grid)

        # Custom folders box
        folder_hdr = QHBoxLayout()
        flbl = QLabel("Thư mục game tự chọn (kèm tự dò C:\\Games, D:\\Games, E:\\Games):")
        flbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #CBD5E1;")
        folder_hdr.addWidget(flbl)
        folder_hdr.addStretch()
        btn_add_dir = QPushButton("+ Thêm thư mục")
        btn_add_dir.clicked.connect(self._add_folder)
        btn_rem_dir = QPushButton("− Xóa")
        btn_rem_dir.clicked.connect(self._remove_folder)
        folder_hdr.addWidget(btn_add_dir)
        folder_hdr.addWidget(btn_rem_dir)
        layout.addLayout(folder_hdr)

        self._folders_list = QListWidget()
        self._folders_list.setFixedHeight(78)
        for f in self.db.get_scan_folders():
            self._folders_list.addItem(f)
        layout.addWidget(self._folders_list)

        # Scan button + progress bar
        scan_row = QHBoxLayout()
        self._btn_scan = QPushButton("Bắt đầu quét")
        self._btn_scan.setObjectName("AccentButton")
        self._btn_scan.setFixedHeight(36)
        self._btn_scan.setCursor(Qt.PointingHandCursor)
        self._btn_scan.clicked.connect(self._start_scan)
        scan_row.addWidget(self._btn_scan)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(True)
        scan_row.addWidget(self._progress, 1)
        layout.addLayout(scan_row)

        self._status_lbl = QLabel("Sẵn sàng quét.")
        self._status_lbl.setStyleSheet("font-size: 12px; color: #94A3B8;")
        layout.addWidget(self._status_lbl)

        # Results table
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Chọn", "Tên trò chơi", "Nền tảng", "Trạng thái / Đường dẫn"])
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.Stretch)
        self._table.setColumnWidth(0, 56)
        self._table.setColumnWidth(1, 240)
        self._table.setColumnWidth(2, 125)
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.itemChanged.connect(self._update_import_btn_text)
        layout.addWidget(self._table, 1)

        self._chk_auto_art = QCheckBox("Tự động tải ảnh bìa online cho game chưa có ảnh sau khi nhập")
        self._chk_auto_art.setChecked(True)
        layout.addWidget(self._chk_auto_art)

        # Bottom action buttons
        bottom = QHBoxLayout()
        btn_sel_new = QPushButton("Chọn tất cả game mới")
        btn_sel_new.clicked.connect(self._select_all_new)
        btn_sel_none = QPushButton("Bỏ chọn tất cả")
        btn_sel_none.clicked.connect(self._deselect_all)
        bottom.addWidget(btn_sel_new)
        bottom.addWidget(btn_sel_none)
        bottom.addStretch()

        btn_cancel = QPushButton("Đóng")
        btn_cancel.clicked.connect(self.reject)
        self._btn_import = QPushButton("Nhập game đã chọn")
        self._btn_import.setObjectName("PlayButton")
        self._btn_import.setEnabled(False)
        self._btn_import.setCursor(Qt.PointingHandCursor)
        self._btn_import.clicked.connect(self._import_selected)
        bottom.addWidget(btn_cancel)
        bottom.addWidget(self._btn_import)
        layout.addLayout(bottom)

        if auto_start or initial_folder:
            self._start_scan()

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục chứa game")
        if not folder:
            return
        self.db.add_scan_folder(folder)
        self._folders_list.clear()
        for f in self.db.get_scan_folders():
            self._folders_list.addItem(f)
        self._source_checks["custom"].setChecked(True)

    def _remove_folder(self) -> None:
        row = self._folders_list.currentRow()
        if row < 0:
            return
        item = self._folders_list.takeItem(row)
        if item:
            self.db.remove_scan_folder(item.text())

    def _start_scan(self) -> None:
        sources = [k for k, cb in self._source_checks.items() if cb.isChecked()]
        if not sources:
            self._status_lbl.setText("Hãy chọn ít nhất 1 nguồn để quét.")
            return
        self._btn_scan.setEnabled(False)
        self._btn_import.setEnabled(False)
        self._table.setRowCount(0)
        self._progress.setValue(0)
        custom_folders = [self._folders_list.item(i).text() for i in range(self._folders_list.count())]

        self._worker = _ScanWorker(self.db, sources, custom_folders, include_common=True)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_scan.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, pct: int, text: str) -> None:
        self._progress.setValue(pct)
        self._status_lbl.setText(text)

    def _on_finished(self, results: list[DiscoveredGame]) -> None:
        self._btn_scan.setEnabled(True)
        self.populate_results(results)

    def populate_results(self, results: list[DiscoveredGame]) -> None:
        self._discovered = results
        self._table.blockSignals(True)
        self._table.setRowCount(len(results))
        new_count = 0
        for row, g in enumerate(results):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if g.already_exists:
                chk.setCheckState(Qt.Unchecked)
            else:
                chk.setCheckState(Qt.Checked)
                new_count += 1
            chk.setTextAlignment(Qt.AlignCenter)
            self._table.setItem(row, 0, chk)

            t_item = QTableWidgetItem(g.title)
            t_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self._table.setItem(row, 1, t_item)

            pinfo = get_platform_info(g.platform)
            p_item = QTableWidgetItem(pinfo["label"])
            p_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            p_item.setForeground(QColor(pinfo["color"]))
            self._table.setItem(row, 2, p_item)

            status = f"[Đã có]  {g.executable_path}" if g.already_exists else g.executable_path
            s_item = QTableWidgetItem(status)
            s_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if g.already_exists:
                s_item.setForeground(QColor("#64748B"))
            self._table.setItem(row, 3, s_item)
        self._table.blockSignals(False)

        if not results:
            self._status_lbl.setText(
                "Không tìm thấy game tự động. Bạn có thể bấm '+ Thêm thư mục' hoặc thêm thủ công file .exe."
            )
        else:
            self._status_lbl.setText(f"Tìm thấy {len(results)} trò chơi ({new_count} game mới chưa có trong thư viện).")
        self._update_import_btn_text()

    def _select_all_new(self) -> None:
        self._table.blockSignals(True)
        for row, g in enumerate(self._discovered):
            item = self._table.item(row, 0)
            if item:
                item.setCheckState(Qt.Unchecked if g.already_exists else Qt.Checked)
        self._table.blockSignals(False)
        self._update_import_btn_text()

    def _deselect_all(self) -> None:
        self._table.blockSignals(True)
        for row in range(self._table.rowCount()):
            item = self._table.item(row, 0)
            if item:
                item.setCheckState(Qt.Unchecked)
        self._table.blockSignals(False)
        self._update_import_btn_text()

    def _update_import_btn_text(self) -> None:
        count = 0
        for row in range(self._table.rowCount()):
            item = self._table.item(row, 0)
            if item and item.checkState() == Qt.Checked:
                count += 1
        self._btn_import.setEnabled(count > 0)
        self._btn_import.setText(f"Nhập {count} game đã chọn" if count > 0 else "Nhập game đã chọn")

    def _import_selected(self) -> None:
        imported = 0
        for row, g in enumerate(self._discovered):
            item = self._table.item(row, 0)
            if not item or item.checkState() != Qt.Checked:
                continue
            dup = self.db.find_duplicate(
                platform=g.platform,
                external_id=g.external_id,
                executable_path=g.executable_path,
                install_dir=g.install_dir,
                launch_args=g.launch_args,
            )
            if dup:
                continue

            cover = ""
            hero = ""
            local_cov = g.cover_path
            local_hero = g.hero_path
            if (not local_cov or not Path(local_cov).is_file()) and g.install_dir:
                fc, fh = find_local_folder_art(g.install_dir)
                if fc and not local_cov:
                    local_cov = fc
                if fh and not local_hero:
                    local_hero = fh

            if local_cov and Path(local_cov).is_file():
                cover = cache_image_copy(local_cov, COVERS_DIR, (900, 1350), "cover") or ""
            if local_hero and Path(local_hero).is_file():
                hero = cache_image_copy(local_hero, HEROES_DIR, (1920, 700), "hero") or ""

            icon_out = ""
            if g.icon_path and Path(g.icon_path).is_file():
                if g.icon_path.lower().endswith(".exe"):
                    icon_out = extract_exe_icon(g.icon_path, ICONS_DIR) or ""
                else:
                    icon_out = g.icon_path
            elif g.launch_type == "exe" and g.executable_path and Path(g.executable_path).is_file():
                icon_out = extract_exe_icon(g.executable_path, ICONS_DIR) or ""

            game = Game(
                title=g.title,
                sort_title=g.title.lower(),
                platform=g.platform,
                external_id=g.external_id,
                launch_type=g.launch_type,
                executable_path=g.executable_path,
                launch_args=g.launch_args,
                working_dir=g.working_dir,
                install_dir=g.install_dir,
                cover_path=cover,
                hero_path=hero,
                icon_path=icon_out,
            )
            self.db.add_game(game)
            imported += 1

        self.imported_count = imported
        self.should_fetch_art = self._chk_auto_art.isChecked()
        self.accept()
