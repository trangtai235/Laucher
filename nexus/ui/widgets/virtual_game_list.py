from typing import Optional

from PyQt5.QtCore import QMimeData, QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (
    QColor,
    QCursor,
    QDrag,
    QFontMetrics,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt5.QtWidgets import QAbstractItemView, QApplication, QFrame, QListView, QStyledItemDelegate

from ...config import get_platform_info
from ...models import Game
from ...pixmap_cache import get_pixmap_cache
from ...utils import format_disk_size, format_elapsed_clock, format_playtime, format_relative_time
from ..theme import get_current_theme
from .game_card import (
    GAME_DRAG_MIME,
    _initials,
    _make_px_font,
    deterministic_palette,
    make_game_drag_pixmap,
)
from .virtual_game_grid import GameGridModel

_ROW_HEIGHT = 78
_PAD_X = 18
_PAD_Y = 4


def _card_rect(option_rect) -> QRectF:
    return QRectF(
        option_rect.left() + _PAD_X,
        option_rect.top() + _PAD_Y,
        max(120, option_rect.width() - _PAD_X * 2),
        max(56, option_rect.height() - _PAD_Y * 2),
    )


def _play_btn_rect(card: QRectF) -> QRectF:
    bw, bh = 88.0, 34.0
    return QRectF(card.right() - 12.0 - bw, card.center().y() - bh / 2.0, bw, bh)


def _fav_btn_rect(card: QRectF) -> QRectF:
    pr = _play_btn_rect(card)
    sz = 30.0
    return QRectF(pr.left() - 10.0 - sz, card.center().y() - sz / 2.0, sz, sz)


class GameListDelegate(QStyledItemDelegate):
    def __init__(self, view: "VirtualGameListView", parent=None):
        super().__init__(parent)
        self._view = view

    def sizeHint(self, option, index) -> QSize:
        return QSize(max(360, self._view.viewport().width()), _ROW_HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        game = index.data(Qt.UserRole)
        if not isinstance(game, Game):
            return

        theme = get_current_theme()
        card = _card_rect(option.rect)
        selected = game.id is not None and game.id == self._view.selected_game_id
        hovered = index.row() == self._view.hovered_row
        running, elapsed = self._view.running_info(game.id)
        fast = self._view.fast_render

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, not fast)

        # Row background & border
        bg_hex = theme["card_hover"] if hovered else (theme["nav_active_bg"] if selected else theme["surface"])
        if running:
            border_color = QColor(theme["play"])
            border_w = 1.8
        elif selected:
            border_color = QColor(theme["accent"])
            border_w = 1.8
        elif hovered:
            border_color = QColor(theme["border_strong"])
            border_w = 1.2
        else:
            border_color = QColor(theme["border"])
            border_w = 1.0

        painter.setBrush(QColor(bg_hex))
        painter.setPen(QPen(border_color, border_w))
        painter.drawRoundedRect(card, 12, 12)

        # Thumbnail (46x54 via bounded LRU PixmapCache — never full-res!)
        thumb_rect = QRectF(card.left() + 12, card.center().y() - 27, 46, 54)
        tclip = QPainterPath()
        tclip.addRoundedRect(thumb_rect, 8, 8)
        painter.save()
        painter.setClipPath(tclip)
        art_path = game.cover_path or game.icon_path
        pm = get_pixmap_cache().get_or_request(art_path, 46, 54) if art_path else None
        if pm is not None and not pm.isNull():
            tw, th = int(thumb_rect.width()), int(thumb_rect.height())
            img_w, img_h = pm.width(), pm.height()
            if img_w / max(1, img_h) > tw / max(1, th):
                src_w = int(img_h * (tw / max(1, th)))
                src = QRectF((img_w - src_w) / 2.0, 0, src_w, img_h)
            else:
                src_h = int(img_w / max(0.1, tw / max(1, th)))
                src = QRectF(0, max(0, (img_h - src_h) * 0.2), img_w, src_h)
            painter.drawPixmap(thumb_rect, pm, src)
        else:
            c1, c2, _ = deterministic_palette(game.title)
            grad = QLinearGradient(thumb_rect.topLeft(), thumb_rect.bottomRight())
            grad.setColorAt(0.0, QColor(c1))
            grad.setColorAt(1.0, QColor(c2))
            painter.fillRect(thumb_rect, grad)
            painter.setFont(_make_px_font(13, bold=True))
            painter.setPen(QColor("#F1F5F9"))
            painter.drawText(thumb_rect, Qt.AlignCenter, _initials(game.title))
        painter.restore()

        # Right-side action geometry
        play_rect = _play_btn_rect(card)
        fav_rect = _fav_btn_rect(card)
        pt_rect = QRectF(fav_rect.left() - 96, card.top() + 14, 86, card.height() - 28)
        show_rating = card.width() >= 560
        rating_rect = QRectF(pt_rect.left() - 80, card.top(), 72, card.height()) if show_rating else QRectF()

        text_left = thumb_rect.right() + 14
        text_right = (rating_rect.left() - 10) if show_rating else (pt_rect.left() - 10)
        text_w = max(80.0, text_right - text_left)

        # Title
        title_font = _make_px_font(14, bold=True)
        painter.setFont(title_font)
        tfm = QFontMetrics(title_font)
        elided_title = tfm.elidedText(game.title, Qt.ElideRight, int(text_w))
        painter.setPen(QColor(theme["text_primary"]))
        painter.drawText(QRectF(text_left, card.top() + 13, text_w, 22), Qt.AlignLeft | Qt.AlignVCenter, elided_title)

        # Platform badge + folder dots + tags
        pinfo = get_platform_info(game.platform)
        b_font = _make_px_font(11, bold=True)
        painter.setFont(b_font)
        bfm = QFontMetrics(b_font)
        p_label = pinfo["label"]
        pw = bfm.horizontalAdvance(p_label) + 14
        p_rect = QRectF(text_left, card.top() + 39, pw, 19)
        painter.setBrush(QColor(pinfo["bg_tint"]))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(p_rect, 5, 5)
        painter.setPen(QColor(pinfo["color"]))
        painter.drawText(p_rect, Qt.AlignCenter, p_label)

        cur_x = p_rect.right() + 8
        if game.is_pinned and cur_x + 30 < text_right:
            pin_rect = QRectF(cur_x, p_rect.top(), 30, 19)
            painter.setBrush(QColor("#2B2217"))
            painter.setPen(QPen(QColor("#F59E0B"), 1))
            painter.drawRoundedRect(pin_rect, 5, 5)
            painter.setFont(_make_px_font(9, bold=True))
            painter.setPen(QColor("#FBBF24"))
            painter.drawText(pin_rect, Qt.AlignCenter, "PIN")
            cur_x = pin_rect.right() + 7

        for fcol in self._view.folder_colors_for(game.id)[:3]:
            if cur_x + 9 > text_right:
                break
            painter.setBrush(QColor(fcol or theme["accent"]))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QRectF(cur_x, p_rect.center().y() - 4.0, 8.0, 8.0))
            cur_x += 12.0

        meta_parts = list(game.tags[:3])
        sz_txt = format_disk_size(game.install_size_bytes)
        if sz_txt:
            meta_parts.append(sz_txt)
        if meta_parts and cur_x + 24 < text_right:
            tag_font = _make_px_font(11, bold=False)
            painter.setFont(tag_font)
            tag_txt = " • ".join(meta_parts)
            el_tags = QFontMetrics(tag_font).elidedText(tag_txt, Qt.ElideRight, int(text_right - cur_x))
            painter.setPen(QColor(theme["text_muted"]))
            painter.drawText(QRectF(cur_x, p_rect.top(), text_right - cur_x, 19), Qt.AlignLeft | Qt.AlignVCenter, el_tags)

        # Rating
        if show_rating:
            r_txt = ("★" * game.rating + "☆" * (5 - game.rating)) if game.rating else "—"
            painter.setFont(_make_px_font(12, bold=False))
            painter.setPen(QColor("#F59E0B" if game.rating else theme["text_muted"]))
            painter.drawText(rating_rect, Qt.AlignCenter, r_txt)

        # Playtime + last played
        painter.setFont(_make_px_font(12, bold=True))
        painter.setPen(QColor("#34D399" if running else theme["text_primary"]))
        pt_top = f"● {format_elapsed_clock(elapsed)}" if running else format_playtime(game.total_playtime_seconds)
        painter.drawText(QRectF(pt_rect.left(), card.top() + 16, pt_rect.width(), 19), Qt.AlignRight | Qt.AlignVCenter, pt_top)

        painter.setFont(_make_px_font(11, bold=False))
        painter.setPen(QColor(theme["text_muted"]))
        pt_bot = "Đang chơi" if running else format_relative_time(game.last_played_at)
        painter.drawText(QRectF(pt_rect.left(), card.top() + 36, pt_rect.width(), 17), Qt.AlignRight | Qt.AlignVCenter, pt_bot)

        # Favorite star button
        painter.setFont(_make_px_font(16, bold=False))
        painter.setPen(QColor("#F59E0B" if game.is_favorite else theme["text_muted"]))
        painter.drawText(fav_rect, Qt.AlignCenter, "★" if game.is_favorite else "☆")

        # Play / Running button
        btn_bg = QColor(theme["danger"] if running else theme["play"])
        painter.setBrush(btn_bg)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(play_rect, 9, 9)
        painter.setFont(_make_px_font(12, bold=True))
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(play_rect, Qt.AlignCenter, "Đang chạy" if running else "▶ Chơi")

        painter.restore()


