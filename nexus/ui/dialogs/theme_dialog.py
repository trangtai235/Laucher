from typing import Optional

from PyQt5.QtCore import QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..theme import (
    DEFAULT_CUSTOM_THEME_COLORS,
    THEMES,
    _normalize_hex,
    build_custom_theme,
    get_custom_theme_colors,
)

_BONUS_PRESETS = [
    ("Neon Cyber", {"bg": "#080716", "surface": "#161233", "accent": "#EC4899", "accent2": "#06B6D4", "play": "#10B981"}),
    ("Sakura Night", {"bg": "#120B14", "surface": "#221527", "accent": "#F472B6", "accent2": "#C084FC", "play": "#34D399"}),
    ("Arctic Teal", {"bg": "#081216", "surface": "#10242B", "accent": "#2DD4BF", "accent2": "#38BDF8", "play": "#22C55E"}),
]

_COLOR_FIELDS = [
    ("accent", "Màu chủ đạo (Accent)", "Viền chọn, thanh tìm kiếm, nút + Thêm game"),
    ("accent2", "Màu chuyển sắc (Accent 2)", "Phối gradient cùng Accent và cột biểu đồ"),
    ("play", "Màu nút Chơi (Play)", "Nút CHƠI NGAY, chấm trạng thái đang chạy"),
    ("bg", "Màu nền chính (Background)", "Nền toàn bộ ứng dụng"),
    ("surface", "Màu bề mặt thẻ (Surface)", "Khung Sidebar, card, ô nhập liệu"),
]


