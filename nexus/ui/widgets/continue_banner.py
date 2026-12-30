from typing import Optional

from PyQt5.QtCore import QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ...config import get_platform_info
from ...models import Game
from ...pixmap_cache import get_pixmap_cache
from ...utils import format_playtime, format_relative_time
from ..theme import get_current_theme
from .game_card import deterministic_palette


def _px_font(px: int, bold: bool = False) -> QFont:
    f = QFont("Segoe UI")
    f.setPixelSize(px)
    f.setWeight(QFont.Bold if bold else QFont.Normal)
    return f


class ContinuePlayingBanner(QWidget):
    launch_requested = pyqtSignal(int)
    detail_requested = pyqtSignal(int)
    dismissed = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(104)
        self._game: Optional[Game] = None
        self._bg_pm: Optional[QPixmap] = None
        self._scaled_bg: Optional[QPixmap] = None
        self._scaled_bg_size: Optional[tuple[int, int]] = None
        self._badge_text = "TIẾP TỤC CHƠI"

        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 14, 16, 14)
        lay.setSpacing(12)

        info_col = QVBoxLayout()
        info_col.setSpacing(3)

        self._badge_lbl = QLabel("TIẾP TỤC CHƠI")
        self._badge_lbl.setStyleSheet(
            "font-size: 10px; font-weight: 800; color: #34D399; letter-spacing: 0.8px; background: transparent;"
        )
        info_col.addWidget(self._badge_lbl)

        self._title_lbl = QLabel("")
        self._title_lbl.setStyleSheet("font-size: 19px; font-weight: 800; color: #F8FAFC; background: transparent;")
        info_col.addWidget(self._title_lbl)

        self._meta_lbl = QLabel("")
        self._meta_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; background: transparent;")
        info_col.addWidget(self._meta_lbl)
        lay.addLayout(info_col, 1)

        self._btn_play = QPushButton("▶  CHƠI TIẾP")
        self._btn_play.setObjectName("PlayButton")
        self._btn_play.setFixedHeight(38)
        self._btn_play.setCursor(Qt.PointingHandCursor)
        self._btn_play.setStyleSheet("padding: 0px 18px; font-size: 13px; font-weight: 800; border-radius: 10px;")
        self._btn_play.clicked.connect(lambda: self._game and self._game.id and self.launch_requested.emit(self._game.id))
        lay.addWidget(self._btn_play)

        self._btn_detail = QPushButton("Chi tiết")
        self._btn_detail.setObjectName("SecondaryButton")
        self._btn_detail.setFixedHeight(38)
        self._btn_detail.setCursor(Qt.PointingHandCursor)
        self._btn_detail.setStyleSheet("padding: 0px 14px; font-size: 12px; border-radius: 10px;")
        self._btn_detail.clicked.connect(lambda: self._game and self._game.id and self.detail_requested.emit(self._game.id))
        lay.addWidget(self._btn_detail)

        btn_close = QPushButton("×")
        btn_close.setFixedSize(26, 26)
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.setToolTip("Ẩn banner (có thể bật lại trong Cài đặt)")
        btn_close.setStyleSheet(
            "QPushButton { background-color: rgba(11,15,23,160); border: 1px solid rgba(255,255,255,0.18); "
            "border-radius: 13px; color: #CBD5E1; font-size: 15px; font-weight: 700; padding: 0; }"
            "QPushButton:hover { background-color: #EF4444; color: #FFFFFF; border-color: #EF4444; }"
        )
        btn_close.clicked.connect(self.dismissed.emit)
        lay.addWidget(btn_close, 0, Qt.AlignTop)

    def release_memory(self) -> None:
        self._bg_pm = None
        self._scaled_bg = None
        self._scaled_bg_size = None

    def set_game(self, game: Optional[Game], is_recent: bool = True) -> None:
        self._game = game
        if game is None:
            self.release_memory()
            self.hide()
            return
        art_src = game.hero_path or game.cover_path
        self._bg_pm = get_pixmap_cache().get_sync(art_src, 680, 112) if art_src else None
        self._scaled_bg = None
        self._scaled_bg_size = None
        self._badge_text = "TIẾP TỤC CHƠI" if is_recent else "NỔI BẬT"
        self._badge_lbl.setText(self._badge_text)
        self._btn_play.setText("▶  CHƠI TIẾP" if is_recent else "▶  CHƠI NGAY")
        self._title_lbl.setText(game.title)
        pinfo = get_platform_info(game.platform)
        meta_parts = [pinfo["label"], format_playtime(game.total_playtime_seconds)]
        if game.last_played_at:
            meta_parts.append(f"Lần cuối: {format_relative_time(game.last_played_at)}")
        self._meta_lbl.setText("  •  ".join(meta_parts))
        self.refresh_theme()
        self.update()

    def refresh_theme(self) -> None:
        theme = get_current_theme()
        self._badge_lbl.setStyleSheet(
            f"font-size: 10px; font-weight: 800; color: {theme['play']}; letter-spacing: 0.8px; background: transparent;"
        )
        self._title_lbl.setStyleSheet("font-size: 19px; font-weight: 800; color: #F8FAFC; background: transparent;")
        self._meta_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; background: transparent;")
        self.update()

    def paintEvent(self, event):
        theme = get_current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        outer = QRectF(2, 2, self.width() - 4, self.height() - 4)
        clip = QPainterPath()
        clip.addRoundedRect(outer, 14, 14)
        p.save()
        p.setClipPath(clip)

        if self._bg_pm is not None:
            ow, oh = int(outer.width()), int(outer.height())
            if self._scaled_bg is None or self._scaled_bg_size != (ow, oh):
                self._scaled_bg = self._bg_pm.scaled(ow, oh, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                self._scaled_bg_size = (ow, oh)
            scaled = self._scaled_bg
            sx = (scaled.width() - ow) // 2
            sy = max(0, int((scaled.height() - outer.height()) * 0.30))
            p.drawPixmap(outer, scaled, QRectF(sx, sy, outer.width(), outer.height()))
        else:
            c1, c2, _ = deterministic_palette(self._game.title if self._game else "nexus")
            grad = QLinearGradient(outer.left(), outer.top(), outer.right(), outer.bottom())
            grad.setColorAt(0.0, QColor(c1))
            grad.setColorAt(1.0, QColor(c2))
            p.fillRect(outer, grad)

        # Readable left-to-right scrim overlay
        bg_c = QColor(theme["sidebar"])
        scrim = QLinearGradient(outer.left(), 0, outer.right(), 0)
        scrim.setColorAt(0.0, QColor(bg_c.red(), bg_c.green(), bg_c.blue(), 238))
        scrim.setColorAt(0.58, QColor(bg_c.red(), bg_c.green(), bg_c.blue(), 196))
        scrim.setColorAt(1.0, QColor(bg_c.red(), bg_c.green(), bg_c.blue(), 228))
        p.fillRect(outer, scrim)

        p.restore()
        p.setPen(QPen(QColor(theme["border_strong"]), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(outer, 14, 14)
