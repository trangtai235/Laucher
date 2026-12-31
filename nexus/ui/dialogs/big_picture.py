from datetime import datetime
from typing import Optional

import psutil
from PyQt5.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...config import get_platform_info
from ...models import Game
from ...pixmap_cache import get_pixmap_cache
from ...utils import format_playtime
from ..theme import get_current_theme
from ..widgets.game_card import _initials, deterministic_palette


class _ConsoleCard(QWidget):
    def __init__(self, game: Game, selected: bool = False, parent=None):
        super().__init__(parent)
        self.game = game
        self.selected = selected
        self.setFixedSize(196 if selected else 156, 272 if selected else 218)
        self.setCursor(Qt.PointingHandCursor)
        src = game.cover_path or game.icon_path
        self._pm: Optional[QPixmap] = get_pixmap_cache().get_sync(src, 220, 310) if src else None

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = QRectF(3, 3, self.width() - 6, self.height() - 6)
        clip = QPainterPath()
        clip.addRoundedRect(r, 14, 14)
        p.save()
        p.setClipPath(clip)
        if self._pm is not None:
            sc = self._pm.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - sc.width()) // 2, (self.height() - sc.height()) // 2, sc)
        else:
            c1, c2, _ = deterministic_palette(self.game.title)
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0.0, QColor(c1))
            g.setColorAt(1.0, QColor(c2))
            p.fillRect(r, g)
            p.setPen(QColor("#F8FAFC"))
            p.setFont(QFont("Segoe UI", 34 if self.selected else 24, QFont.Bold))
            p.drawText(r, Qt.AlignCenter, _initials(self.game.title))
        p.restore()
        theme = get_current_theme()
        if self.selected:
            p.setPen(QPen(QColor(theme["accent"]), 3.0))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 14, 14)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 45), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 14, 14)


