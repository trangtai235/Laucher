from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QWidget,
)

from ..theme import THEMES

SORT_OPTIONS = [
    ("recent", "Chơi gần đây"),
    ("title_asc", "Tên A → Z"),
    ("title_desc", "Tên Z → A"),
    ("playtime", "Chơi nhiều nhất"),
    ("rating", "Đánh giá cao"),
    ("added", "Mới thêm"),
]


def _make_swatch_icon(hex_color: str, hex_color2: str) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(hex_color))
    p.drawEllipse(1, 1, 12, 12)
    p.setBrush(QColor(hex_color2))
    p.drawChord(1, 1, 12, 12, 270 * 16, 180 * 16)
    p.end()
    return QIcon(pm)


class TopBar(QWidget):
    search_changed = pyqtSignal(str)
    sort_changed = pyqtSignal(str)
    theme_changed = pyqtSignal(str)
    random_clicked = pyqtSignal()
    scan_clicked = pyqtSignal()
    add_clicked = pyqtSignal()
    update_clicked = pyqtSignal()

    def __init__(self, sort_by: str = "recent", theme_name: str = "cyber_nebula", parent=None):
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setFixedHeight(62)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(8)

        # Search input
        self.search_input = QLineEdit()
        self.search_input.setObjectName("SearchInput")
        self.search_input.setPlaceholderText("Tìm nhanh tên game, thể loại... (Ctrl+K)")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumWidth(160)
        self.search_input.textChanged.connect(self.search_changed.emit)
        layout.addWidget(self.search_input, 1)

        # Theme picker with color swatches
        self.theme_combo = QComboBox()
        self.theme_combo.setToolTip("Đổi tông màu giao diện tức thì")
        self.theme_combo.setMinimumWidth(168)
        for tkey, tinfo in THEMES.items():
            short = tinfo["label"].split(" (")[0]
            self.theme_combo.addItem(_make_swatch_icon(tinfo["accent"], tinfo["accent2"]), short, tkey)
        tidx = self.theme_combo.findData(theme_name)
        if tidx >= 0:
            self.theme_combo.setCurrentIndex(tidx)
        self.theme_combo.currentIndexChanged.connect(
            lambda: self.theme_changed.emit(str(self.theme_combo.currentData()))
        )
        layout.addWidget(self.theme_combo)

        # Sort combobox
        self.sort_combo = QComboBox()
        self.sort_combo.setMinimumWidth(126)
        for key, label in SORT_OPTIONS:
            self.sort_combo.addItem(label, key)
        idx = self.sort_combo.findData(sort_by)
        if idx >= 0:
            self.sort_combo.setCurrentIndex(idx)
        self.sort_combo.currentIndexChanged.connect(
            lambda: self.sort_changed.emit(str(self.sort_combo.currentData()))
        )
        layout.addWidget(self.sort_combo)

        # Action buttons
        btn_random = QPushButton("Ngẫu nhiên")
        btn_random.setObjectName("SecondaryButton")
        btn_random.setToolTip("Chọn ngẫu nhiên 1 game để chơi hôm nay (Ctrl+R)")
        btn_random.setCursor(Qt.PointingHandCursor)
        btn_random.clicked.connect(self.random_clicked.emit)
        layout.addWidget(btn_random)

        btn_scan = QPushButton("Quét game")
        btn_scan.setObjectName("SecondaryButton")
        btn_scan.setToolTip("Tự động tìm game đã cài trên laptop (F5)")
        btn_scan.setCursor(Qt.PointingHandCursor)
        btn_scan.clicked.connect(self.scan_clicked.emit)
        layout.addWidget(btn_scan)

        # Hidden-by-default update pill (shown when a newer GitHub Release is detected)
        self._btn_update = QPushButton("Có bản mới")
        self._btn_update.setObjectName("PlayButton")
        self._btn_update.setStyleSheet("padding: 6px 12px; font-size: 12px; font-weight: 700; border-radius: 9px;")
        self._btn_update.setCursor(Qt.PointingHandCursor)
        self._btn_update.clicked.connect(self.update_clicked.emit)
        self._btn_update.hide()
        layout.addWidget(self._btn_update)

        btn_add = QPushButton("+ Thêm game")
        btn_add.setObjectName("AccentButton")
        btn_add.setToolTip("Thêm game thủ công (Ctrl+N)")
        btn_add.setCursor(Qt.PointingHandCursor)
        btn_add.clicked.connect(self.add_clicked.emit)
        layout.addWidget(btn_add)

    def focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def set_theme_ui(self, theme_name: str) -> None:
        idx = self.theme_combo.findData(theme_name)
        if idx >= 0 and idx != self.theme_combo.currentIndex():
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(idx)
            self.theme_combo.blockSignals(False)

    def show_update_available(self, version: str) -> None:
        self._btn_update.setText(f"Cập nhật v{version}")
        self._btn_update.setToolTip(f"Phiên bản mới v{version} đã sẵn sàng trên GitHub Releases")
        self._btn_update.show()

    def hide_update_available(self) -> None:
        self._btn_update.hide()