class _ThemePreviewCard(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(138)
        self._palette: dict = build_custom_theme(DEFAULT_CUSTOM_THEME_COLORS)

    def set_palette_dict(self, palette: dict) -> None:
        self._palette = dict(palette)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = self._palette
        w, h = self.width(), self.height()

        shell = QRectF(1, 1, w - 2, h - 2)
        clip = QPainterPath()
        clip.addRoundedRect(shell, 12, 12)
        p.save()
        p.setClipPath(clip)

        # Bg + Sidebar
        p.fillRect(shell, QColor(pal["bg"]))
        sb_w = 132
        p.fillRect(QRectF(0, 0, sb_w, h), QColor(pal["sidebar"]))
        p.setPen(QPen(QColor(pal["border"]), 1))
        p.drawLine(sb_w, 0, sb_w, h)

        # Fake active nav item in sidebar
        nav = QRectF(10, 18, sb_w - 20, 28)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal["nav_active_bg"]))
        p.drawRoundedRect(nav, 7, 7)
        p.setBrush(QColor(pal["accent"]))
        p.drawRoundedRect(QRectF(10, 22, 3, 20), 1.5, 1.5)
        f = QFont("Segoe UI")
        f.setPixelSize(11)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(pal["accent"]))
        p.drawText(nav.adjusted(12, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft, "Tất cả game")

        nav2 = QRectF(10, 52, sb_w - 20, 24)
        f2 = QFont("Segoe UI")
        f2.setPixelSize(11)
        p.setFont(f2)
        p.setPen(QColor(pal["text_secondary"]))
        p.drawText(nav2.adjusted(12, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft, "Thư mục • Riot")

        # Fake TopBar buttons
        btn_add = QRectF(w - 102, 14, 88, 28)
        g_acc = QLinearGradient(btn_add.topLeft(), btn_add.bottomRight())
        g_acc.setColorAt(0, QColor(pal["accent"]))
        g_acc.setColorAt(1, QColor(pal["accent2"]))
        p.setBrush(g_acc)
        p.drawRoundedRect(btn_add, 8, 8)
        p.setFont(f)
        p.setPen(QColor(pal["accent_fg"]))
        p.drawText(btn_add, Qt.AlignCenter, "+ Thêm game")

        # Fake Game Card preview
        card = QRectF(sb_w + 18, 54, 152, 82)
        p.setBrush(QColor(pal["card"]))
        p.setPen(QPen(QColor(pal["accent"]), 1.8))
        p.drawRoundedRect(card, 10, 10)

        p.setFont(f)
        p.setPen(QColor(pal["text_primary"]))
        p.drawText(card.adjusted(12, 10, -10, -34), Qt.AlignLeft | Qt.AlignVCenter, "Grand Theft Auto V")
        p.setFont(f2)
        p.setPen(QColor(pal["text_muted"]))
        p.drawText(card.adjusted(12, 32, -10, -12), Qt.AlignLeft | Qt.AlignVCenter, "Steam • 12g 30p")

        # Fake Play Button
        play_btn = QRectF(sb_w + 186, 66, 124, 38)
        g_play = QLinearGradient(play_btn.topLeft(), play_btn.bottomRight())
        g_play.setColorAt(0, QColor(pal["play"]))
        g_play.setColorAt(1, QColor(pal["play2"]))
        p.setPen(Qt.NoPen)
        p.setBrush(g_play)
        p.drawRoundedRect(play_btn, 10, 10)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(play_btn, Qt.AlignCenter, "▶  CHƠI NGAY")

        p.setFont(f2)
        p.setPen(QColor(pal["text_secondary"]))
        p.drawText(QRectF(sb_w + 186, 110, 180, 22), Qt.AlignLeft | Qt.AlignVCenter, "Xem trước trực tiếp")

        p.restore()
        p.setPen(QPen(QColor(pal["border_strong"]), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(shell, 12, 12)


class ThemeCustomizerDialog(QDialog):
    preview_changed = pyqtSignal(dict)  # emits normalized 5-key color dict
    wallpaper_preview_changed = pyqtSignal(str, int, int)  # path, dim, blur

    def __init__(
        self,
        initial_colors: Optional[dict] = None,
        initial_wallpaper: str = "",
        initial_dim: int = 72,
        initial_blur: int = 8,
        parent=None,
    ):
        super().__init__(parent)
        base = initial_colors if isinstance(initial_colors, dict) and initial_colors else get_custom_theme_colors()
        self._colors: dict[str, str] = {
            k: _normalize_hex(base.get(k), DEFAULT_CUSTOM_THEME_COLORS[k])
            for k in DEFAULT_CUSTOM_THEME_COLORS
        }
        self.result_colors: dict[str, str] = dict(self._colors)
        self.result_wallpaper_path: str = str(initial_wallpaper or "")
        self.result_wallpaper_dim: int = max(40, min(92, int(initial_dim)))
        self.result_wallpaper_blur: int = max(0, min(20, int(initial_blur)))
        self._swatches: dict[str, QPushButton] = {}
        self._hex_edits: dict[str, QLineEdit] = {}

        self.setWindowTitle("Studio Tùy chỉnh Màu & Ảnh nền — Nexus Game Launcher")
        self.resize(690, 720)
        self.setMinimumSize(600, 560)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 14, 20, 14)
        outer.setSpacing(10)

        hdr = QLabel("Studio Tùy chỉnh Màu & Ảnh nền")
        hdr.setStyleSheet("font-size: 18px; font-weight: 800;")
        outer.addWidget(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 6, 0)
        root.setSpacing(10)

        # Quick presets strip
        preset_card = QFrame()
        preset_card.setObjectName("MonitorCard")
        pl = QVBoxLayout(preset_card)
        pl.setContentsMargins(14, 10, 14, 10)
        pl.setSpacing(7)
        pt = QLabel("MẪU GỢI Ý KHỞI TẠO NHANH")
        pt.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.6px;")
        pl.addWidget(pt)

        prow1 = QHBoxLayout()
        prow1.setSpacing(6)
        for tkey, tinfo in THEMES.items():
            short = tinfo["label"].split(" (")[0]
            pb = QPushButton(short)
            pb.setObjectName("ChipButton")
            pb.setCursor(Qt.PointingHandCursor)
            pb.clicked.connect(
                lambda checked=False, ti=tinfo: self._apply_preset(
                    {
                        "bg": ti["bg"],
                        "surface": ti["surface"],
                        "accent": ti["accent"],
                        "accent2": ti["accent2"],
                        "play": ti["play"],
                    }
                )
            )
            prow1.addWidget(pb)
        prow1.addStretch()
        pl.addLayout(prow1)

        prow2 = QHBoxLayout()
        prow2.setSpacing(6)
        for pname, pcols in _BONUS_PRESETS:
            pb = QPushButton(pname)
            pb.setObjectName("ChipButton")
            pb.setCursor(Qt.PointingHandCursor)
            pb.clicked.connect(lambda checked=False, c=pcols: self._apply_preset(c))
            prow2.addWidget(pb)
        prow2.addStretch()
        pl.addLayout(prow2)
        root.addWidget(preset_card)

        # 5 color editors
        edit_card = QFrame()
        edit_card.setObjectName("MonitorCard")
        el = QVBoxLayout(edit_card)
        el.setContentsMargins(14, 10, 14, 10)
        el.setSpacing(8)

        for key, title, hint in _COLOR_FIELDS:
            row = QHBoxLayout()
            row.setSpacing(10)

            sw = QPushButton()
            sw.setFixedSize(36, 32)
            sw.setCursor(Qt.PointingHandCursor)
            sw.clicked.connect(lambda checked=False, k=key: self._pick_color(k))
            self._swatches[key] = sw
            row.addWidget(sw)

            txt_col = QVBoxLayout()
            txt_col.setSpacing(1)
            tl = QLabel(title)
            tl.setStyleSheet("font-size: 12px; font-weight: 700;")
            hl = QLabel(hint)
            hl.setStyleSheet("font-size: 11px; color: #7A88A8;")
            txt_col.addWidget(tl)
            txt_col.addWidget(hl)
            row.addLayout(txt_col, 1)

            he = QLineEdit(self._colors[key])
            he.setFixedSize(98, 32)
            he.setStyleSheet("padding: 4px 8px; font-size: 12px; font-weight: 600;")
            he.setAlignment(Qt.AlignCenter)
            he.editingFinished.connect(lambda k=key, w=he: self._on_hex_entered(k, w.text()))
            self._hex_edits[key] = he
            row.addWidget(he)

            btn_pick = QPushButton("Chọn màu...")
            btn_pick.setObjectName("SecondaryButton")
            btn_pick.setFixedHeight(32)
            btn_pick.setStyleSheet("padding: 4px 12px; font-size: 12px;")
            btn_pick.setCursor(Qt.PointingHandCursor)
            btn_pick.clicked.connect(lambda checked=False, k=key: self._pick_color(k))
            row.addWidget(btn_pick)
            el.addLayout(row)

        root.addWidget(edit_card)

        # Live preview card
        self._preview = _ThemePreviewCard()
        root.addWidget(self._preview)

        # Custom wallpaper card
        wp_card = QFrame()
        wp_card.setObjectName("MonitorCard")
        wpl = QVBoxLayout(wp_card)
        wpl.setContentsMargins(14, 10, 14, 10)
        wpl.setSpacing(8)
        wpt = QLabel("ẢNH NỀN TÙY CHỈNH (WALLPAPER)")
        wpt.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.6px;")
        wpl.addWidget(wpt)

        wp_row = QHBoxLayout()
        self._wp_edit = QLineEdit(self.result_wallpaper_path)
        self._wp_edit.setPlaceholderText("Chọn ảnh nền gaming / anime (.png, .jpg, .webp)...")
        btn_wp_pick = QPushButton("Chọn ảnh...")
        btn_wp_pick.setObjectName("SecondaryButton")
        btn_wp_pick.setCursor(Qt.PointingHandCursor)
        btn_wp_pick.clicked.connect(self._pick_wallpaper)
        btn_wp_clear = QPushButton("Xóa ảnh")
        btn_wp_clear.setObjectName("SecondaryButton")
        btn_wp_clear.setCursor(Qt.PointingHandCursor)
        btn_wp_clear.clicked.connect(self._clear_wallpaper)
        wp_row.addWidget(self._wp_edit, 1)
        wp_row.addWidget(btn_wp_pick)
        wp_row.addWidget(btn_wp_clear)
        wpl.addLayout(wp_row)

        sl_row = QHBoxLayout()
        sl_row.setSpacing(12)
        self._dim_lbl = QLabel(f"Độ tối: {self.result_wallpaper_dim}%")
        self._dim_lbl.setFixedWidth(84)
        self._dim_slider = QSlider(Qt.Horizontal)
        self._dim_slider.setRange(40, 92)
        self._dim_slider.setValue(self.result_wallpaper_dim)
        self._dim_slider.valueChanged.connect(self._on_wp_slider_changed)

        self._blur_lbl = QLabel(f"Độ mờ: {self.result_wallpaper_blur}")
        self._blur_lbl.setFixedWidth(74)
        self._blur_slider = QSlider(Qt.Horizontal)
        self._blur_slider.setRange(0, 20)
        self._blur_slider.setValue(self.result_wallpaper_blur)
        self._blur_slider.valueChanged.connect(self._on_wp_slider_changed)

        sl_row.addWidget(self._dim_lbl)
        sl_row.addWidget(self._dim_slider, 1)
        sl_row.addWidget(self._blur_lbl)
        sl_row.addWidget(self._blur_slider, 1)
        wpl.addLayout(sl_row)
        root.addWidget(wp_card)

        self.chk_live = QCheckBox("Xem thử trực tiếp trên cửa sổ chính")
        self.chk_live.setChecked(True)
        root.addWidget(self.chk_live)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # Footer
        footer = QHBoxLayout()
        btn_reset = QPushButton("Khôi phục mặc định")
        btn_reset.setObjectName("SecondaryButton")
        btn_reset.setCursor(Qt.PointingHandCursor)
        btn_reset.clicked.connect(lambda: self._apply_preset(DEFAULT_CUSTOM_THEME_COLORS))
        footer.addWidget(btn_reset)
        footer.addStretch()

        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Lưu && Áp dụng")
        btn_save.setObjectName("PlayButton")
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_save.clicked.connect(self._on_save)
        footer.addWidget(btn_cancel)
        footer.addWidget(btn_save)
        outer.addLayout(footer)

        self._refresh_ui(emit_live=False)

    def _apply_preset(self, colors: dict) -> None:
        for k in DEFAULT_CUSTOM_THEME_COLORS:
            self._colors[k] = _normalize_hex(colors.get(k), DEFAULT_CUSTOM_THEME_COLORS[k])
        self._refresh_ui(emit_live=True)

    def _pick_color(self, key: str) -> None:
        initial = QColor(self._colors[key])
        chosen = QColorDialog.getColor(initial, self, f"Chọn màu: {key}")
        if chosen.isValid():
            self._colors[key] = chosen.name().upper()
            self._refresh_ui(emit_live=True)

    def _on_hex_entered(self, key: str, raw: str) -> None:
        self._colors[key] = _normalize_hex(raw, self._colors[key])
        self._refresh_ui(emit_live=True)

    def _refresh_ui(self, emit_live: bool = True) -> None:
        for k, hex_c in self._colors.items():
            self._swatches[k].setStyleSheet(
                f"QPushButton {{ background-color: {hex_c}; border: 1.5px solid rgba(255,255,255,0.45); border-radius: 7px; padding: 0; }}"
            )
            self._hex_edits[k].blockSignals(True)
            self._hex_edits[k].setText(hex_c)
            self._hex_edits[k].blockSignals(False)
        self._preview.set_palette_dict(build_custom_theme(self._colors))
        if emit_live and self.chk_live.isChecked():
            self.preview_changed.emit(dict(self._colors))

    def _pick_wallpaper(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Chọn ảnh nền giao diện", "", "Hình ảnh (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if path:
            self._wp_edit.setText(path)
            self._emit_wp_preview()

    def _clear_wallpaper(self) -> None:
        self._wp_edit.clear()
        self._emit_wp_preview()

    def _on_wp_slider_changed(self) -> None:
        self._dim_lbl.setText(f"Độ tối: {self._dim_slider.value()}%")
        self._blur_lbl.setText(f"Độ mờ: {self._blur_slider.value()}")
        self._emit_wp_preview()

    def _emit_wp_preview(self) -> None:
        if self.chk_live.isChecked():
            self.wallpaper_preview_changed.emit(
                self._wp_edit.text().strip(),
                int(self._dim_slider.value()),
                int(self._blur_slider.value()),
            )

    def _on_save(self) -> None:
        for k, ed in self._hex_edits.items():
            self._colors[k] = _normalize_hex(ed.text(), self._colors[k])
        self.result_colors = dict(self._colors)
        self.result_wallpaper_path = self._wp_edit.text().strip()
        self.result_wallpaper_dim = int(self._dim_slider.value())
        self.result_wallpaper_blur = int(self._blur_slider.value())
        self.accept()
