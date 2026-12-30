from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from ..theme import CUSTOM_THEME_KEY, get_all_themes

SORT_OPTIONS = [
    ("recent", "Chơi gần đây"),
    ("title_asc", "Tên A → Z"),
    ("title_desc", "Tên Z → A"),
    ("playtime", "Chơi nhiều nhất"),
    ("rating", "Đánh giá cao"),
    ("size_desc", "Dung lượng lớn nhất"),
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
    customize_theme_requested = pyqtSignal()
    random_clicked = pyqtSignal()
    scan_clicked = pyqtSignal()
    add_clicked = pyqtSignal()
    update_clicked = pyqtSignal()
    sidebar_toggle_clicked = pyqtSignal()

    def __init__(self, sort_by: str = "recent", theme_name: str = "cyber_nebula", parent=None):
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setFixedHeight(56)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 9, 10, 9)
        layout.setSpacing(4)

        btn_sb = QPushButton("☰")
        btn_sb.setObjectName("GhostButton")
        btn_sb.setFixedSize(30, 34)
        btn_sb.setStyleSheet("font-size: 15px; font-weight: 700; padding: 0px;")
        btn_sb.setToolTip("Thu gọn / Mở rộng thanh bên (Ctrl+B)")
        btn_sb.setCursor(Qt.PointingHandCursor)
        btn_sb.clicked.connect(self.sidebar_toggle_clicked.emit)
        layout.addWidget(btn_sb)

        # Search input
        self.search_input = QLineEdit()
        self.search_input.setObjectName("SearchInput")
        self.search_input.setPlaceholderText("Tìm... (Ctrl+K)")
        self.search_input.setToolTip("Tìm nhanh theo tên game, thẻ thể loại, nền tảng hoặc tên thư mục (Ctrl+K)")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumWidth(90)
        self.search_input.setFixedHeight(34)
        self.search_input.textChanged.connect(self.search_changed.emit)
        layout.addWidget(self.search_input, 2)

        compact_combo_css = (
            "QComboBox { padding: 4px 16px 4px 6px; font-size: 11px; min-height: 24px; }"
            "QComboBox::drop-down { width: 16px; border: none; }"
        )

        # Theme picker with color swatches + custom theme studio option
        self._last_theme_name = theme_name
        self.theme_combo = QComboBox()
        self.theme_combo.setToolTip("Đổi tông màu giao diện tức thì hoặc tự tùy chỉnh màu riêng")
        self.theme_combo.setMinimumWidth(106)
        self.theme_combo.setMaximumWidth(118)
        self.theme_combo.setFixedHeight(34)
        self.theme_combo.setStyleSheet(compact_combo_css)
        for tkey, tinfo in get_all_themes().items():
            short = tinfo["label"].split(" (")[0]
            self.theme_combo.addItem(_make_swatch_icon(tinfo["accent"], tinfo["accent2"]), short, tkey)
        self.theme_combo.addItem("Tùy chỉnh màu...", "__customize__")
        tidx = self.theme_combo.findData(theme_name)
        if tidx >= 0:
            self.theme_combo.setCurrentIndex(tidx)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        layout.addWidget(self.theme_combo)

        # Sort combobox
        self.sort_combo = QComboBox()
        self.sort_combo.setMinimumWidth(102)
        self.sort_combo.setMaximumWidth(114)
        self.sort_combo.setFixedHeight(34)
        self.sort_combo.setStyleSheet(compact_combo_css)
        for key, label in SORT_OPTIONS:
            self.sort_combo.addItem(label, key)
        idx = self.sort_combo.findData(sort_by)
        if idx >= 0:
            self.sort_combo.setCurrentIndex(idx)
        self.sort_combo.currentIndexChanged.connect(
            lambda: self.sort_changed.emit(str(self.sort_combo.currentData()))
        )
        layout.addWidget(self.sort_combo)

        btn_compact_css = "padding: 4px 7px; font-size: 11px;"
        btn_bold_css = "padding: 4px 8px; font-size: 11px; font-weight: 700; border-radius: 9px;"

        # Action buttons
        btn_random = QPushButton("Ngẫu nhiên")
        btn_random.setObjectName("SecondaryButton")
        btn_random.setFixedHeight(34)
        btn_random.setStyleSheet(btn_compact_css)
        btn_random.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_random.setToolTip("Chọn ngẫu nhiên 1 game để chơi hôm nay (Ctrl+R)")
        btn_random.setCursor(Qt.PointingHandCursor)
        btn_random.clicked.connect(self.random_clicked.emit)
        layout.addWidget(btn_random)

        btn_scan = QPushButton("Quét game")
        btn_scan.setObjectName("SecondaryButton")
        btn_scan.setFixedHeight(34)
        btn_scan.setStyleSheet(btn_compact_css)
        btn_scan.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_scan.setToolTip("Tự động tìm game đã cài trên laptop (F5)")
        btn_scan.setCursor(Qt.PointingHandCursor)
        btn_scan.clicked.connect(self.scan_clicked.emit)
        layout.addWidget(btn_scan)

        # Hidden-by-default update pill (shown when a newer GitHub Release or commit is detected)
        self._btn_update = QPushButton("Có bản mới")
        self._btn_update.setObjectName("PlayButton")
        self._btn_update.setFixedHeight(34)
        self._btn_update.setStyleSheet(btn_bold_css)
        self._btn_update.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_update.setCursor(Qt.PointingHandCursor)
        self._btn_update.clicked.connect(self.update_clicked.emit)
        self._btn_update.hide()
        layout.addWidget(self._btn_update)

        btn_add = QPushButton("+ Thêm game")
        btn_add.setObjectName("AccentButton")
        btn_add.setFixedHeight(34)
        btn_add.setStyleSheet(btn_bold_css)
        btn_add.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_add.setToolTip("Thêm game thủ công (Ctrl+N)")
        btn_add.setCursor(Qt.PointingHandCursor)
        btn_add.clicked.connect(self.add_clicked.emit)
        layout.addWidget(btn_add)

    def focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _on_theme_combo_changed(self) -> None:
        val = str(self.theme_combo.currentData() or "")
        if val == "__customize__":
            self.set_theme_ui(self._last_theme_name)
            self.customize_theme_requested.emit()
            return
        self._last_theme_name = val
        self.theme_changed.emit(val)

    def refresh_custom_swatch(self) -> None:
        idx = self.theme_combo.findData(CUSTOM_THEME_KEY)
        if idx >= 0:
            custom_info = get_all_themes()[CUSTOM_THEME_KEY]
            self.theme_combo.setItemIcon(idx, _make_swatch_icon(custom_info["accent"], custom_info["accent2"]))

    def set_theme_ui(self, theme_name: str) -> None:
        self._last_theme_name = theme_name
        idx = self.theme_combo.findData(theme_name)
        if idx >= 0 and idx != self.theme_combo.currentIndex():
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(idx)
            self.theme_combo.blockSignals(False)

    def show_update_available(self, label: str, tooltip: str = "") -> None:
        raw = (label or "").strip()
        if raw.startswith("+"):
            self._btn_update.setText(f"Cập nhật ({raw})")
            default_tip = f"Có bản cập nhật mới ({raw}) trên GitHub"
        else:
            clean = raw.lstrip("vV")
            self._btn_update.setText(f"Cập nhật v{clean}")
            default_tip = f"Phiên bản mới v{clean} đã sẵn sàng trên GitHub Releases"
        self._btn_update.setToolTip(tooltip or default_tip)
        self._btn_update.show()

    def hide_update_available(self) -> None:
        self._btn_update.hide()
