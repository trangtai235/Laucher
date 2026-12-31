from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...config import SCREENSHOTS_DIR
from ...database import GameDatabase
from ...pixmap_cache import get_pixmap_cache
from ...utils import open_folder_in_explorer
from ..flow_layout import FlowLayout

_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


class _PhotoViewerDialog(QDialog):
    deleted = pyqtSignal(str)

    def __init__(self, img_path: Path, parent=None):
        super().__init__(parent)
        self._path = img_path
        self.setWindowTitle(img_path.name)
        self.resize(960, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignCenter)
        pm = QPixmap(str(img_path))
        if not pm.isNull():
            lbl.setPixmap(pm.scaled(920, 520, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(lbl, 1)
        row = QHBoxLayout()
        b_copy = QPushButton("Sao chép ảnh")
        b_copy.setObjectName("AccentButton")
        b_copy.clicked.connect(lambda: QApplication.clipboard().setPixmap(QPixmap(str(img_path))))
        b_dir = QPushButton("Mở thư mục")
        b_dir.clicked.connect(lambda: open_folder_in_explorer(str(img_path)))
        b_del = QPushButton("Xóa ảnh")
        b_del.setObjectName("DangerButton")
        b_del.clicked.connect(self._on_delete)
        row.addWidget(b_copy)
        row.addWidget(b_dir)
        row.addStretch()
        row.addWidget(b_del)
        lay.addLayout(row)

    def _on_delete(self) -> None:
        if QMessageBox.question(self, "Xóa ảnh", f"Xóa ảnh '{self._path.name}'?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            try:
                self._path.unlink()
                self.deleted.emit(str(self._path))
                self.accept()
            except OSError:
                pass


class MediaView(QWidget):
    capture_requested = pyqtSignal()

    def __init__(self, db: GameDatabase, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self._items: list[tuple[str, Path]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)
        outer.setSpacing(10)

        hdr = QHBoxLayout()
        title = QLabel("Thư viện Khoảnh khắc")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #F8FAFC;")
        hdr.addWidget(title)
        hdr.addStretch()

        self._game_combo = QComboBox()
        self._game_combo.setMinimumWidth(160)
        self._game_combo.currentIndexChanged.connect(self._render_grid)
        hdr.addWidget(self._game_combo)

        btn_cap = QPushButton("Chụp màn hình ngay")
        btn_cap.setObjectName("AccentButton")
        btn_cap.setFixedHeight(34)
        btn_cap.setCursor(Qt.PointingHandCursor)
        btn_cap.clicked.connect(self.capture_requested.emit)
        hdr.addWidget(btn_cap)

        btn_dir = QPushButton("Mở thư mục")
        btn_dir.setObjectName("SecondaryButton")
        btn_dir.setFixedHeight(34)
        btn_dir.clicked.connect(lambda: (SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True), open_folder_in_explorer(str(SCREENSHOTS_DIR))))
        hdr.addWidget(btn_dir)
        outer.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._host = QWidget()
        self._flow = FlowLayout(self._host, margin=4, h_spacing=12, v_spacing=12)
        scroll.setWidget(self._host)
        outer.addWidget(scroll, 1)
        self.refresh()

    def refresh(self) -> None:
        self._items = []
        game_names: set[str] = set()
        if SCREENSHOTS_DIR.is_dir():
            for p in SCREENSHOTS_DIR.rglob("*"):
                if p.is_file() and p.suffix.lower() in _IMG_EXTS:
                    label = p.parent.name if p.parent != SCREENSHOTS_DIR else "Chung"
                    self._items.append((label, p))
                    game_names.add(label)
        for g in self.db.list_games(include_hidden=True):
            if g.screenshots_dir and Path(g.screenshots_dir).is_dir():
                for p in Path(g.screenshots_dir).iterdir():
                    if p.is_file() and p.suffix.lower() in _IMG_EXTS:
                        self._items.append((g.title, p))
                        game_names.add(g.title)
        self._items.sort(key=lambda x: x[1].stat().st_mtime if x[1].exists() else 0, reverse=True)

        self._game_combo.blockSignals(True)
        cur = self._game_combo.currentData()
        self._game_combo.clear()
        self._game_combo.addItem(f"Tất cả ({len(self._items)})", "")
        for gn in sorted(game_names, key=str.lower):
            self._game_combo.addItem(gn, gn)
        idx = self._game_combo.findData(cur)
        if idx >= 0:
            self._game_combo.setCurrentIndex(idx)
        self._game_combo.blockSignals(False)
        self._render_grid()

    def _render_grid(self) -> None:
        self._flow.clear_widgets()
        filt = str(self._game_combo.currentData() or "")
        shown = [(lbl, p) for lbl, p in self._items if not filt or lbl == filt]
        if not shown:
            empty = QLabel("Chưa có ảnh chụp màn hình nào.\nNhấn phím chụp nhanh (Alt+Shift+S) khi chơi game hoặc bấm 'Chụp màn hình ngay'!")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet("color: #64748B; font-size: 13px; padding: 48px;")
            self._flow.addWidget(empty)
            return

        cache = get_pixmap_cache()
        for lbl, p in shown[:60]:
            card = QFrame()
            card.setObjectName("MonitorCard")
            card.setFixedSize(216, 158)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(6, 6, 6, 6)
            cl.setSpacing(4)
            pic = QLabel()
            pic.setFixedSize(204, 118)
            pic.setAlignment(Qt.AlignCenter)
            pic.setCursor(Qt.PointingHandCursor)
            pm = cache.get_sync(str(p), 204, 118)
            if pm is not None:
                pic.setPixmap(pm.scaled(204, 118, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
            pic.mousePressEvent = lambda ev, fp=p: self._open_photo(fp)
            cl.addWidget(pic)
            cap = QLabel(f"{lbl}  •  {p.name[:16]}")
            cap.setStyleSheet("font-size: 10px; color: #94A3B8;")
            cl.addWidget(cap)
            self._flow.addWidget(card)

    def _open_photo(self, path: Path) -> None:
        dlg = _PhotoViewerDialog(path, self)
        dlg.deleted.connect(lambda *_: self.refresh())
        dlg.exec_()
