from typing import Optional

from PyQt5.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from ...config import LAUNCHER_CATEGORIES, get_platform_info
from ...models import Game, GameFolder, GameLauncherApp
from ...pixmap_cache import get_pixmap_cache
from ...utils import format_playtime, normalize_search_text
from ..theme import get_current_theme


def filter_palette_items(
    games: list[Game],
    launchers: list[GameLauncherApp],
    query: str,
    scope: str = "all",
    limit: int = 12,
    folders: Optional[list[GameFolder]] = None,
    folder_games_map: Optional[dict[int, set[int]]] = None,
) -> list[tuple[str, object]]:
    q_norm = normalize_search_text(query)
    items: list[tuple[str, object]] = []
    folder_list = list(folders or [])
    fg_map = folder_games_map or {}

    game_folder_names: dict[int, list[str]] = {}
    if folder_list and fg_map:
        fname_by_id = {f.id: f.name for f in folder_list if f.id is not None}
        for fid, gids in fg_map.items():
            fname = fname_by_id.get(fid)
            if not fname:
                continue
            for gid in gids:
                game_folder_names.setdefault(int(gid), []).append(fname)

    if scope in ("all", "games"):
        visible = [g for g in games if not g.is_hidden]
        visible.sort(key=lambda g: (g.last_played_at or "", g.play_count, g.title.lower()), reverse=True)
        for g in visible:
            if not q_norm:
                items.append(("game", g))
            else:
                fnames = " ".join(game_folder_names.get(g.id, [])) if g.id is not None else ""
                blob = normalize_search_text(f"{g.title} {' '.join(g.tags)} {g.platform} {fnames}")
                if q_norm in blob:
                    items.append(("game", g))

    if scope in ("all", "folders") and folder_list:
        for f in folder_list:
            if not q_norm:
                items.append(("folder", f))
            else:
                blob = normalize_search_text(f"{f.name} {f.description}")
                if q_norm in blob:
                    items.append(("folder", f))

    if scope in ("all", "launchers"):
        for l in launchers:
            if not q_norm:
                items.append(("launcher", l))
            else:
                cat_lbl = LAUNCHER_CATEGORIES.get(l.category, "")
                blob = normalize_search_text(f"{l.name} {cat_lbl} {l.category}")
                if q_norm in blob:
                    items.append(("launcher", l))

    return items[:limit]


