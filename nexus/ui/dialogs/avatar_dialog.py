from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QPoint, QRectF, Qt
from PyQt5.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import (
    QColorDialog,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ...config import ACCOUNT_AVATAR_COLORS, AVATAR_FRAMES, AVATAR_PRESETS
from ...supabase_sync import prepare_avatar_jpeg_bytes_ex
from ..avatar_utils import avatar_contrast_text, draw_avatar_preset_glyph, frame_pen


class _AvatarCropCanvas(QWidget):
    """Interactive circular avatar preview supporting mouse-drag pan, wheel zoom, and live frame."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(212, 212)
        self.setCursor(Qt.OpenHandCursor)
        self._photo_pm: Optional[QPixmap] = None
        self._photo_path: Optional[Path] = None
        self._use_photo = False
        self._display_name = "N"
        self._color = "#38BDF8"
        self._frame = "none"
        self._preset = ""
        self._zoom = 1.0
        self._offset_x = 0.0  # -1.0 .. +1.0
        self._offset_y = 0.0  # -1.0 .. +1.0
        self._rotation = 0
        self._dragging = False
        self._drag_start = QPoint()
        self._drag_off_start = (0.0, 0.0)
        self._zoom_cb = None

    def set_zoom_changed_callback(self, cb) -> None:
        self._zoom_cb = cb

    def set_state(
        self,
        display_name: str,
        color: str,
        frame: str,
        preset: str,
        use_photo: bool,
        photo_path: Optional[Path] = None,
    ) -> None:
        self._display_name = display_name or "N"
        self._color = color or "#38BDF8"
        self._frame = frame or "none"
        self._preset = preset or ""
        self._use_photo = bool(use_photo)
        if photo_path is not None and Path(photo_path).is_file():
            self._photo_path = Path(photo_path)
            self._reload_photo_pixmap()
        self.update()

    def _reload_photo_pixmap(self) -> None:
        if self._photo_path is None or not self._photo_path.is_file():
            self._photo_pm = None
            return
        pm = QPixmap(str(self._photo_path))
        if pm.isNull():
            self._photo_pm = None
            return
        if self._rotation % 360:
            from PyQt5.QtGui import QTransform

            pm = pm.transformed(QTransform().rotate(self._rotation % 360), Qt.SmoothTransformation)
        self._photo_pm = pm

    def set_zoom(self, zoom: float) -> None:
        self._zoom = max(1.0, min(3.0, float(zoom)))
        self.update()

    def rotate_90(self) -> None:
        self._rotation = (self._rotation + 90) % 360
        self._reload_photo_pixmap()
        self.update()

    def reset_transform(self) -> None:
        self._zoom = 1.0
        self._offset_x = 0.0
        self._offset_y = 0.0
        self._rotation = 0
        self._reload_photo_pixmap()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._use_photo and self._photo_pm is not None:
            self._dragging = True
            self._drag_start = event.pos()
            self._drag_off_start = (self._offset_x, self._offset_y)
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging and self._photo_pm is not None:
            dx = event.pos().x() - self._drag_start.x()
            dy = event.pos().y() - self._drag_start.y()
            sens = 0.014 / max(1.0, self._zoom * 0.65)
            self._offset_x = max(-1.0, min(1.0, self._drag_off_start[0] - dx * sens))
            self._offset_y = max(-1.0, min(1.0, self._drag_off_start[1] - dy * sens))
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragging:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        if self._use_photo and self._photo_pm is not None:
            delta = 0.1 if event.angleDelta().y() > 0 else -0.1
            new_z = max(1.0, min(3.0, self._zoom + delta))
            self.set_zoom(new_z)
            if self._zoom_cb is not None:
                self._zoom_cb(new_z)
            event.accept()
            return
        super().wheelEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        w, h = self.width(), self.height()

        p.fillRect(self.rect(), QColor("#0B0F17"))

        ring_w = 8.0 if self._frame != "none" else 0.0
        inset = ring_w + 8.0
        inner = QRectF(inset, inset, w - inset * 2, h - inset * 2)

        clip = QPainterPath()
        clip.addEllipse(inner)
        p.save()
        p.setClipPath(clip)

        if self._use_photo and self._photo_pm is not None:
            iw, ih = self._photo_pm.width(), self._photo_pm.height()
            base_side = float(min(iw, ih))
            crop_side = max(16.0, base_side / max(1.0, self._zoom))
            max_dx = max(0.0, (iw - crop_side) / 2.0)
            max_dy = max(0.0, (ih - crop_side) / 2.0)
            cx = (iw / 2.0) + self._offset_x * max_dx
            cy = (ih / 2.0) + self._offset_y * max_dy
            sx = max(0.0, min(iw - crop_side, cx - crop_side / 2.0))
            sy = max(0.0, min(ih - crop_side, cy - crop_side / 2.0))
            p.drawPixmap(inner, self._photo_pm, QRectF(sx, sy, crop_side, crop_side))

            # Subtle rule-of-thirds alignment grid while customizing photo
            p.setPen(QPen(QColor(255, 255, 255, 42), 1.0, Qt.DashLine))
            p.drawLine(int(inner.x() + inner.width() / 3), int(inner.y()), int(inner.x() + inner.width() / 3), int(inner.bottom()))
            p.drawLine(int(inner.x() + 2 * inner.width() / 3), int(inner.y()), int(inner.x() + 2 * inner.width() / 3), int(inner.bottom()))
            p.drawLine(int(inner.x()), int(inner.y() + inner.height() / 3), int(inner.right()), int(inner.y() + inner.height() / 3))
            p.drawLine(int(inner.x()), int(inner.y() + 2 * inner.height() / 3), int(inner.right()), int(inner.y() + 2 * inner.height() / 3))
        else:
            bc = QColor(self._color)
            grad = QLinearGradient(inner.topLeft(), inner.bottomRight())
            grad.setColorAt(0.0, bc.lighter(115))
            grad.setColorAt(1.0, bc.darker(118))
            p.fillRect(inner, grad)
            fg = QColor(avatar_contrast_text(self._color))
            if self._preset:
                draw_avatar_preset_glyph(p, self._preset, inner, fg)
            else:
                from PyQt5.QtGui import QFont

                initial = (self._display_name.strip()[:1] or "N").upper()
                p.setFont(QFont("Segoe UI", 64, QFont.Bold))
                p.setPen(fg)
                p.drawText(inner, Qt.AlignCenter, initial)

        p.restore()

        if self._frame != "none":
            fr_rect = QRectF(6 + ring_w / 2.0, 6 + ring_w / 2.0, w - 12 - ring_w, h - 12 - ring_w)
            pen = frame_pen(self._frame, fr_rect, ring_w)
            if pen is not None:
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(fr_rect)
        else:
            p.setPen(QPen(QColor("#334155"), 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(inner)


class AvatarCustomizerDialog(QDialog):
    """Interactive Avatar Studio: photo crop/zoom/pan/rotate, Google import, presets, colors & frames."""

    def __init__(
        self,
        display_name: str,
        avatar_color: str = "#38BDF8",
        avatar_frame: str = "none",
        avatar_preset: str = "",
        current_photo_path: str = "",
        has_remote_photo: bool = False,
        google_avatar_url: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Tùy chỉnh Avatar Nexus")
        self.resize(708, 540)
        self.setMinimumWidth(650)

        self._display_name = display_name or "Game thủ"
        self._color = avatar_color or "#38BDF8"
        self._frame = avatar_frame or "none"
        self._preset = avatar_preset or ""
        self._has_remote_photo = bool(has_remote_photo)
        self._google_avatar_url = (google_avatar_url or "").strip()
        self._photo_path: Optional[Path] = (
            Path(current_photo_path) if (current_photo_path and Path(current_photo_path).is_file()) else None
        )
        self._use_photo = bool(self._photo_path is not None and not self._preset)
        self._photo_changed = False

        # Outputs
        self.result_mode: str = "preset"  # "photo" | "google" | "preset" | "delete_photo" | "keep"
        self.result_jpeg_bytes: bytes = b""
        self.result_color: str = self._color
        self.result_frame: str = self._frame
        self.result_preset: str = self._preset

        self._frame_btns: dict[str, QPushButton] = {}
        self._preset_btns: dict[str, QPushButton] = {}
        self._color_btns: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        hdr = QLabel("Tùy chỉnh Avatar & Khung viền")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #F8FAFC;")
        root.addWidget(hdr)

        body = QHBoxLayout()
        body.setSpacing(16)

        # Left column: live circular crop preview & photo controls (fixed width keeps right studio roomy)
        left_wrap = QWidget()
        left_wrap.setFixedWidth(226)
        left = QVBoxLayout(left_wrap)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)
        left.setAlignment(Qt.AlignTop)

        self._canvas = _AvatarCropCanvas()
        self._canvas.set_zoom_changed_callback(self._sync_zoom_slider)
        left.addWidget(self._canvas, 0, Qt.AlignHCenter)

        self._zoom_wrap = QWidget()
        zl = QHBoxLayout(self._zoom_wrap)
        zl.setContentsMargins(0, 0, 0, 0)
        zl.setSpacing(6)
        lbl_z = QLabel("Phóng to")
        lbl_z.setStyleSheet("font-size: 11px; color: #94A3B8;")
        self._zoom_slider = QSlider(Qt.Horizontal)
        self._zoom_slider.setRange(100, 300)
        self._zoom_slider.setValue(100)
        self._zoom_slider.valueChanged.connect(lambda v: self._canvas.set_zoom(v / 100.0))
        self._btn_rotate = QPushButton("Xoay 90°")
        self._btn_rotate.setFixedHeight(26)
        self._btn_rotate.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self._btn_rotate.setCursor(Qt.PointingHandCursor)
        self._btn_rotate.clicked.connect(self._canvas.rotate_90)
        self._btn_reset = QPushButton("Đặt lại")
        self._btn_reset.setFixedHeight(26)
        self._btn_reset.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self._btn_reset.setCursor(Qt.PointingHandCursor)
        self._btn_reset.clicked.connect(self._on_reset_crop)
        zl.addWidget(lbl_z)
        zl.addWidget(self._zoom_slider, 1)
        left.addWidget(self._zoom_wrap)

        tr_row = QHBoxLayout()
        tr_row.setSpacing(6)
        tr_row.addWidget(self._btn_rotate, 1)
        tr_row.addWidget(self._btn_reset, 1)
        left.addLayout(tr_row)

        self._hint_lbl = QLabel("Kéo ảnh để căn giữa • Cuộn chuột để phóng to")
        self._hint_lbl.setAlignment(Qt.AlignCenter)
        self._hint_lbl.setWordWrap(True)
        self._hint_lbl.setStyleSheet("font-size: 10px; color: #64748B;")
        left.addWidget(self._hint_lbl)

        self._btn_pick_file = QPushButton("Chọn ảnh từ máy...")
        self._btn_pick_file.setObjectName("AccentButton")
        self._btn_pick_file.setFixedHeight(34)
        self._btn_pick_file.setCursor(Qt.PointingHandCursor)
        self._btn_pick_file.clicked.connect(self._on_pick_photo)
        left.addWidget(self._btn_pick_file)

        self._btn_use_google = QPushButton("Dùng ảnh Google")
        self._btn_use_google.setObjectName("SecondaryButton")
        self._btn_use_google.setFixedHeight(30)
        self._btn_use_google.setCursor(Qt.PointingHandCursor)
        self._btn_use_google.clicked.connect(self._on_use_google)
        self._btn_use_google.setVisible(bool(self._google_avatar_url.startswith("https://")))
        left.addWidget(self._btn_use_google)

        self._btn_use_preset = QPushButton("Dùng biểu tượng / chữ")
        self._btn_use_preset.setObjectName("SecondaryButton")
        self._btn_use_preset.setFixedHeight(30)
        self._btn_use_preset.setCursor(Qt.PointingHandCursor)
        self._btn_use_preset.clicked.connect(self._on_switch_to_preset)
        left.addWidget(self._btn_use_preset)

        self._btn_delete_photo = QPushButton("Xóa ảnh Cloud")
        self._btn_delete_photo.setObjectName("DangerButton")
        self._btn_delete_photo.setFixedHeight(28)
        self._btn_delete_photo.setCursor(Qt.PointingHandCursor)
        self._btn_delete_photo.clicked.connect(self._on_delete_photo)
        self._btn_delete_photo.setVisible(bool(self._has_remote_photo or self._photo_path is not None))
        left.addWidget(self._btn_delete_photo)

        left.addStretch()
        body.addWidget(left_wrap, 0)

        # Right column: Frames, Presets, and Colors inside clean scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rc = QWidget()
        rl = QVBoxLayout(rc)
        rl.setContentsMargins(2, 0, 10, 0)
        rl.setSpacing(12)

        # Frames card
        fr_card = QFrame()
        fr_card.setObjectName("MonitorCard")
        fl = QVBoxLayout(fr_card)
        fl.setContentsMargins(12, 10, 12, 10)
        fl.setSpacing(7)
        fl_t = QLabel("KHUNG VIỀN AVATAR (0 KB STORAGE)")
        fl_t.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.6px;")
        fl.addWidget(fl_t)
        fgrid = QGridLayout()
        fgrid.setSpacing(6)
        for idx, finfo in enumerate(AVATAR_FRAMES):
            fk = finfo["key"]
            btn = QPushButton(finfo["label"])
            btn.setCheckable(True)
            btn.setFixedHeight(30)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, k=fk: self._pick_frame(k))
            self._frame_btns[fk] = btn
            fgrid.addWidget(btn, idx // 2, idx % 2)
        fl.addLayout(fgrid)
        rl.addWidget(fr_card)

        # Presets card
        pr_card = QFrame()
        pr_card.setObjectName("MonitorCard")
        pl = QVBoxLayout(pr_card)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.setSpacing(7)
        pl_t = QLabel("BIỂU TƯỢNG GAME THỦ")
        pl_t.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.6px;")
        pl.addWidget(pl_t)
        pgrid = QGridLayout()
        pgrid.setSpacing(6)
        for idx, (pk, plabel) in enumerate(AVATAR_PRESETS):
            btn = QPushButton(plabel)
            btn.setCheckable(True)
            btn.setFixedHeight(28)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, k=pk: self._pick_preset(k))
            self._preset_btns[pk] = btn
            pgrid.addWidget(btn, idx // 3, idx % 3)
        pl.addLayout(pgrid)
        rl.addWidget(pr_card)

        # Colors card
        cl_card = QFrame()
        cl_card.setObjectName("MonitorCard")
        cl = QVBoxLayout(cl_card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(7)
        cl_t = QLabel("MÀU NỀN AVATAR")
        cl_t.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.6px;")
        cl.addWidget(cl_t)
        crow = QHBoxLayout()
        crow.setSpacing(6)
        for hex_col in ACCOUNT_AVATAR_COLORS:
            sw = QPushButton()
            sw.setFixedSize(26, 26)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip(hex_col)
            sw.clicked.connect(lambda checked=False, c=hex_col: self._pick_color(c))
            self._color_btns[hex_col] = sw
            crow.addWidget(sw)
        crow.addStretch()
        cl.addLayout(crow)
        self._btn_custom_color = QPushButton("Chọn màu khác...")
        self._btn_custom_color.setObjectName("SecondaryButton")
        self._btn_custom_color.setFixedHeight(28)
        self._btn_custom_color.setStyleSheet("padding: 2px 10px; font-size: 11px;")
        self._btn_custom_color.setCursor(Qt.PointingHandCursor)
        self._btn_custom_color.clicked.connect(self._on_pick_custom_color)
        cl.addWidget(self._btn_custom_color, 0, Qt.AlignLeft)
        rl.addWidget(cl_card)

        rl.addStretch()
        scroll.setWidget(rc)
        body.addWidget(scroll, 1)
        root.addLayout(body, 1)

        self._err_lbl = QLabel("")
        self._err_lbl.setWordWrap(True)
        self._err_lbl.setStyleSheet("font-size: 11px; color: #FCA5A5;")
        self._err_lbl.hide()
        root.addWidget(self._err_lbl)

        foot = QHBoxLayout()
        foot.addStretch()
        b_cancel = QPushButton("Hủy")
        b_cancel.setObjectName("SecondaryButton")
        b_cancel.clicked.connect(self.reject)
        self._btn_apply = QPushButton("Lưu Avatar")
        self._btn_apply.setObjectName("PlayButton")
        self._btn_apply.setCursor(Qt.PointingHandCursor)
        self._btn_apply.setFixedHeight(36)
        self._btn_apply.clicked.connect(self._on_apply)
        foot.addWidget(b_cancel)
        foot.addWidget(self._btn_apply)
        root.addLayout(foot)

        self._sync_ui()

    def _sync_zoom_slider(self, zoom: float) -> None:
        self._zoom_slider.blockSignals(True)
        self._zoom_slider.setValue(int(round(zoom * 100)))
        self._zoom_slider.blockSignals(False)

    def _sync_ui(self) -> None:
        self._canvas.set_state(
            display_name=self._display_name,
            color=self._color,
            frame=self._frame,
            preset=self._preset,
            use_photo=self._use_photo,
            photo_path=self._photo_path,
        )
        photo_controls_on = bool(self._use_photo and self._photo_path is not None)
        self._zoom_wrap.setEnabled(photo_controls_on)
        self._btn_rotate.setEnabled(photo_controls_on)
        self._btn_reset.setEnabled(photo_controls_on)
        self._hint_lbl.setVisible(photo_controls_on)

        for fk, btn in self._frame_btns.items():
            sel = fk == self._frame
            btn.setChecked(sel)
            btn.setStyleSheet(
                "QPushButton { background-color: rgba(56,189,248,0.18); border: 1.5px solid #38BDF8; "
                "border-radius: 7px; color: #38BDF8; font-size: 11px; font-weight: 700; padding: 0px 6px; }"
                if sel
                else "QPushButton { background-color: #162033; border: 1px solid #2A3752; "
                "border-radius: 7px; color: #CBD5E1; font-size: 11px; font-weight: 600; padding: 0px 6px; }"
            )

        for pk, btn in self._preset_btns.items():
            sel = (not self._use_photo) and (pk == self._preset)
            btn.setChecked(sel)
            btn.setStyleSheet(
                "QPushButton { background-color: rgba(56,189,248,0.18); border: 1.5px solid #38BDF8; "
                "border-radius: 7px; color: #38BDF8; font-size: 11px; font-weight: 700; padding: 0px 4px; }"
                if sel
                else "QPushButton { background-color: #162033; border: 1px solid #2A3752; "
                "border-radius: 7px; color: #CBD5E1; font-size: 11px; font-weight: 600; padding: 0px 4px; }"
            )

        for hex_col, btn in self._color_btns.items():
            sel = hex_col.lower() == self._color.lower()
            border = "2.5px solid #F8FAFC" if sel else "1px solid rgba(255,255,255,0.18)"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hex_col}; border: {border}; border-radius: 13px; padding: 0px; }}"
            )

    def _on_pick_photo(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn ảnh đại diện",
            "",
            "Ảnh (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not fp:
            return
        self._photo_path = Path(fp)
        self._use_photo = True
        self._photo_changed = True
        self._preset = ""
        self._canvas.reset_transform()
        self._sync_zoom_slider(1.0)
        self._btn_delete_photo.show()
        self._err_lbl.hide()
        self._sync_ui()

    def _on_use_google(self) -> None:
        self.result_mode = "google"
        self.result_color = self._color
        self.result_frame = self._frame
        self.result_preset = ""
        self.accept()

    def _on_switch_to_preset(self) -> None:
        self._use_photo = False
        self._sync_ui()

    def _on_delete_photo(self) -> None:
        self.result_mode = "delete_photo"
        self.result_color = self._color
        self.result_frame = self._frame
        self.result_preset = self._preset
        self.accept()

    def _on_reset_crop(self) -> None:
        self._canvas.reset_transform()
        self._sync_zoom_slider(1.0)

    def _pick_frame(self, key: str) -> None:
        self._frame = key
        self._sync_ui()

    def _pick_preset(self, key: str) -> None:
        self._preset = key
        self._use_photo = False
        self._sync_ui()

    def _pick_color(self, hex_col: str) -> None:
        self._color = hex_col
        self._use_photo = False
        self._sync_ui()

    def _on_pick_custom_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self, "Chọn màu nền Avatar")
        if chosen.isValid():
            self._color = chosen.name().upper()
            self._use_photo = False
            self._sync_ui()

    def _on_apply(self) -> None:
        self.result_color = self._color
        self.result_frame = self._frame
        self.result_preset = "" if self._use_photo else self._preset

        if self._use_photo and self._photo_path is not None and self._photo_path.is_file():
            if self._photo_changed or self._canvas._zoom > 1.01 or self._canvas._rotation != 0 or abs(self._canvas._offset_x) > 0.01 or abs(self._canvas._offset_y) > 0.01:
                try:
                    self.result_jpeg_bytes = prepare_avatar_jpeg_bytes_ex(
                        self._photo_path,
                        size=160,
                        zoom=self._canvas._zoom,
                        offset_x=self._canvas._offset_x,
                        offset_y=self._canvas._offset_y,
                        rotation=self._canvas._rotation,
                    )
                    self.result_mode = "photo"
                except Exception as exc:
                    self._err_lbl.setText(f"Không xử lý được ảnh: {exc}")
                    self._err_lbl.show()
                    return
            else:
                self.result_mode = "keep"
        else:
            self.result_mode = "preset"
        self.accept()
