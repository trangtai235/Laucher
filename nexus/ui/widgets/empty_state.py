from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ...config import ASSETS_DIR


class EmptyStateWidget(QWidget):
    scan_clicked = pyqtSignal()
    add_clicked = pyqtSignal()
    folder_clicked = pyqtSignal()
    reset_filter_clicked = pyqtSignal()
    add_to_folder_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_filter_empty = False

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)
        outer.setSpacing(14)
        outer.setContentsMargins(40, 40, 40, 40)

        self._icon_lbl = QLabel()
        self._icon_lbl.setAlignment(Qt.AlignCenter)
        self._icon_lbl.setFixedSize(82, 82)
        self._icon_lbl.setStyleSheet(
            "background-color: #141C2B; border: 1px solid #25324B; border-radius: 24px;"
        )
        self._set_brand_icon()
        icon_row = QHBoxLayout()
        icon_row.addStretch()
        icon_row.addWidget(self._icon_lbl)
        icon_row.addStretch()
        outer.addLayout(icon_row)

        self._title = QLabel("Thư viện game của bạn đang trống")
        self._title.setAlignment(Qt.AlignCenter)
        self._title.setStyleSheet("font-size: 21px; font-weight: 800; color: #F1F5F9;")
        outer.addWidget(self._title)

        self._desc = QLabel(
            "Hãy để Nexus tự động tìm toàn bộ game đã cài trên laptop\n"
            "(Steam, Epic, Riot, HoYoPlay, Xbox, GOG, Ubisoft, EA, Battle.net)\n"
            "hoặc kéo thả file .exe / lối tắt (.lnk) trực tiếp vào đây."
        )
        self._desc.setAlignment(Qt.AlignCenter)
        self._desc.setStyleSheet("font-size: 13px; color: #94A3B8; line-height: 1.5;")
        outer.addWidget(self._desc)

        self._btn_row = QWidget()
        br = QHBoxLayout(self._btn_row)
        br.setSpacing(12)
        br.setContentsMargins(0, 8, 0, 0)

        btn_scan = QPushButton("Quét game tự động trên laptop")
        btn_scan.setObjectName("PlayButton")
        btn_scan.setFixedHeight(42)
        btn_scan.setCursor(Qt.PointingHandCursor)
        btn_scan.clicked.connect(self.scan_clicked.emit)

        btn_add = QPushButton("+ Thêm thủ công (.exe)")
        btn_add.setObjectName("SecondaryButton")
        btn_add.setFixedHeight(42)
        btn_add.setCursor(Qt.PointingHandCursor)
        btn_add.clicked.connect(self.add_clicked.emit)

        btn_folder = QPushButton("Chọn thư mục game")
        btn_folder.setObjectName("SecondaryButton")
        btn_folder.setFixedHeight(42)
        btn_folder.setCursor(Qt.PointingHandCursor)
        btn_folder.clicked.connect(self.folder_clicked.emit)

        br.addStretch()
        br.addWidget(btn_scan)
        br.addWidget(btn_add)
        br.addWidget(btn_folder)
        br.addStretch()
        outer.addWidget(self._btn_row)

        self._add_to_folder_btn = QPushButton("+ Thêm trò chơi vào thư mục")
        self._add_to_folder_btn.setObjectName("PlayButton")
        self._add_to_folder_btn.setFixedHeight(38)
        self._add_to_folder_btn.setCursor(Qt.PointingHandCursor)
        self._add_to_folder_btn.clicked.connect(self.add_to_folder_clicked.emit)
        self._add_to_folder_btn.hide()

        self._reset_btn = QPushButton("Xóa bộ lọc tìm kiếm")
        self._reset_btn.setObjectName("AccentButton")
        self._reset_btn.setFixedHeight(38)
        self._reset_btn.setCursor(Qt.PointingHandCursor)
        self._reset_btn.clicked.connect(self.reset_filter_clicked.emit)
        reset_row = QHBoxLayout()
        reset_row.setSpacing(10)
        reset_row.addStretch()
        reset_row.addWidget(self._add_to_folder_btn)
        reset_row.addWidget(self._reset_btn)
        reset_row.addStretch()
        outer.addLayout(reset_row)
        self._reset_btn.hide()

        self._hint = QLabel("Mẹo: Kéo thả file .exe, .lnk, .url hoặc cả thư mục game vào cửa sổ để thêm ngay!")
        self._hint.setAlignment(Qt.AlignCenter)
        self._hint.setStyleSheet("font-size: 12px; color: #64748B; padding-top: 8px;")
        outer.addWidget(self._hint)

    def _set_brand_icon(self) -> None:
        png = ASSETS_DIR / "app_icon.png"
        if png.is_file():
            pm = QPixmap(str(png)).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self._icon_lbl.setPixmap(pm)
        else:
            self._icon_lbl.setText("N")
            self._icon_lbl.setStyleSheet(
                "font-size: 32px; font-weight: 800; color: #38BDF8; background-color: #141C2B; "
                "border: 1px solid #25324B; border-radius: 24px;"
            )

    def set_mode(self, filter_empty: bool, folder_name: str = "") -> None:
        self._is_filter_empty = filter_empty
        if folder_name:
            self._icon_lbl.clear()
            self._icon_lbl.setText("+")
            self._icon_lbl.setStyleSheet(
                "font-size: 36px; font-weight: 800; color: #10B981; background-color: #141C2B; "
                "border: 1px solid #25324B; border-radius: 24px;"
            )
            self._title.setText(f"Thư mục '{folder_name}' chưa có trò chơi nào")
            self._desc.setText(
                "Bấm nút bên dưới để chọn các trò chơi đưa vào thư mục này\n"
                "(hoặc kéo thả file game trực tiếp vào cửa sổ)."
            )
            self._btn_row.hide()
            self._hint.hide()
            self._add_to_folder_btn.show()
            self._reset_btn.setText("Quay về Tất cả game")
            self._reset_btn.setObjectName("SecondaryButton")
            self._reset_btn.style().unpolish(self._reset_btn)
            self._reset_btn.style().polish(self._reset_btn)
            self._reset_btn.show()
        elif filter_empty:
            self._icon_lbl.clear()
            self._icon_lbl.setText("?")
            self._icon_lbl.setStyleSheet(
                "font-size: 36px; font-weight: 800; color: #38BDF8; background-color: #141C2B; "
                "border: 1px solid #25324B; border-radius: 24px;"
            )
            self._title.setText("Không tìm thấy trò chơi phù hợp")
            self._desc.setText("Thử đổi từ khóa tìm kiếm hoặc chuyển sang bộ sưu tập 'Tất cả game'.")
            self._btn_row.hide()
            self._hint.hide()
            self._add_to_folder_btn.hide()
            self._reset_btn.setText("Xóa bộ lọc tìm kiếm")
            self._reset_btn.setObjectName("AccentButton")
            self._reset_btn.style().unpolish(self._reset_btn)
            self._reset_btn.style().polish(self._reset_btn)
            self._reset_btn.show()
        else:
            self._icon_lbl.setStyleSheet(
                "background-color: #141C2B; border: 1px solid #25324B; border-radius: 24px;"
            )
            self._set_brand_icon()
            self._title.setText("Thư viện game của bạn đang trống")
            self._desc.setText(
                "Hãy để Nexus tự động tìm toàn bộ game đã cài trên laptop\n"
                "(Steam, Epic, Riot, HoYoPlay, Xbox, GOG, Ubisoft, EA, Battle.net)\n"
                "hoặc kéo thả file .exe / lối tắt (.lnk) trực tiếp vào đây."
            )
            self._btn_row.show()
            self._hint.show()
            self._add_to_folder_btn.hide()
            self._reset_btn.hide()
