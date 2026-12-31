import os
import subprocess
from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...database import GameDatabase
from ...storage_manager import (
    clean_cache_targets,
    find_stale_games,
    get_disk_partitions_usage,
    scan_reclaimable_caches,
)
from ...utils import format_disk_size, format_relative_time, open_folder_in_explorer


class StorageView(QWidget):
    toast_requested = pyqtSignal(str, str)

    def __init__(self, db: GameDatabase, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self._cache_targets: list[dict] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)
        outer.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Quản lý Ổ cứng & Dọn cache an toàn")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #F8FAFC;")
        hdr.addWidget(title)
        hdr.addStretch()
        btn_scan = QPushButton("Quét lại dung lượng")
        btn_scan.setObjectName("AccentButton")
        btn_scan.setFixedHeight(34)
        btn_scan.setCursor(Qt.PointingHandCursor)
        btn_scan.clicked.connect(self.refresh)
        hdr.addWidget(btn_scan)
        outer.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self._lay = QVBoxLayout(body)
        self._lay.setContentsMargins(0, 0, 6, 0)
        self._lay.setSpacing(12)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self.refresh()

    def _clear(self) -> None:
        while self._lay.count():
            it = self._lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _card(self, title: str):
        card = QFrame()
        card.setObjectName("MonitorCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        t = QLabel(title)
        t.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.7px;")
        lay.addWidget(t)
        return card, lay

    def refresh(self) -> None:
        self._clear()

        # 1. Drives
        d_card, dl = self._card("DUNG LƯỢNG Ổ ĐĨA")
        for part in get_disk_partitions_usage():
            row = QHBoxLayout()
            lbl = QLabel(
                f"{part['mount']}   —   Trống {format_disk_size(part['free_bytes'])} / {format_disk_size(part['total_bytes'])} ({part['percent']}%)"
            )
            lbl.setStyleSheet("font-size: 12px; color: #E2E8F0; font-weight: 600;")
            row.addWidget(lbl)
            dl.addLayout(row)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(round(part["percent"])))
            bar.setTextVisible(False)
            bar.setFixedHeight(7)
            col = "#EF4444" if part["percent"] >= 88 else ("#F59E0B" if part["percent"] >= 72 else "#38BDF8")
            bar.setStyleSheet(
                f"QProgressBar {{ background-color: #0B0F17; border-radius: 3px; }}"
                f"QProgressBar::chunk {{ background-color: {col}; border-radius: 3px; }}"
            )
            dl.addWidget(bar)
        self._lay.addWidget(d_card)

        # 2. Safe Cache Cleaner
        c_card, cl = self._card("DỌN CACHE AN TOÀN (KHÔNG ĐỤNG SAVE GAME)")
        self._cache_targets = scan_reclaimable_caches(self.db)
        total_reclaim = sum(t["bytes"] for t in self._cache_targets)
        if not self._cache_targets:
            cl.addWidget(QLabel("Máy rất sạch! Không phát hiện cache tạm hoặc ảnh mồ côi."))
        else:
            for t in self._cache_targets:
                row = QLabel(f"• {t['label']}: {format_disk_size(t['bytes'])} ({t['count']} tệp)")
                row.setWordWrap(True)
                row.setStyleSheet("font-size: 12px; color: #CBD5E1;")
                cl.addWidget(row)
            btn_clean = QPushButton(f"Dọn sạch ({format_disk_size(total_reclaim)})")
            btn_clean.setObjectName("PlayButton")
            btn_clean.setFixedHeight(34)
            btn_clean.setCursor(Qt.PointingHandCursor)
            btn_clean.clicked.connect(self._on_clean)
            cl.addWidget(btn_clean, 0, Qt.AlignLeft)
        self._lay.addWidget(c_card)

        # 3. Games by Size + Stale Flag
        games = [g for g in self.db.list_games(include_hidden=False)]
        stale_ids = {g.id for g in find_stale_games(games, days=60)}
        games.sort(key=lambda g: (g.install_size_bytes or 0, g.total_playtime_seconds), reverse=True)
        g_card, gl = self._card("GAME TRONG THƯ VIỆN & DUNG LƯỢNG")
        for g in games[:20]:
            row = QHBoxLayout()
            sz = format_disk_size(g.install_size_bytes) or "Chưa đo"
            stale_txt = "  •  Bỏ quên > 60 ngày" if g.id in stale_ids else ""
            lbl = QLabel(f"{g.title}   ({sz} • {format_relative_time(g.last_played_at)}{stale_txt})")
            lbl.setWordWrap(True)
            lbl.setStyleSheet(
                f"font-size: 12px; color: {'#FCD34D' if g.id in stale_ids else '#E2E8F0'}; font-weight: 600;"
            )
            row.addWidget(lbl, 1)
            b_open = QPushButton("Mở thư mục")
            b_open.setFixedHeight(26)
            b_open.setStyleSheet("padding: 2px 8px; font-size: 11px;")
            b_open.setCursor(Qt.PointingHandCursor)
            b_open.clicked.connect(
                lambda checked=False, target=(g.install_dir or g.executable_path): open_folder_in_explorer(target)
            )
            row.addWidget(b_open)
            gl.addLayout(row)

        if os.name == "nt":
            btn_apps = QPushButton("Mở Cài đặt Gỡ ứng dụng Windows")
            btn_apps.setObjectName("SecondaryButton")
            btn_apps.setFixedHeight(30)
            btn_apps.setCursor(Qt.PointingHandCursor)
            btn_apps.clicked.connect(lambda: subprocess.Popen(["cmd", "/c", "start", "ms-settings:appsfeatures"], shell=False))
            gl.addWidget(btn_apps, 0, Qt.AlignLeft)
        self._lay.addWidget(g_card)
        self._lay.addStretch()

    def _on_clean(self) -> None:
        if not self._cache_targets:
            return
        ans = QMessageBox.question(
            self,
            "Dọn cache an toàn",
            "Xóa các tệp cache shader tạm và ảnh bìa mồ côi trong Nexus?\n(Không ảnh hưởng game hay file Save.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        deleted, freed = clean_cache_targets(self._cache_targets)
        self.toast_requested.emit(f"Đã dọn {deleted} tệp cache ({format_disk_size(freed)})!", "success")
        self.refresh()
