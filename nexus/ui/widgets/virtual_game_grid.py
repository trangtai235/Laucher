from typing import Optional

from PyQt5.QtCore import (
    QAbstractListModel,
    QMimeData,
    QModelIndex,
    QPoint,
    QRectF,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt5.QtGui import QCursor, QDrag, QKeyEvent
from PyQt5.QtWidgets import QAbstractItemView, QApplication, QFrame, QListView, QStyledItemDelegate

from ...config import CARD_SIZES
from ...models import Game
from ...pixmap_cache import get_pixmap_cache
from .game_card import (
    GAME_DRAG_MIME,
    card_fav_rect,
    card_hover_play_rect,
    card_quick_play_rect,
    make_game_drag_pixmap,
    paint_game_card_to_painter,
    should_skip_generic_riot_icon,
)

_CELL_PAD_X = 8
_CELL_PAD_Y = 9


class GameGridModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._games: list[Game] = []
        self._row_by_id: dict[int, int] = {}

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._games)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._games)):
            return None
        g = self._games[index.row()]
        if role == Qt.DisplayRole:
            return g.title
        if role == Qt.ToolTipRole:
            return f"{g.title}\nNhấn đúp hoặc bấm nút ▶ để chơi ngay"
        if role == Qt.UserRole:
            return g
        return None

    def set_games(self, games: list[Game]) -> None:
        self.beginResetModel()
        self._games = list(games)
        self._row_by_id = {g.id: i for i, g in enumerate(self._games) if g.id is not None}
        self.endResetModel()

    def game_at(self, row: int) -> Optional[Game]:
        if 0 <= row < len(self._games):
            return self._games[row]
        return None

    def row_for_id(self, game_id: int) -> int:
        return self._row_by_id.get(game_id, -1)

    def update_game(self, game: Game) -> None:
        if game.id is None:
            return
        row = self._row_by_id.get(game.id, -1)
        if row >= 0:
            self._games[row] = game
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx)


class GameCardDelegate(QStyledItemDelegate):
    def __init__(self, view: "VirtualGameGridView", parent=None):
        super().__init__(parent)
        self._view = view

    def sizeHint(self, option, index) -> QSize:
        w, h = CARD_SIZES.get(self._view.card_size, CARD_SIZES["medium"])
        return QSize(w + _CELL_PAD_X * 2, h + _CELL_PAD_Y * 2)

    def paint(self, painter, option, index) -> None:
        game = index.data(Qt.UserRole)
        if not isinstance(game, Game):
            return
        size_key = self._view.card_size
        cw, ch = CARD_SIZES.get(size_key, CARD_SIZES["medium"])
        r = option.rect
        card_rect = QRectF(
            r.left() + (r.width() - cw) / 2,
            r.top() + (r.height() - ch) / 2,
            cw,
            ch,
        )

        cache = get_pixmap_cache()
        cover_pm = cache.get_or_request(game.cover_path, cw, ch) if game.cover_path else None
        icon_pm = None
        if cover_pm is None and game.icon_path and not should_skip_generic_riot_icon(game):
            icon_pm = cache.get_or_request(game.icon_path, 72, 72)

        selected = game.id is not None and game.id == self._view.selected_game_id
        hovered = index.row() == self._view.hovered_row
        running, elapsed = self._view.running_info(game.id)

        paint_game_card_to_painter(
            painter,
            card_rect,
            game,
            size_key=size_key,
            selected=selected,
            hovered=hovered,
            running=running,
            elapsed_seconds=elapsed,
            cover_pm=cover_pm,
            icon_pm=icon_pm,
            folder_colors=self._view.folder_colors_for(game.id),
            multi_checked=(game.id is not None and game.id in self._view.multi_selected_ids),
            fast_render=self._view.fast_render,
        )