class BigPictureWindow(QWidget):
    """PS5 / Steam Deck inspired fullscreen console mode (100% lazy-loaded)."""

    launch_requested = pyqtSignal(int)
    closed = pyqtSignal()

    def __init__(self, games: list[Game], online_friends_count: int = 0, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle("Nexus Console Mode")
        self._all_games = [g for g in games if not g.is_hidden]
        self._filtered: list[Game] = list(self._all_games)
        self._scope = "all"
        self._index = 0
        self._online_friends = int(online_friends_count or 0)
        self._bg_pm: Optional[QPixmap] = None
        self._card_widgets: list[_ConsoleCard] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(48, 30, 48, 34)
        root.setSpacing(16)

        # Top HUD bar
        hud = QHBoxLayout()
        brand = QLabel("NEXUS CONSOLE")
        brand.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8; letter-spacing: 2px;")
        hud.addWidget(brand)
        hud.addSpacing(20)

        self._scope_btns: dict[str, QPushButton] = {}
        for key, lbl in (("all", "Tất cả"), ("recent", "Gần đây"), ("fav", "Yêu thích")):
            b = QPushButton(lbl)
            b.setCheckable(True)
            b.setFixedHeight(32)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda checked=False, k=key: self._set_scope(k))
            self._scope_btns[key] = b
            hud.addWidget(b)

        hud.addStretch()
        self._hud_info = QLabel("")
        self._hud_info.setStyleSheet("font-size: 13px; font-weight: 600; color: #CBD5E1;")
        hud.addWidget(self._hud_info)
        hud.addSpacing(14)

        btn_exit = QPushButton("Thoát Console (Esc)")
        btn_exit.setObjectName("SecondaryButton")
        btn_exit.setFixedHeight(32)
        btn_exit.setCursor(Qt.PointingHandCursor)
        btn_exit.clicked.connect(self.close)
        hud.addWidget(btn_exit)
        root.addLayout(hud)

        root.addStretch(2)

        # Spotlight Game Info
        self._title_lbl = QLabel("Chưa có trò chơi")
        self._title_lbl.setStyleSheet("font-size: 40px; font-weight: 800; color: #F8FAFC;")
        root.addWidget(self._title_lbl)

        self._meta_lbl = QLabel("")
        self._meta_lbl.setStyleSheet("font-size: 15px; font-weight: 600; color: #CBD5E1;")
        root.addWidget(self._meta_lbl)

        act_row = QHBoxLayout()
        act_row.setSpacing(14)
        self._btn_play = QPushButton("▶  CHƠI NGAY  (Enter)")
        self._btn_play.setObjectName("PlayButton")
        self._btn_play.setFixedSize(230, 48)
        self._btn_play.setCursor(Qt.PointingHandCursor)
        self._btn_play.setStyleSheet("font-size: 14px; font-weight: 800; border-radius: 12px;")
        self._btn_play.clicked.connect(self._launch_current)
        act_row.addWidget(self._btn_play)

        self._comp_lbl = QLabel("")
        self._comp_lbl.setStyleSheet("font-size: 12px; color: #38BDF8; font-weight: 600;")
        act_row.addWidget(self._comp_lbl)
        act_row.addStretch()
        root.addLayout(act_row)

        root.addSpacing(18)

        # Carousel row (shows up to 7 cards centered around selection)
        self._strip_row = QHBoxLayout()
        self._strip_row.setSpacing(16)
        self._strip_row.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        root.addLayout(self._strip_row)

        hint = QLabel("Phím ← / → để chọn game  •  Enter / A để chơi  •  Esc / B để quay lại Desktop")
        hint.setStyleSheet("font-size: 12px; color: #94A3B8; padding-top: 8px;")
        root.addWidget(hint)

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(10000)
        self._clock_timer.timeout.connect(self._update_hud)
        self._clock_timer.start()

        self._set_scope("all")
        self._update_hud()

    def _update_hud(self) -> None:
        now_txt = datetime.now().strftime("%H:%M")
        parts = [now_txt]
        try:
            batt = psutil.sensors_battery()
            if batt is not None:
                parts.append(f"Pin {int(round(batt.percent))}%" + (" ⚡" if batt.power_plugged else ""))
        except Exception:
            pass
        if self._online_friends > 0:
            parts.append(f"{self._online_friends} bạn online")
        self._hud_info.setText("   •   ".join(parts))

    def _set_scope(self, scope: str) -> None:
        self._scope = scope
        if scope == "recent":
            self._filtered = sorted(
                [g for g in self._all_games if g.last_played_at],
                key=lambda g: g.last_played_at or "",
                reverse=True,
            )
        elif scope == "fav":
            self._filtered = [g for g in self._all_games if g.is_favorite]
        else:
            self._filtered = sorted(
                self._all_games,
                key=lambda g: (0 if g.is_pinned else 1, -(g.play_count or 0), g.title.lower()),
            )
        self._index = 0
        for k, b in self._scope_btns.items():
            sel = k == scope
            b.setChecked(sel)
            b.setStyleSheet(
                "QPushButton { background-color: rgba(56,189,248,0.22); border: 1.5px solid #38BDF8; "
                "border-radius: 16px; color: #38BDF8; font-weight: 700; padding: 0px 16px; }"
                if sel
                else "QPushButton { background-color: rgba(15,23,42,0.55); border: 1px solid #334155; "
                "border-radius: 16px; color: #CBD5E1; font-weight: 600; padding: 0px 16px; }"
            )
        self._render()

    def move_selection(self, delta: int) -> None:
        if not self._filtered:
            return
        self._index = (self._index + delta) % len(self._filtered)
        self._render()

    def _clear_strip(self) -> None:
        while self._strip_row.count():
            it = self._strip_row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._card_widgets.clear()

    def _render(self) -> None:
        self._clear_strip()
        if not self._filtered:
            self._bg_pm = None
            self._title_lbl.setText("Không có game trong mục này")
            self._meta_lbl.setText("Chọn mục khác bằng thanh phía trên.")
            self._comp_lbl.setText("")
            self._btn_play.setEnabled(False)
            self.update()
            return

        cur = self._filtered[self._index]
        self._btn_play.setEnabled(True)
        self._title_lbl.setText(cur.title)
        pinfo = get_platform_info(cur.platform)
        self._meta_lbl.setText(
            f"{pinfo['label']}  •  {format_playtime(cur.total_playtime_seconds)}  •  {cur.play_count} lần mở"
        )
        if cur.companion_apps:
            names = ", ".join(str(c.get("name") or "App") for c in cur.companion_apps[:3])
            self._comp_lbl.setText(f"Tự mở kèm: {names}")
        else:
            self._comp_lbl.setText("")

        bg_src = cur.hero_path or cur.cover_path
        self._bg_pm = get_pixmap_cache().get_sync(bg_src, 1280, 720) if bg_src else None

        start = max(0, self._index - 2)
        window = self._filtered[start : start + 7]
        for i, g in enumerate(window):
            abs_i = start + i
            card = _ConsoleCard(g, selected=(abs_i == self._index))
            card.mousePressEvent = lambda ev, idx=abs_i: self._on_card_clicked(idx)
            self._card_widgets.append(card)
            self._strip_row.addWidget(card)
        self.update()

    def _on_card_clicked(self, idx: int) -> None:
        if idx == self._index:
            self._launch_current()
        else:
            self._index = idx
            self._render()

    def _launch_current(self) -> None:
        if not self._filtered:
            return
        g = self._filtered[self._index]
        if g.id is not None:
            self.launch_requested.emit(g.id)
            self.close()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Right, Qt.Key_D):
            self.move_selection(1)
        elif key in (Qt.Key_Left, Qt.Key_A):
            self.move_selection(-1)
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._launch_current()
        elif key in (Qt.Key_Escape, Qt.Key_F10):
            self.close()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        if self._bg_pm is not None:
            sc = self._bg_pm.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - sc.width()) // 2, (self.height() - sc.height()) // 2, sc)
        else:
            grad = QLinearGradient(0, 0, self.width(), self.height())
            grad.setColorAt(0.0, QColor("#0B0F17"))
            grad.setColorAt(1.0, QColor("#172554"))
            p.fillRect(self.rect(), grad)
        ov = QLinearGradient(0, 0, 0, self.height())
        ov.setColorAt(0.0, QColor(8, 12, 22, 175))
        ov.setColorAt(0.5, QColor(8, 12, 22, 195))
        ov.setColorAt(1.0, QColor(8, 12, 22, 240))
        p.fillRect(self.rect(), ov)

    def closeEvent(self, event):
        self._clock_timer.stop()
        self._bg_pm = None
        self.closed.emit()
        super().closeEvent(event)
