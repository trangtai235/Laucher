from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QMimeData, QPoint, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QDrag, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ...config import get_platform_info
from ...icon_extractor import load_safe_pixmap
from ...models import Game
from ...utils import format_elapsed_clock, format_playtime, format_relative_time
from .game_card import GAME_DRAG_MIME, _initials, deterministic_palette, make_game_drag_pixmap


class _ThumbWidget(QWidget):
    def __init__(self, game: Game, parent=None):
        super().__init__(parent)
        self.game = game
        self.setFixedSize(46, 54)
        self._pm: Optional[QPixmap] = load_safe_pixmap(game.cover_path) or load_safe_pixmap(game.icon_path)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), 8, 8)
        painter.setClipPath(path)

        if self._pm is not None:
            scaled = self._pm.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        else:
            c1, c2, _ = deterministic_palette(self.game.title)
            grad = QLinearGradient(0, 0, self.width(), self.height())
            grad.setColorAt(0, QColor(c1))
            grad.setColorAt(1, QColor(c2))
            painter.fillRect(self.rect(), grad)
            painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
            painter.setPen(QColor("#F1F5F9"))
            painter.drawText(self.rect(), Qt.AlignCenter, _initials(self.game.title))


class GameListRow(QFrame):
    clicked = pyqtSignal(int)
    launch_requested = pyqtSignal(int)
    favorite_toggled = pyqtSignal(int)
    context_menu_requested = pyqtSignal(int, QPoint)

    def __init__(
        self,
        game: Game,
        selected: bool = False,
        running: bool = False,
        elapsed_seconds: int = 0,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.game = game
        self._running = running
        self._drag_start_pos: Optional[QPoint] = None
        self.setObjectName("GameListRow")
        self.setProperty("selected", "true" if selected else "false")
        self.setProperty("running", "true" if running else "false")
        self.setFixedHeight(70)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_ctx)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(14)

        thumb = _ThumbWidget(game, self)
        layout.addWidget(thumb)

        # Title + platform + tags
        info = QVBoxLayout()
        info.setSpacing(3)
        title_lbl = QLabel(game.title)
        title_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #F1F5F9;")
        info.addWidget(title_lbl)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        pinfo = get_platform_info(game.platform)
        plat_lbl = QLabel(pinfo["label"])
        plat_lbl.setStyleSheet(
            f"font-size: 11px; font-weight: 600; color: {pinfo['color']}; "
            f"background-color: {pinfo['bg_tint']}; border-radius: 5px; padding: 1px 7px;"
        )
        meta_row.addWidget(plat_lbl)

        if game.tags:
            tags_lbl = QLabel(" • ".join(game.tags[:3]))
            tags_lbl.setStyleSheet("font-size: 11px; color: #94A3B8;")
            meta_row.addWidget(tags_lbl)
        meta_row.addStretch()
        info.addLayout(meta_row)
        layout.addLayout(info, 1)

        # Rating
        rating_lbl = QLabel("★" * game.rating + "☆" * (5 - game.rating) if game.rating else "—")
        rating_lbl.setFixedWidth(70)
        rating_lbl.setAlignment(Qt.AlignCenter)
        rating_lbl.setStyleSheet("color: #F59E0B; font-size: 12px;" if game.rating else "color: #475569;")
        layout.addWidget(rating_lbl)

        # Playtime
        pt_col = QVBoxLayout()
        pt_col.setSpacing(1)
        self._pt_lbl = QLabel(
            f"● {format_elapsed_clock(elapsed_seconds)}"
            if running
            else format_playtime(game.total_playtime_seconds)
        )
        self._pt_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._pt_lbl.setStyleSheet(
            "color: #34D399; font-weight: 700; font-size: 12px;"
            if running
            else "color: #E2E8F0; font-weight: 600; font-size: 12px;"
        )
        last_lbl = QLabel("Đang chơi" if running else format_relative_time(game.last_played_at))
        last_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        last_lbl.setStyleSheet("color: #64748B; font-size: 11px;")
        pt_col.addWidget(self._pt_lbl)
        pt_col.addWidget(last_lbl)
        pt_wrap = QWidget()
        pt_wrap.setFixedWidth(86)
        pt_wrap.setLayout(pt_col)
        layout.addWidget(pt_wrap)

        # Favorite button
        fav_btn = QPushButton("★" if game.is_favorite else "☆")
        fav_btn.setObjectName("GhostButton")
        fav_btn.setFixedSize(30, 30)
        fav_btn.setStyleSheet(
            "font-size: 16px; color: #F59E0B; padding: 0;" if game.is_favorite else "font-size: 16px; color: #64748B; padding: 0;"
        )
        fav_btn.clicked.connect(lambda: game.id is not None and self.favorite_toggled.emit(game.id))
        layout.addWidget(fav_btn)

        # Play button
        self._play_btn = QPushButton("Đang chạy" if running else "▶ Chơi")
        self._play_btn.setObjectName("StopTrackButton" if running else "PlayButton")
        self._play_btn.setFixedSize(88, 34)
        self._play_btn.setStyleSheet(
            "padding: 4px 8px; font-size: 12px; font-weight: 700;"
        )
        self._play_btn.clicked.connect(lambda: game.id is not None and self.launch_requested.emit(game.id))
        layout.addWidget(self._play_btn)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", "true" if selected else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def set_running(self, running: bool, elapsed_seconds: int = 0) -> None:
        self._running = running
        self.setProperty("running", "true" if running else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        if running:
            self._pt_lbl.setText(f"● {format_elapsed_clock(elapsed_seconds)}")
            self._pt_lbl.setStyleSheet("color: #34D399; font-weight: 700; font-size: 12px;")
            self._play_btn.setText("Đang chạy")
            self._play_btn.setObjectName("StopTrackButton")
        else:
            self._pt_lbl.setText(format_playtime(self.game.total_playtime_seconds))
            self._pt_lbl.setStyleSheet("color: #E2E8F0; font-weight: 600; font-size: 12px;")
            self._play_btn.setText("▶  Chơi")
            self._play_btn.setObjectName("PlayButton")
        self._play_btn.style().unpolish(self._play_btn)
        self._play_btn.style().polish(self._play_btn)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.game.id is not None:
            self._drag_start_pos = event.pos()
            self.clicked.emit(self.game.id)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (
            self._drag_start_pos is not None
            and self.game.id is not None
            and (event.buttons() & Qt.LeftButton)
            and (event.pos() - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._drag_start_pos = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(GAME_DRAG_MIME, str(self.game.id).encode("utf-8"))
            drag.setMimeData(mime)
            pm = make_game_drag_pixmap(self.game.title)
            drag.setPixmap(pm)
            drag.setHotSpot(QPoint(16, pm.height() // 2))
            drag.exec_(Qt.CopyAction)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.game.id is not None:
            self.launch_requested.emit(self.game.id)
        super().mouseDoubleClickEvent(event)

    def _on_ctx(self, pos: QPoint):
        if self.game.id is not None:
            self.context_menu_requested.emit(self.game.id, self.mapToGlobal(pos))