class VirtualGameListView(QListView):
    """Virtualized ListMode game view using bounded LRU thumbnails (ultra-low RAM for 500+ games)."""

    game_clicked = pyqtSignal(int)
    launch_requested = pyqtSignal(int)
    favorite_toggled = pyqtSignal(int)
    context_menu_requested = pyqtSignal(int, QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fast_render: bool = False
        self.selected_game_id: Optional[int] = None
        self.hovered_row: int = -1
        self._running: dict[int, int] = {}
        self._folder_colors_map: dict[int, list[str]] = {}
        self._drag_start_pos: Optional[QPoint] = None
        self._drag_game_id: Optional[int] = None

        self.setFrameShape(QFrame.NoFrame)
        self.setViewMode(QListView.ListMode)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(26)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setStyleSheet("QListView { background: transparent; border: none; outline: none; }")
        self.viewport().setStyleSheet("background: transparent;")

        self._model = GameGridModel(self)
        self.setModel(self._model)
        self._delegate = GameListDelegate(self, self)
        self.setItemDelegate(self._delegate)

        self._repaint_timer = QTimer(self)
        self._repaint_timer.setSingleShot(True)
        self._repaint_timer.setInterval(16)
        self._repaint_timer.timeout.connect(self.viewport().update)
        get_pixmap_cache().image_ready.connect(self._schedule_repaint)

    def _schedule_repaint(self, _path: str = "") -> None:
        if self.isVisible() and not self._repaint_timer.isActive():
            self._repaint_timer.start()

    def _update_row(self, row: int) -> None:
        if 0 <= row < self._model.rowCount():
            rect = self.visualRect(self._model.index(row, 0))
            if rect.isValid():
                self.viewport().update(rect)

    def set_games(self, games: list[Game], running_map: Optional[dict[int, int]] = None) -> None:
        if running_map is not None:
            self._running = dict(running_map)
        self.hovered_row = -1
        self._model.set_games(games)
        self.viewport().update()

    def set_selected_id(self, game_id: Optional[int]) -> None:
        old_id = self.selected_game_id
        if old_id == game_id:
            return
        self.selected_game_id = game_id
        if old_id is not None:
            self._update_row(self._model.row_for_id(old_id))
        if game_id is not None:
            self._update_row(self._model.row_for_id(game_id))

    def set_running_state(self, game_id: int, running: bool, elapsed_seconds: int = 0) -> None:
        if running:
            self._running[game_id] = elapsed_seconds
        else:
            self._running.pop(game_id, None)
        row = self._model.row_for_id(game_id)
        if row >= 0:
            self.viewport().update(self.visualRect(self._model.index(row, 0)))

    def running_info(self, game_id: Optional[int]) -> tuple[bool, int]:
        if game_id is None or game_id not in self._running:
            return False, 0
        return True, self._running[game_id]

    def set_folder_colors_map(self, mapping: dict[int, list[str]]) -> None:
        self._folder_colors_map = {int(k): list(v) for k, v in (mapping or {}).items()}
        self.viewport().update()

    def folder_colors_for(self, game_id: Optional[int]) -> list[str]:
        if game_id is None:
            return []
        return self._folder_colors_map.get(game_id, [])

    def update_game(self, game: Game) -> None:
        self._model.update_game(game)

    def refresh_theme(self) -> None:
        self.viewport().update()

    def set_fast_render(self, enabled: bool) -> None:
        self.fast_render = bool(enabled)
        self.viewport().update()

    def row_count(self) -> int:
        return self._model.rowCount()

    def mouseMoveEvent(self, event):
        if (
            self._drag_game_id is not None
            and self._drag_start_pos is not None
            and (event.buttons() & Qt.LeftButton)
            and (event.pos() - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            row = self._model.row_for_id(self._drag_game_id)
            game = self._model.game_at(row) if row >= 0 else None
            gid = self._drag_game_id
            self._drag_game_id = None
            self._drag_start_pos = None
            if game is not None:
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(GAME_DRAG_MIME, str(gid).encode("utf-8"))
                drag.setMimeData(mime)
                pm = make_game_drag_pixmap(game.title)
                drag.setPixmap(pm)
                drag.setHotSpot(QPoint(16, pm.height() // 2))
                drag.exec_(Qt.CopyAction)
                return

        idx = self.indexAt(event.pos())
        new_row = idx.row() if idx.isValid() and _card_rect(self.visualRect(idx)).contains(event.pos()) else -1
        if new_row != self.hovered_row:
            old_row = self.hovered_row
            self.hovered_row = new_row
            self.viewport().setCursor(
                QCursor(Qt.PointingHandCursor if new_row >= 0 else Qt.ArrowCursor)
            )
            self._update_row(old_row)
            self._update_row(new_row)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_game_id = None
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        if self.hovered_row != -1:
            old_row = self.hovered_row
            self.hovered_row = -1
            self._update_row(old_row)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            idx = self.indexAt(event.pos())
            if idx.isValid():
                game = self._model.game_at(idx.row())
                card = _card_rect(self.visualRect(idx))
                if game and game.id is not None and card.contains(event.pos()):
                    if _fav_btn_rect(card).contains(event.pos()):
                        self.favorite_toggled.emit(game.id)
                        return
                    if _play_btn_rect(card).contains(event.pos()):
                        self.launch_requested.emit(game.id)
                        return
                    self._drag_start_pos = event.pos()
                    self._drag_game_id = game.id
                    old_sel = self.selected_game_id
                    self.selected_game_id = game.id
                    self.game_clicked.emit(game.id)
                    if old_sel is not None and old_sel != game.id:
                        self._update_row(self._model.row_for_id(old_sel))
                    self._update_row(idx.row())
                    return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            idx = self.indexAt(event.pos())
            if idx.isValid():
                game = self._model.game_at(idx.row())
                if game and game.id is not None and _card_rect(self.visualRect(idx)).contains(event.pos()):
                    self.launch_requested.emit(game.id)
                    return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        idx = self.indexAt(event.pos())
        if idx.isValid():
            game = self._model.game_at(idx.row())
            if game and game.id is not None:
                self.context_menu_requested.emit(game.id, event.globalPos())
                return
        super().contextMenuEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.selected_game_id is not None:
                self.launch_requested.emit(self.selected_game_id)
                return
            idx = self.currentIndex()
            if idx.isValid():
                g = self._model.game_at(idx.row())
                if g and g.id is not None:
                    self.launch_requested.emit(g.id)
                    return
        super().keyPressEvent(event)
