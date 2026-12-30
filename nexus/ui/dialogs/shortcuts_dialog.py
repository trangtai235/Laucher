from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..theme import get_current_theme

_SECTIONS = [
    (
        "ĐIỀU HƯỚNG & TÌM KIẾM",
        [
            ("Alt + Space", "Mở thanh tìm nhanh toàn cục (Quick Launch Palette) ở mọi nơi"),
            ("Ctrl + K / Ctrl + F", "Focus nhanh vào ô tìm kiếm trong thư viện"),
            ("Ctrl + B", "Thu gọn / mở rộng thanh bên (Sidebar) để lưới game rộng tối đa"),
            ("F11", "Bật / tắt chế độ Toàn màn hình kiểu Console"),
            ("F1", "Mở bảng phím tắt & mẹo sử dụng nhanh này"),
            ("Esc", "Xóa ô tìm kiếm / đóng bảng chi tiết / thoát toàn màn hình"),
        ],
    ),
    (
        "QUẢN LÝ THƯ VIỆN & THƯ MỤC",
        [
            ("Ctrl + N", "Thêm trò chơi mới thủ công"),
            ("F5", "Mở trình quét tự động game trên laptop"),
            ("Ctrl + R", "Quay chọn ngẫu nhiên 1 game để chơi hôm nay"),
            ("Ctrl / Shift + Click", "Chọn nhiều game cùng lúc để thêm thư mục / đổi trạng thái / ẩn"),
            ("Kéo thả vào Sidebar", "Kéo thẻ game hoặc dòng danh sách thả thẳng vào thư mục bên trái"),
            ("Kéo thả ảnh bìa", "Kéo thả file .jpg / .png / .webp trực tiếp vào bảng Chi tiết game"),
        ],
    ),
    (
        "CHƠI GAME & TAY CẦM XBOX (XINPUT)",
        [
            ("Double Click / Enter", "Khởi chạy ngay trò chơi đang chọn"),
            ("D-Pad / Stick trái", "Di chuyển chọn game trên lưới"),
            ("Nút A", "Khởi chạy trò chơi đang chọn"),
            ("Nút B", "Đóng bảng chi tiết / thoát toàn màn hình"),
            ("Nút Y", "Thêm / bỏ Yêu thích"),
            ("LB / RB", "Chuyển nhanh giữa các mục và thư mục trên Sidebar"),
        ],
    ),
]


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        theme = get_current_theme()
        self.setWindowTitle("Bảng phím tắt & Hướng dẫn nhanh — Nexus")
        self.resize(620, 560)
        self.setMinimumSize(500, 420)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        hdr = QLabel("Bảng phím tắt & Mẹo sử dụng nhanh")
        hdr.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {theme['text_primary']};")
        root.addWidget(hdr)

        sub = QLabel("Làm chủ Nexus Game Launcher trong vài giây — tối ưu thao tác 1 chạm cho laptop.")
        sub.setStyleSheet(f"font-size: 12px; color: {theme['text_secondary']};")
        root.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 2, 4, 2)
        bl.setSpacing(12)

        for title, rows in _SECTIONS:
            card = QFrame()
            card.setObjectName("MonitorCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(16, 12, 16, 12)
            cl.setSpacing(8)

            st = QLabel(title)
            st.setStyleSheet(
                f"font-size: 11px; font-weight: 700; color: {theme['accent']}; letter-spacing: 0.6px;"
            )
            cl.addWidget(st)

            for key_text, desc_text in rows:
                r = QHBoxLayout()
                r.setSpacing(12)
                key_lbl = QLabel(key_text)
                key_lbl.setFixedWidth(158)
                key_lbl.setAlignment(Qt.AlignCenter)
                key_lbl.setStyleSheet(
                    f"background-color: {theme['bg']}; color: {theme['text_primary']}; "
                    f"border: 1px solid {theme['border_strong']}; border-radius: 7px; "
                    "padding: 4px 8px; font-size: 11px; font-weight: 700;"
                )
                desc_lbl = QLabel(desc_text)
                desc_lbl.setWordWrap(True)
                desc_lbl.setStyleSheet(f"font-size: 12px; color: {theme['text_secondary']};")
                r.addWidget(key_lbl)
                r.addWidget(desc_lbl, 1)
                cl.addLayout(r)

            bl.addWidget(card)

        bl.addStretch()
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        btn_close = QPushButton("Đã hiểu")
        btn_close.setObjectName("PlayButton")
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        root.addLayout(footer)