class VirtualGameGridView(QListView):
    """Virtualized IconMode grid capable of smoothly rendering 500+ games with LRU cached art."""

    game_clicked = pyqtSignal(int)
    launch_requested = pyqtSignal(int)
    favorite_toggled = pyqtSignal(int)
    context_menu_requested = pyqtSignal(int, QPoint)
    multi_selection_changed = pyqtSignal(list)

    def __init__(self, card_size: str = "medium", parent=None):
        super().__init__(parent)
        self.card_size = card_size if card_size in CARD_SIZES else "medium"
        self.fast_render: bool = False
        self.selected_game_id: Optional[int] = None
        self.multi_selected_ids: set[int] = set()
        self.multi_select_mode: bool = False
        self._last_clicked_row: int = -1
        self.hovered_row: int = -1
        self._running: dict[int, int] = {}
        self._folder_colors_map: dict[int, list[str]] = {}
        self._drag_start_pos: Optional[QPoint] = None
        self._drag_game_id: Optional[int] = None

        self.setFrameShape(QFrame.NoFrame)
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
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
        self._delegate = GameCardDelegate(self, self)
        self.setItemDelegate(self._delegate)
        self._sync_grid_size()

        # Coalesce async thumbnail decode notifications (max ~60 FPS repaint)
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

    def _sync_grid_size(self) -> None:
        cw, ch = CARD_SIZES.get(self.card_size, CARD_SIZES["medium"])
        self.setGridSize(QSize(cw + _CELL_PAD_X * 2, ch + _CELL_PAD_Y * 2))
        self.doItemsLayout()

    def _card_rect_for_index(self, idx: QModelIndex) -> QRectF:
        cw, ch = CARD_SIZES.get(self.card_size, CARD_SIZES["medium"])
        vr = self.visualRect(idx)
        return QRectF(
            vr.left() + (vr.width() - cw) / 2,
            vr.top() + (vr.height() - ch) / 2,
            cw,
            ch,
        )

    def set_games(self, games: list[Game], running_map: Optional[dict[int, int]] = None) -> None:
        if running_map is not None:
            self._running = dict(running_map)
        self.hovered_row = -1
        self._model.set_games(games)
        self.viewport().update()

    def set_card_size(self, size_key: str) -> None:
        self.card_size = size_key if size_key in CARD_SIZES else "medium"
        self._sync_grid_size()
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

    def set_multi_select_mode(self, enabled: bool) -> None:
        self.multi_select_mode = bool(enabled)
        if not self.multi_select_mode:
            self.clear_multi_selection()
        else:
            self.viewport().update()

    def select_all_visible(self) -> None:
        self.multi_selected_ids = {
            g.id for g in self._model._games if g.id is not None
        }
        self.viewport().update()
        self.multi_selection_changed.emit(sorted(self.multi_selected_ids))

    def clear_multi_selection(self) -> None:
        if self.multi_selected_ids:
            self.multi_selected_ids.clear()
            self.viewport().update()
        self.multi_selection_changed.emit([])

    def toggle_multi_select(self, game_id: int) -> None:
        if game_id in self.multi_selected_ids:
            self.multi_selected_ids.discard(game_id)
        else:
            self.multi_selected_ids.add(game_id)
        self.viewport().update()
        self.multi_selection_changed.emit(sorted(self.multi_selected_ids))

    def update_game(self, game: Game) -> None:
        self._model.update_game(game)

    def refresh_theme(self) -> None:
        self.viewport().update()

    def set_fast_render(self, enabled: bool) -> None:
        self.fast_render = bool(enabled)
        self.viewport().update()

    def row_count(self) -> int:
        return self._model.rowCount()

    def move_selection_by(self, dx: int, dy: int) -> Optional[int]:
        count = self._model.rowCount()
        if count <= 0:
            return None
        cur_row = self._model.row_for_id(self.selected_game_id) if self.selected_game_id is not None else -1
        if cur_row < 0:
            new_row = 0
        else:
            cw, _ = CARD_SIZES.get(self.card_size, CARD_SIZES["medium"])
            cell_w = max(1, cw + _CELL_PAD_X * 2)
            cols = max(1, self.viewport().width() // cell_w)
            new_row = cur_row + dx + dy * cols
            new_row = max(0, min(count - 1, new_row))
        g = self._model.game_at(new_row)
        if g and g.id is not None:
            self.selected_game_id = g.id
            idx = self._model.index(new_row, 0)
            self.setCurrentIndex(idx)
            self.scrollTo(idx)
            self.viewport().update()
            self.game_clicked.emit(g.id)
            return g.id
        return None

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
        new_row = idx.row() if idx.isValid() and self._card_rect_for_index(idx).contains(event.pos()) else -1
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
                crect = self._card_rect_for_index(idx)
                if game and game.id is not None and crect.contains(event.pos()):
                    if card_fav_rect(crect).contains(event.pos()):
                        self.favorite_toggled.emit(game.id)
                        return
                    if card_quick_play_rect(crect).contains(event.pos()):
                        self.launch_requested.emit(game.id)
                        return
                    if idx.row() == self.hovered_row and card_hover_play_rect(crect).contains(event.pos()):
                        self.launch_requested.emit(game.id)
                        return
                    mods = event.modifiers()
                    if (mods & Qt.ShiftModifier) and self._last_clicked_row >= 0:
                        lo, hi = sorted((self._last_clicked_row, idx.row()))
                        for r_i in range(lo, hi + 1):
                            gg = self._model.game_at(r_i)
                            if gg and gg.id is not None:
                                self.multi_selected_ids.add(gg.id)
                        self._last_clicked_row = idx.row()
                        self.viewport().update()
                        self.multi_selection_changed.emit(sorted(self.multi_selected_ids))
                        return
                    if (mods & Qt.ControlModifier) or self.multi_select_mode:
                        self._last_clicked_row = idx.row()
                        self.toggle_multi_select(game.id)
                        return
                    if self.multi_selected_ids:
                        self.clear_multi_selection()
                    self._last_clicked_row = idx.row()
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
                if game and game.id is not None and self._card_rect_for_index(idx).contains(event.pos()):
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
