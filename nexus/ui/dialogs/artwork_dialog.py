from io import BytesIO
from typing import Optional

import requests
from PIL import Image
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...artwork_fetcher import download_artwork, normalize_artwork_query, search_game_artwork
from ...config import COVERS_DIR, HEROES_DIR


class _SearchWorker(QThread):
    results_ready = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, query: str):
        super().__init__()
        self.query = query

    def run(self):
        try:
            items = search_game_artwork(self.query)
            self.results_ready.emit(items)
        except Exception as exc:
            self.failed.emit(str(exc))


class _ThumbLoader(QThread):
    loaded = pyqtSignal(int, bytes)

    def __init__(self, items: list[dict]):
        super().__init__()
        self.items = items

    def run(self):
        for idx, item in enumerate(self.items):
            if self.isInterruptionRequested():
                return
            url = item.get("tiny_image") or ""
            if not url:
                continue
            try:
                r = requests.get(url, timeout=6, headers={"User-Agent": "NexusGameLauncher/2.0"})
                if r.status_code == 200 and len(r.content) > 200:
                    self.loaded.emit(idx, r.content)
            except Exception:
                continue


class _DownloadWorker(QThread):
    finished_download = pyqtSignal(str, str)  # cover_path, hero_path

    def __init__(self, item: dict):
        super().__init__()
        self.item = item

    def run(self):
        appid = self.item.get("appid", "art")
        cover = download_artwork(
            self.item.get("cover_urls", []),
            COVERS_DIR,
            prefix=f"steam_{appid}_cover",
            max_size=(900, 1350),
        )
        hero = download_artwork(
            self.item.get("hero_urls", []),
            HEROES_DIR,
            prefix=f"steam_{appid}_hero",
            max_size=(1920, 700),
        )
        self.finished_download.emit(cover or "", hero or "")