def _make_icon_pm(path: str, label: str, accent: str) -> QIcon:
    pm = get_pixmap_cache().get_sync(path, 36, 36) if path else None
    if pm is not None:
        return QIcon(pm.scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    out = QPixmap(30, 30)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    rp = QPainterPath()
    rp.addRoundedRect(0, 0, 30, 30, 8, 8)
    p.fillPath(rp, QColor(accent or "#38BDF8"))
    p.setPen(QColor("#090B14"))
    p.setFont(QFont("Segoe UI", 12, QFont.Bold))
    p.drawText(out.rect(), Qt.AlignCenter, (label or "N")[:1].upper())
    p.end()
    return QIcon(out)


def _make_folder_dot_icon(color_hex: str) -> QIcon:
    out = QPixmap(30, 30)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    c = QColor(color_hex or "#38BDF8")
    bg = QColor(c.red(), c.green(), c.blue(), 46)
    p.setBrush(bg)
    p.setPen(c)
    p.drawRoundedRect(2, 2, 26, 26, 8, 8)
    p.setBrush(c)
    p.setPen(Qt.NoPen)
    p.drawEllipse(10, 10, 10, 10)
    p.end()
    return QIcon(out)


class QuickLaunchPalette(QDialog):
    launch_game_requested = pyqtSignal(int)
    launch_launcher_requested = pyqtSignal(int)
    open_folder_requested = pyqtSignal(int)
    open_main_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._games: list[Game] = []
        self._launchers: list[GameLauncherApp] = []
        self._folders: list[GameFolder] = []
        self._folder_games_map: dict[int, set[int]] = {}
        self._scope = "all"
        self._results: list[tuple[str, object]] = []

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(600, 420)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        self._shell = QFrame()
        self._shell.setObjectName("PaletteShell")
        shell_layout = QVBoxLayout(self._shell)
        shell_layout.setContentsMargins(14, 12, 14, 12)
        shell_layout.setSpacing(10)

        # Search input row
        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Tìm nhanh game, thư mục hoặc Launcher... (↑↓ • Enter • Esc)")
        self._search.setFixedHeight(40)
        self._search.textChanged.connect(self._refresh_results)
        self._search.installEventFilter(self)
        top_row.addWidget(self._search, 1)

        btn_open_main = QPushButton("Mở Nexus")
        btn_open_main.setObjectName("SecondaryButton")
        btn_open_main.setFixedHeight(40)
        btn_open_main.setCursor(Qt.PointingHandCursor)
        btn_open_main.clicked.connect(self._on_open_main)
        top_row.addWidget(btn_open_main)
        shell_layout.addLayout(top_row)

        # Scope pills
        pill_row = QHBoxLayout()
        pill_row.setSpacing(6)
        self._scope_group = QButtonGroup(self)
        self._scope_group.setExclusive(True)
        self._scope_btns: dict[str, QPushButton] = {}
        for skey, slbl in (("all", "Tất cả"), ("games", "Game"), ("folders", "Thư mục"), ("launchers", "Launcher")):
            b = QPushButton(slbl)
            b.setObjectName("ChipButton")
            b.setCheckable(True)
            b.setChecked(skey == "all")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda checked=False, k=skey: self._set_scope(k))
            self._scope_group.addButton(b)
            pill_row.addWidget(b)
            self._scope_btns[skey] = b
        pill_row.addStretch()
        self._hint_lbl = QLabel("Tab đổi mục • Enter khởi chạy")
        self._hint_lbl.setStyleSheet("font-size: 11px; color: #7A88A8;")
        pill_row.addWidget(self._hint_lbl)
        shell_layout.addLayout(pill_row)

        # Results list
        self._list = QListWidget()
        self._list.setIconSize(QSize(30, 30))
        self._list.itemDoubleClicked.connect(lambda _: self._activate_current())
        shell_layout.addWidget(self._list, 1)

        outer.addWidget(self._shell)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        theme = get_current_theme()
        self._shell.setStyleSheet(
            f"#PaletteShell {{ background-color: {theme['sidebar']}; border: 1.5px solid {theme['accent']}; border-radius: 16px; }}"
        )
        self._hint_lbl.setStyleSheet(f"font-size: 11px; color: {theme['text_muted']}; background: transparent; border: none;")
        self._list.setStyleSheet(
            f"QListWidget {{ background-color: {theme['bg']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 4px; outline: none; }}"
            f"QListWidget::item {{ padding: 8px 10px; border-radius: 8px; color: {theme['text_primary']}; }}"
            f"QListWidget::item:selected {{ background-color: {theme['nav_active_bg']}; color: {theme['accent']}; }}"
        )

    def _set_scope(self, scope: str) -> None:
        self._scope = scope
        if scope in self._scope_btns:
            self._scope_btns[scope].setChecked(True)
        self._refresh_results()

    def _cycle_scope(self) -> None:
        order = ("all", "games", "folders", "launchers")
        idx = (order.index(self._scope) + 1) % len(order)
        self._set_scope(order[idx])

    def popup(
        self,
        games: list[Game],
        launchers: list[GameLauncherApp],
        folders: Optional[list[GameFolder]] = None,
        folder_games_map: Optional[dict[int, set[int]]] = None,
    ) -> None:
        self._games = list(games)
        self._launchers = list(launchers)
        self._folders = list(folders or [])
        self._folder_games_map = dict(folder_games_map or {})
        self.refresh_theme()
        self._search.blockSignals(True)
        self._search.clear()
        self._search.blockSignals(False)
        self._refresh_results()

        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.center().x() - self.width() // 2, geo.top() + int(geo.height() * 0.20))

        self.show()
        self.raise_()
        self.activateWindow()
        self._search.setFocus()

    def _refresh_results(self) -> None:
        self._results = filter_palette_items(
            self._games,
            self._launchers,
            self._search.text(),
            self._scope,
            limit=14,
            folders=self._folders,
            folder_games_map=self._folder_games_map,
        )
        self._list.clear()
        if not self._results:
            empty = QListWidgetItem("Không tìm thấy game, thư mục hoặc launcher phù hợp.")
            empty.setFlags(Qt.NoItemFlags)
            self._list.addItem(empty)
            return

        visible_ids = {g.id for g in self._games if not g.is_hidden and g.id is not None}
        for kind, obj in self._results:
            if kind == "game":
                g: Game = obj  # type: ignore[assignment]
                pinfo = get_platform_info(g.platform)
                sub = f"{pinfo['label']}  •  {format_playtime(g.total_playtime_seconds)}"
                icon = _make_icon_pm(g.cover_path or g.icon_path, g.title, pinfo["color"])
                item = QListWidgetItem(icon, f"{g.title}    —    {sub}")
            elif kind == "folder":
                f: GameFolder = obj  # type: ignore[assignment]
                cnt = len(self._folder_games_map.get(f.id, set()) & visible_ids) if f.id is not None else 0
                sub = f"Thư mục  •  {cnt} trò chơi"
                icon = _make_folder_dot_icon(f.color)
                item = QListWidgetItem(icon, f"{f.name}    —    {sub}")
            else:
                l: GameLauncherApp = obj  # type: ignore[assignment]
                cat = LAUNCHER_CATEGORIES.get(l.category, "Launcher")
                sub = f"Launcher • {cat}"
                icon = _make_icon_pm(l.icon_path, l.name, l.accent_color)
                item = QListWidgetItem(icon, f"{l.name}    —    {sub}")
            self._list.addItem(item)
        self._list.setCurrentRow(0)

    def _activate_current(self) -> None:
        row = self._list.currentRow()
        if not (0 <= row < len(self._results)):
            return
        kind, obj = self._results[row]
        self.hide()
        if kind == "game" and getattr(obj, "id", None) is not None:
            self.launch_game_requested.emit(obj.id)
        elif kind == "folder" and getattr(obj, "id", None) is not None:
            self.open_folder_requested.emit(obj.id)
        elif kind == "launcher" and getattr(obj, "id", None) is not None:
            self.launch_launcher_requested.emit(obj.id)

    def _on_open_main(self) -> None:
        self.hide()
        self.open_main_requested.emit()

    def eventFilter(self, obj, event):
        if obj is self._search and event.type() == QEvent.KeyPress:
            key = event.key()
            if key == Qt.Key_Down:
                row = self._list.currentRow()
                if self._list.count() > 0:
                    self._list.setCurrentRow(min(self._list.count() - 1, row + 1))
                return True
            if key == Qt.Key_Up:
                row = self._list.currentRow()
                if self._list.count() > 0:
                    self._list.setCurrentRow(max(0, row - 1))
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._activate_current()
                return True
            if key == Qt.Key_Tab:
                self._cycle_scope()
                return True
            if key == Qt.Key_Escape:
                self.hide()
                return True
        return super().eventFilter(obj, event)
