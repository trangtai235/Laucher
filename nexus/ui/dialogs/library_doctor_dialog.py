from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ...database import GameDatabase
from ...library_doctor import clean_orphan_cache_files, scan_library_health
from ..theme import get_current_theme


def _fmt_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


class LibraryDoctorDialog(QDialog):
    library_changed = pyqtSignal()

    def __init__(self, db: GameDatabase, parent=None):
        super().__init__(parent)
        self.db = db
        self._report: dict = {}

        self.setWindowTitle("Kiểm tra & Dọn rác thư viện (Library Doctor)")
        self.resize(650, 520)
        self.setMinimumSize(540, 440)
        theme = get_current_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        hdr = QLabel("Library Doctor — Kiểm tra & Dọn rác")
        hdr.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {theme['text_primary']};")
        root.addWidget(hdr)

        sub = QLabel(
            "Tìm game đã bị gỡ khỏi ổ cứng (mất tệp .exe) và dọn ảnh bìa / icon rác không còn dùng để app luôn siêu nhẹ."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet(f"font-size: 12px; color: {theme['text_secondary']};")
        root.addWidget(sub)

        # Card 1: Missing executables
        miss_card = QFrame()
        miss_card.setObjectName("MonitorCard")
        ml = QVBoxLayout(miss_card)
        ml.setContentsMargins(16, 14, 16, 14)
        ml.setSpacing(8)
        self._miss_hdr = QLabel("GAME MẤT TỆP KHỞI CHẠY (.EXE / .LNK)")
        self._miss_hdr.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        ml.addWidget(self._miss_hdr)

        self._miss_list = QListWidget()
        self._miss_list.setStyleSheet(
            f"QListWidget {{ background-color: {theme['bg']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 4px; }}"
            f"QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}"
            f"QListWidget::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1.5px solid {theme['border_strong']}; background-color: {theme['surface']}; }}"
            f"QListWidget::indicator:checked {{ background-color: {theme['danger']}; border-color: {theme['danger']}; }}"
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
        root.addWidget(miss_card, 1)

        # Card 2: Orphan cache images
        cache_card = QFrame()
        cache_card.setObjectName("MonitorCard")
        cl = QVBoxLayout(cache_card)
        cl.setContentsMargins(16, 14, 16, 14)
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
        root.addWidget(cache_card)

        # Footer
        footer = QHBoxLayout()
        btn_rescan = QPushButton("Quét lại")
        btn_rescan.setObjectName("SecondaryButton")
        btn_rescan.setCursor(Qt.PointingHandCursor)
        btn_rescan.clicked.connect(self.rescan)
        footer.addWidget(btn_rescan)
        footer.addStretch()
        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        root.addLayout(footer)

        self.rescan()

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