class ArtworkDialog(QDialog):
    def __init__(self, initial_query: str = "", parent=None, has_exe_icon: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Tìm ảnh bìa online")
        self.resize(760, 560)
        self.selected_cover: str = ""
        self.selected_hero: str = ""
        self.use_exe_icon: bool = False
        self._items: list[dict] = []
        self._thumb_labels: list[QLabel] = []
        self._search_worker: Optional[_SearchWorker] = None
        self._thumb_worker: Optional[_ThumbLoader] = None
        self._dl_worker: Optional[_DownloadWorker] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        hdr = QLabel("Tìm kiếm ảnh bìa & ảnh nền (Steam + Wikipedia + App Store)")
        hdr.setStyleSheet("font-size: 15px; font-weight: 700; color: #F1F5F9;")
        layout.addWidget(hdr)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self._query_edit = QLineEdit(normalize_artwork_query(initial_query) if initial_query else "")
        self._query_edit.setPlaceholderText("Nhập tên game (hỗ trợ cả tiếng Việt như 'Liên Minh', 'Đấu Trường')...")
        self._query_edit.returnPressed.connect(self._do_search)
        self._btn_search = QPushButton("Tìm ảnh")
        self._btn_search.setObjectName("AccentButton")
        self._btn_search.setCursor(Qt.PointingHandCursor)
        self._btn_search.clicked.connect(self._do_search)
        search_row.addWidget(self._query_edit, 1)
        search_row.addWidget(self._btn_search)
        layout.addLayout(search_row)

        self._status_lbl = QLabel("Nhập tên game và bấm Tìm ảnh (yêu cầu kết nối Internet).")
        self._status_lbl.setStyleSheet("font-size: 12px; color: #94A3B8;")
        layout.addWidget(self._status_lbl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setSpacing(12)
        self._grid.setContentsMargins(4, 4, 4, 4)
        scroll.setWidget(self._grid_host)
        layout.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        if has_exe_icon:
            btn_reset_icon = QPushButton("Dùng lại icon .exe gốc")
            btn_reset_icon.setObjectName("SecondaryButton")
            btn_reset_icon.setCursor(Qt.PointingHandCursor)
            btn_reset_icon.setToolTip("Xóa ảnh bìa tải nhầm và dùng lại icon gốc trích xuất từ file .exe")
            btn_reset_icon.clicked.connect(self._choose_exe_icon)
            btn_row.addWidget(btn_reset_icon)
        btn_row.addStretch()
        btn_cancel = QPushButton("Đóng")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)
        layout.addLayout(btn_row)

        if initial_query.strip():
            self._do_search()

    def _clear_grid(self) -> None:
        self._thumb_labels.clear()
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _do_search(self) -> None:
        query = self._query_edit.text().strip()
        if not query:
            return
        if self._thumb_worker and self._thumb_worker.isRunning():
            self._thumb_worker.requestInterruption()
            self._thumb_worker.wait(500)
        self._clear_grid()
        self._btn_search.setEnabled(False)
        self._status_lbl.setText(f"Đang tìm '{query}'...")
        self._search_worker = _SearchWorker(query)
        self._search_worker.results_ready.connect(self._on_results)
        self._search_worker.failed.connect(self._on_error)
        self._search_worker.start()

    def _on_error(self, msg: str) -> None:
        self._btn_search.setEnabled(True)
        self._status_lbl.setText(f"Không thể kết nối: {msg}")

    def _on_results(self, items: list[dict]) -> None:
        self._btn_search.setEnabled(True)
        self._items = items
        if not items:
            self._status_lbl.setText("Không tìm thấy kết quả phù hợp. Thử rút gọn tên game.")
            return
        self._status_lbl.setText(f"Tìm thấy {len(items)} kết quả. Bấm 'Dùng ảnh này' để tải về máy.")

        cols = 3
        for idx, item in enumerate(items):
            card = QWidget()
            card.setStyleSheet(
                "background-color: #141C2B; border: 1px solid #25324B; border-radius: 10px;"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 10, 10, 10)
            cl.setSpacing(6)

            thumb = QLabel("Đang tải...")
            thumb.setAlignment(Qt.AlignCenter)
            thumb.setFixedHeight(90)
            thumb.setStyleSheet("color: #64748B; font-size: 11px; border: none; background-color: #0B0F17; border-radius: 6px;")
            self._thumb_labels.append(thumb)
            cl.addWidget(thumb)

            src_tag = item.get("source", "Steam")
            src_color = {"Steam": "#38BDF8", "Wikipedia": "#A78BFA", "App Store": "#34D399"}.get(src_tag, "#94A3B8")
            name_lbl = QLabel(f"{item.get('name', '')}")
            name_lbl.setWordWrap(True)
            name_lbl.setFixedHeight(32)
            name_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #F1F5F9; border: none;")
            cl.addWidget(name_lbl)

            src_lbl = QLabel(f"Nguồn: {src_tag}")
            src_lbl.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {src_color}; border: none;")
            cl.addWidget(src_lbl)

            use_btn = QPushButton("Dùng ảnh này")
            use_btn.setObjectName("PlayButton")
            use_btn.setStyleSheet("padding: 5px 10px; font-size: 12px; font-weight: 700; border: none;")
            use_btn.setCursor(Qt.PointingHandCursor)
            use_btn.clicked.connect(lambda checked=False, i=idx: self._pick_item(i))
            cl.addWidget(use_btn)

            self._grid.addWidget(card, idx // cols, idx % cols)

        self._thumb_worker = _ThumbLoader(items)
        self._thumb_worker.loaded.connect(self._on_thumb_loaded)
        self._thumb_worker.start()

    def _on_thumb_loaded(self, idx: int, data: bytes) -> None:
        if 0 <= idx < len(self._thumb_labels):
            pm = QPixmap()
            ok = pm.loadFromData(data)
            if not ok or pm.isNull():
                try:
                    with Image.open(BytesIO(data)) as im:
                        rgba = im.convert("RGBA")
                        raw = rgba.tobytes("raw", "RGBA")
                        qimg = QImage(raw, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888).copy()
                        pm = QPixmap.fromImage(qimg)
                except Exception:
                    return
            if not pm.isNull():
                lbl = self._thumb_labels[idx]
                lbl.setPixmap(pm.scaled(lbl.width(), lbl.height(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _pick_item(self, idx: int) -> None:
        if not (0 <= idx < len(self._items)):
            return
        self._status_lbl.setText("Đang tải ảnh bìa & ảnh nền chất lượng cao...")
        self._btn_search.setEnabled(False)
        self._dl_worker = _DownloadWorker(self._items[idx])
        self._dl_worker.finished_download.connect(self._on_downloaded)
        self._dl_worker.start()

    def _choose_exe_icon(self) -> None:
        self.use_exe_icon = True
        self.accept()

    def _on_downloaded(self, cover: str, hero: str) -> None:
        self._btn_search.setEnabled(True)
        if not cover and not hero:
            self._status_lbl.setText("Tải ảnh thất bại. Vui lòng thử kết quả khác.")
            return
        self.selected_cover = cover
        self.selected_hero = hero
        self.accept()
