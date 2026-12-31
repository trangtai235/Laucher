import random
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...config import get_platform_info
from ...models import Game
from ...utils import format_playtime
from ..widgets.game_card import _initials, deterministic_palette


class _SpotlightCover(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(196, 286)
        self._game: Optional[Game] = None
        self._pm: Optional[QPixmap] = None

    def set_game(self, game: Optional[Game]) -> None:
        self._game = game
        self._pm = None
        if game:
            for p in (game.cover_path, game.icon_path):
                if p and Path(p).is_file():
                    pm = QPixmap(p)
                    if not pm.isNull():
                        self._pm = pm
                        break
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        clip = QPainterPath()
        clip.addRoundedRect(2, 2, self.width() - 4, self.height() - 4, 16, 16)
        painter.save()
        painter.setClipPath(clip)

        if self._pm is not None:
            scaled = self._pm.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            painter.drawPixmap(
                (self.width() - scaled.width()) // 2,
                (self.height() - scaled.height()) // 2,
                scaled,
            )
        else:
            title = self._game.title if self._game else "?"
            c1, c2, _ = deterministic_palette(title)
            grad = QLinearGradient(0, 0, self.width(), self.height())
            grad.setColorAt(0, QColor(c1))
            grad.setColorAt(1, QColor(c2))
            painter.fillRect(self.rect(), grad)
            painter.setFont(QFont("Segoe UI", 42, QFont.Bold))
            painter.setPen(QColor("#F8FAFC"))
            painter.drawText(self.rect(), Qt.AlignCenter, _initials(title))
        painter.restore()
        painter.setPen(QColor("#38BDF8"))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(2, 2, self.width() - 4, self.height() - 4, 16, 16)


class RandomPickerDialog(QDialog):
    def __init__(
        self,
        games: list[Game],
        parent=None,
        avg_session_by_game: Optional[dict[int, int]] = None,
        online_friend_games: Optional[set[str]] = None,
    ):
        super().__init__(parent)
        self._all_games = [g for g in games if not g.is_hidden]
        self._avg_session = dict(avg_session_by_game or {})
        self._online_friend_games = {str(t).strip().lower() for t in (online_friend_games or set()) if str(t).strip()}
        self._chosen: Optional[Game] = None
        self.launch_game_id: Optional[int] = None
        self._spin_left = 0

        self.setWindowTitle("Chơi gì hôm nay?")
        self.resize(440, 520)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._spin_step)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignHCenter)

        hdr = QLabel("🎲  Chơi gì hôm nay?")
        hdr.setAlignment(Qt.AlignCenter)
        hdr.setStyleSheet("font-size: 20px; font-weight: 800; color: #F8FAFC;")
        layout.addWidget(hdr)

        self._scope_combo = QComboBox()
        self._scope_combo.addItem("Tất cả trò chơi", "all")
        self._scope_combo.addItem("Chỉ game Yêu thích (★)", "fav")
        self._scope_combo.addItem("Game chưa chơi bao giờ", "unplayed")
        self._scope_combo.addItem("Chỉ có ~20 phút (phiên ngắn)", "quick_20")
        self._scope_combo.addItem("Cày dài 1–2 tiếng", "long_session")
        self._scope_combo.addItem("Chơi cùng bạn đang Online", "with_friends")
        layout.addWidget(self._scope_combo)

        cov_row = QHBoxLayout()
        cov_row.addStretch()
        self._cover = _SpotlightCover()
        cov_row.addWidget(self._cover)
        cov_row.addStretch()
        layout.addLayout(cov_row)

        self._title_lbl = QLabel("Nhấn Quay để chọn!")
        self._title_lbl.setAlignment(Qt.AlignCenter)
        self._title_lbl.setWordWrap(True)
        self._title_lbl.setStyleSheet("font-size: 17px; font-weight: 800; color: #F1F5F9;")
        layout.addWidget(self._title_lbl)

        self._meta_lbl = QLabel("")
        self._meta_lbl.setAlignment(Qt.AlignCenter)
        self._meta_lbl.setStyleSheet("font-size: 12px; color: #94A3B8;")
        layout.addWidget(self._meta_lbl)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self._btn_spin = QPushButton("🔄  Quay lại")
        self._btn_spin.setObjectName("SecondaryButton")
        self._btn_spin.setFixedHeight(42)
        self._btn_spin.setCursor(Qt.PointingHandCursor)
        self._btn_spin.clicked.connect(self._start_spin)

        self._btn_play = QPushButton("▶  CHƠI NGAY")
        self._btn_play.setObjectName("PlayButton")
        self._btn_play.setFixedHeight(42)
        self._btn_play.setEnabled(False)
        self._btn_play.setCursor(Qt.PointingHandCursor)
        self._btn_play.clicked.connect(self._play_chosen)

        btn_row.addWidget(self._btn_spin, 1)
        btn_row.addWidget(self._btn_play, 1)
        layout.addLayout(btn_row)

        self._start_spin()

    def _pool(self) -> list[Game]:
        mode = self._scope_combo.currentData()
        if mode == "fav":
            return [g for g in self._all_games if g.is_favorite]
        if mode == "unplayed":
            return [g for g in self._all_games if g.play_count == 0]
        if mode == "quick_20":
            return [
                g for g in self._all_games
                if (g.id in self._avg_session and 0 < self._avg_session[g.id] <= 1800)
                or any(t.lower() in ("indie", "moba", "thể thao", "fps") for t in (g.tags or []))
            ] or list(self._all_games)
        if mode == "long_session":
            return [
                g for g in self._all_games
                if (g.id in self._avg_session and self._avg_session[g.id] >= 2400)
                or any(t.lower() in ("rpg", "thế giới mở", "chiến thuật", "mô phỏng") for t in (g.tags or []))
            ] or list(self._all_games)
        if mode == "with_friends":
            if self._online_friend_games:
                matched = [g for g in self._all_games if g.title.strip().lower() in self._online_friend_games]
                if matched:
                    return matched
            return [g for g in self._all_games if any(t.lower() in ("co-op", "moba", "fps") for t in (g.tags or []))]
        return list(self._all_games)

    def _start_spin(self) -> None:
        pool = self._pool()
        if not pool:
            self._chosen = None
            self._cover.set_game(None)
            self._title_lbl.setText("Không có game nào trong nhóm này")
            self._meta_lbl.setText("Hãy chọn nhóm khác hoặc thêm game mới.")
            self._btn_play.setEnabled(False)
            return
        self._btn_play.setEnabled(False)
        self._spin_left = 10
        self._timer.start(65)

    def _spin_step(self) -> None:
        pool = self._pool()
        if not pool:
            self._timer.stop()
            return
        pick = random.choice(pool)
        self._chosen = pick
        self._cover.set_game(pick)
        self._title_lbl.setText(pick.title)
        pinfo = get_platform_info(pick.platform)
        self._meta_lbl.setText(f"{pinfo['label']}  •  {format_playtime(pick.total_playtime_seconds)}")
        self._spin_left -= 1
        if self._spin_left <= 0:
            self._timer.stop()
            self._btn_play.setEnabled(True)
        else:
            self._timer.setInterval(65 + (10 - self._spin_left) * 14)

    def _play_chosen(self) -> None:
        if self._chosen and self._chosen.id is not None:
            self.launch_game_id = self._chosen.id
            self.accept()
