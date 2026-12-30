from typing import Optional

from PyQt5.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...config import FOLDER_COLORS, get_platform_info
from ...database import GameDatabase
from ...models import Game, GameFolder
from ...utils import normalize_search_text
from ..theme import get_current_theme, get_ui_glyph_url


def make_color_dot_icon(hex_color: str, size: int = 12) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(hex_color))
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(pm)


class _ColorPickerRow(QWidget):
    color_selected = pyqtSignal(str)

    def __init__(self, initial_color: str = "#38BDF8", parent=None):
        super().__init__(parent)
        self._color = initial_color or FOLDER_COLORS[0][0]
        self._buttons: dict[str, QPushButton] = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)
        for hex_c, label in FOLDER_COLORS:
            btn = QPushButton()
            btn.setFixedSize(26, 26)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(label)
            btn.clicked.connect(lambda checked=False, c=hex_c: self.set_color(c, emit_sig=True))
            self._buttons[hex_c.lower()] = btn
            lay.addWidget(btn)
        lay.addStretch()
        self._refresh_styles()

    def color(self) -> str:
        return self._color

    def set_color(self, hex_color: str, emit_sig: bool = False) -> None:
        self._color = hex_color or FOLDER_COLORS[0][0]
        self._refresh_styles()
        if emit_sig:
            self.color_selected.emit(self._color)

    def _refresh_styles(self) -> None:
        cur = self._color.lower()
        for hex_low, btn in self._buttons.items():
            if hex_low == cur:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {hex_low}; border: 2.5px solid #F8FAFC; border-radius: 13px; padding: 0px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {hex_low}; border: 1.5px solid rgba(255,255,255,0.18); border-radius: 13px; padding: 0px; }}"
                    f"QPushButton:hover {{ border: 2px solid #CBD5E1; }}"
                )


class _GameChecklistPanel(QWidget):
    selection_changed = pyqtSignal(int, int)  # selected_count, total_count

    def __init__(self, parent=None):
        super().__init__(parent)
        self._games: list[Game] = []
        self._selected_ids: set[int] = set()
        self._updating = False
        self._last_changed_item: Optional[QListWidgetItem] = None
        theme = get_current_theme()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        self._count_lbl = QLabel("Trò chơi trong thư mục (đã chọn 0/0)")
        self._count_lbl.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {theme['text_secondary']};")
        hdr.addWidget(self._count_lbl)
        hdr.addStretch()

        btn_all = QPushButton("Chọn tất cả")
        btn_all.setObjectName("ChipButton")
        btn_all.setCursor(Qt.PointingHandCursor)
        btn_all.clicked.connect(lambda: self._bulk_check(True))
        btn_none = QPushButton("Bỏ chọn hết")
        btn_none.setObjectName("ChipButton")
        btn_none.setCursor(Qt.PointingHandCursor)
        btn_none.clicked.connect(lambda: self._bulk_check(False))
        hdr.addWidget(btn_all)
        hdr.addWidget(btn_none)
        lay.addLayout(hdr)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Tìm nhanh trò chơi theo tên hoặc nền tảng...")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._render_list)
        lay.addWidget(self._search)

        self._list = QListWidget()
        self._list.setSpacing(2)
        check_key = "check_dark" if theme.get("accent_fg") == "#06111F" else "check_light"
        check_url = get_ui_glyph_url(check_key)
        self._list.setStyleSheet(
            f"QListWidget {{ background-color: {theme['bg']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 4px; }}"
            f"QListWidget::item {{ border-radius: 7px; padding: 6px 8px; }}"
            f"QListWidget::item:hover {{ background-color: {theme['card']}; }}"
            f"QListWidget::item:selected {{ background-color: {theme['nav_active_bg']}; color: {theme['text_primary']}; }}"
            f"QListWidget::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1.5px solid {theme['border_strong']}; background-color: {theme['surface']}; }}"
            f"QListWidget::indicator:hover {{ border-color: {theme['accent']}; }}"
            f"QListWidget::indicator:checked {{ background-color: {theme['accent']}; border-color: {theme['accent']}; image: url(\"{check_url}\"); }}"
        )
        self._list.itemChanged.connect(self._on_item_changed)
        self._list.itemClicked.connect(self._on_item_clicked)
        lay.addWidget(self._list, 1)

    def set_data(self, games: list[Game], selected_ids: set[int]) -> None:
        self._games = sorted(games, key=lambda g: normalize_search_text(g.title))
        self._selected_ids = {int(gid) for gid in selected_ids if gid is not None}
        self._render_list()

    def selected_game_ids(self) -> list[int]:
        return sorted(self._selected_ids)

    def set_filter_text(self, text: str) -> None:
        self._search.setText(text)

    def _render_list(self) -> None:
        q_norm = normalize_search_text(self._search.text())
        self._updating = True
        self._list.clear()
        for g in self._games:
            if g.id is None:
                continue
            pinfo = get_platform_info(g.platform)
            haystack = normalize_search_text(f"{g.title} {pinfo['label']} {' '.join(g.tags)}")
            if q_norm and q_norm not in haystack:
                continue
            hidden_tag = " • Đã ẩn" if g.is_hidden else ""
            item = QListWidgetItem(f"{g.title}   —   {pinfo['label']}{hidden_tag}")
            item.setData(Qt.UserRole, g.id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if g.id in self._selected_ids else Qt.Unchecked)
            self._list.addItem(item)
        self._updating = False
        self._update_counter()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        self._last_changed_item = item
        QTimer.singleShot(0, self._clear_last_changed)
        gid = item.data(Qt.UserRole)
        if gid is None:
            return
        if item.checkState() == Qt.Checked:
            self._selected_ids.add(int(gid))
        else:
            self._selected_ids.discard(int(gid))
        self._update_counter()

    def _clear_last_changed(self) -> None:
        self._last_changed_item = None

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        if self._last_changed_item is item:
            self._last_changed_item = None
            return
        # Allow clicking anywhere on the row label to toggle smoothly
        self._updating = True
        new_state = Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked
        item.setCheckState(new_state)
        gid = item.data(Qt.UserRole)
        if gid is not None:
            if new_state == Qt.Checked:
                self._selected_ids.add(int(gid))
            else:
                self._selected_ids.discard(int(gid))
        self._updating = False
        self._update_counter()

    def _bulk_check(self, check: bool) -> None:
        self._updating = True
        for i in range(self._list.count()):
            item = self._list.item(i)
            gid = item.data(Qt.UserRole)
            if gid is None:
                continue
            item.setCheckState(Qt.Checked if check else Qt.Unchecked)
            if check:
                self._selected_ids.add(int(gid))
            else:
                self._selected_ids.discard(int(gid))
        self._updating = False
        self._update_counter()

    def _update_counter(self) -> None:
        total = len([g for g in self._games if g.id is not None])
        selected = len(self._selected_ids & {g.id for g in self._games if g.id is not None})
        self._count_lbl.setText(f"Trò chơi trong thư mục (đã chọn {selected}/{total})")
        self.selection_changed.emit(selected, total)


class FolderEditorDialog(QDialog):
    def __init__(
        self,
        all_games: list[Game],
        folder: Optional[GameFolder] = None,
        selected_game_ids: Optional[set[int]] = None,
        existing_names: Optional[set[str]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._source_folder = folder
        self._existing_names = {n.strip().lower() for n in (existing_names or set()) if n.strip()}
        if folder is not None:
            self._existing_names.discard(folder.name.strip().lower())
        self.result_folder: Optional[GameFolder] = None
        self.result_game_ids: list[int] = []

        self.setWindowTitle("Chỉnh sửa thư mục game" if folder else "Tạo thư mục game mới")
        self.resize(640, 640)
        self.setMinimumSize(520, 500)
        theme = get_current_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        hdr = QLabel("Chỉnh sửa thư mục" if folder else "Tạo thư mục game mới")
        hdr.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {theme['text_primary']};")
        root.addWidget(hdr)

        # Info card
        info_card = QFrame()
        info_card.setObjectName("MonitorCard")
        il = QVBoxLayout(info_card)
        il.setContentsMargins(16, 12, 16, 12)
        il.setSpacing(6)

        name_lbl = QLabel("TÊN THƯ MỤC *")
        name_lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        il.addWidget(name_lbl)
        self._name_edit = QLineEdit(folder.name if folder else "")
        self._name_edit.setPlaceholderText("Ví dụ: GTA & Roleplay, Riot Games, Game Offline...")
        il.addWidget(self._name_edit)

        desc_lbl = QLabel("MÔ TẢ NGẮN (TÙY CHỌN)")
        desc_lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        il.addWidget(desc_lbl)
        self._desc_edit = QLineEdit(folder.description if folder else "")
        self._desc_edit.setPlaceholderText("Ví dụ: Các game hay chơi cùng bạn bè cuối tuần")
        il.addWidget(self._desc_edit)

        color_lbl = QLabel("MÀU NHẬN DIỆN")
        color_lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        il.addWidget(color_lbl)
        self._color_picker = _ColorPickerRow(folder.color if folder else FOLDER_COLORS[0][0])
        il.addWidget(self._color_picker)
        root.addWidget(info_card)

        # Games card
        games_card = QFrame()
        games_card.setObjectName("MonitorCard")
        gl = QVBoxLayout(games_card)
        gl.setContentsMargins(16, 13, 16, 13)
        self._checklist = _GameChecklistPanel()
        self._checklist.set_data(all_games, set(selected_game_ids or set()))
        gl.addWidget(self._checklist)
        root.addWidget(games_card, 1)

        # Footer buttons
        footer = QHBoxLayout()
        footer.addStretch()
        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Lưu thư mục" if folder else "+ Tạo thư mục")
        btn_save.setObjectName("PlayButton")
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_save.clicked.connect(self._on_save)
        footer.addWidget(btn_cancel)
        footer.addWidget(btn_save)
        root.addLayout(footer)

    def _on_save(self) -> None:
        name = self._name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Thiếu tên thư mục", "Vui lòng nhập tên thư mục.")
            self._name_edit.setFocus()
            return
        if name.lower() in self._existing_names:
            QMessageBox.warning(self, "Trùng tên thư mục", f"Thư mục '{name}' đã tồn tại. Vui lòng chọn tên khác.")
            self._name_edit.setFocus()
            return

        if self._source_folder is not None:
            f = self._source_folder
            f.name = name
            f.color = self._color_picker.color()
            f.description = self._desc_edit.text().strip()
            self.result_folder = f
        else:
            self.result_folder = GameFolder(
                name=name,
                color=self._color_picker.color(),
                description=self._desc_edit.text().strip(),
            )
        self.result_game_ids = self._checklist.selected_game_ids()
        self.accept()


class FolderManagerDialog(QDialog):
    folders_changed = pyqtSignal()

    def __init__(self, db: GameDatabase, initial_folder_id: Optional[int] = None, parent=None):
        super().__init__(parent)
        self.db = db
        self._folders: list[GameFolder] = []
        self._all_games: list[Game] = self.db.list_games(include_hidden=True)
        self._current_folder_id: Optional[int] = initial_folder_id
        self._loading_list = False

        self.setWindowTitle("Quản lý Thư mục game — Nexus Game Launcher")
        self.resize(840, 580)
        self.setMinimumSize(720, 490)
        theme = get_current_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        top = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        hdr = QLabel("Quản lý Thư mục trò chơi")
        hdr.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {theme['text_primary']};")
        sub = QLabel("Tạo nhóm thư mục riêng, đổi màu nhận diện và thêm / bớt game nhanh chóng (xóa thư mục không xóa game gốc).")
        sub.setStyleSheet(f"font-size: 12px; color: {theme['text_secondary']};")
        title_col.addWidget(hdr)
        title_col.addWidget(sub)
        top.addLayout(title_col, 1)
        root.addLayout(top)

        # Two-column workspace
        body = QHBoxLayout()
        body.setSpacing(14)

        # Left column: folders list
        left_card = QFrame()
        left_card.setObjectName("MonitorCard")
        left_card.setFixedWidth(268)
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(14, 14, 14, 14)
        ll.setSpacing(10)

        lhdr = QHBoxLayout()
        llbl = QLabel("THƯ MỤC CỦA BẠN")
        llbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        lhdr.addWidget(llbl)
        lhdr.addStretch()
        btn_new = QPushButton("+ Tạo mới")
        btn_new.setObjectName("AccentButton")
        btn_new.setStyleSheet("padding: 5px 10px; font-size: 12px; font-weight: 700;")
        btn_new.setCursor(Qt.PointingHandCursor)
        btn_new.clicked.connect(self._create_folder)
        lhdr.addWidget(btn_new)
        ll.addLayout(lhdr)

        self._folder_list = QListWidget()
        self._folder_list.setIconSize(QSize(12, 12))
        self._folder_list.setSpacing(3)
        self._folder_list.setStyleSheet(
            f"QListWidget {{ background-color: {theme['bg']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 4px; }}"
            f"QListWidget::item {{ border-radius: 8px; padding: 8px 10px; }}"
            f"QListWidget::item:hover {{ background-color: {theme['card']}; }}"
            f"QListWidget::item:selected {{ background-color: {theme['nav_active_bg']}; color: {theme['accent']}; font-weight: 700; }}"
        )
        self._folder_list.currentItemChanged.connect(self._on_folder_selected)
        ll.addWidget(self._folder_list, 1)

        ord_row = QHBoxLayout()
        ord_row.setSpacing(6)
        self._btn_move_up = QPushButton("▲ Lên")
        self._btn_move_up.setObjectName("SecondaryButton")
        self._btn_move_up.setCursor(Qt.PointingHandCursor)
        self._btn_move_up.setStyleSheet("padding: 5px 8px; font-size: 12px;")
        self._btn_move_up.clicked.connect(lambda: self._move_current_folder(-1))
        self._btn_move_down = QPushButton("▼ Xuống")
        self._btn_move_down.setObjectName("SecondaryButton")
        self._btn_move_down.setCursor(Qt.PointingHandCursor)
        self._btn_move_down.setStyleSheet("padding: 5px 8px; font-size: 12px;")
        self._btn_move_down.clicked.connect(lambda: self._move_current_folder(1))
        ord_row.addWidget(self._btn_move_up)
        ord_row.addWidget(self._btn_move_down)
        ll.addLayout(ord_row)

        self._btn_delete = QPushButton("Xóa thư mục")
        self._btn_delete.setObjectName("DangerButton")
        self._btn_delete.setCursor(Qt.PointingHandCursor)
        self._btn_delete.clicked.connect(self._delete_current_folder)
        ll.addWidget(self._btn_delete)
        body.addWidget(left_card)

        # Right column: editor OR empty state
        self._right_card = QFrame()
        self._right_card.setObjectName("MonitorCard")
        rl = QVBoxLayout(self._right_card)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(10)

        # Empty placeholder
        self._empty_panel = QWidget()
        el = QVBoxLayout(self._empty_panel)
        el.setAlignment(Qt.AlignCenter)
        el.setSpacing(10)
        et = QLabel("Chưa có thư mục nào")
        et.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {theme['text_primary']};")
        et.setAlignment(Qt.AlignCenter)
        ed = QLabel("Tạo thư mục đầu tiên để sắp xếp các trò chơi gọn gàng theo nhóm của bạn.")
        ed.setWordWrap(True)
        ed.setAlignment(Qt.AlignCenter)
        ed.setStyleSheet(f"font-size: 12px; color: {theme['text_secondary']};")
        eb = QPushButton("+ Tạo thư mục đầu tiên")
        eb.setObjectName("PlayButton")
        eb.setCursor(Qt.PointingHandCursor)
        eb.clicked.connect(self._create_folder)
        el.addWidget(et)
        el.addWidget(ed)
        el.addWidget(eb, 0, Qt.AlignCenter)
        rl.addWidget(self._empty_panel, 1)

        # Active editor panel
        self._editor_panel = QWidget()
        edl = QVBoxLayout(self._editor_panel)
        edl.setContentsMargins(0, 0, 0, 0)
        edl.setSpacing(9)

        fields_row = QHBoxLayout()
        fields_row.setSpacing(10)
        name_col = QVBoxLayout()
        name_col.setSpacing(4)
        nl = QLabel("TÊN THƯ MỤC *")
        nl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Tên thư mục...")
        name_col.addWidget(nl)
        name_col.addWidget(self._name_edit)

        desc_col = QVBoxLayout()
        desc_col.setSpacing(4)
        dl = QLabel("MÔ TẢ NGẮN")
        dl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        self._desc_edit = QLineEdit()
        self._desc_edit.setPlaceholderText("Tùy chọn...")
        desc_col.addWidget(dl)
        desc_col.addWidget(self._desc_edit)

        fields_row.addLayout(name_col, 1)
        fields_row.addLayout(desc_col, 1)
        edl.addLayout(fields_row)

        cl = QLabel("MÀU NHẬN DIỆN")
        cl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']};")
        edl.addWidget(cl)
        self._color_picker = _ColorPickerRow()
        edl.addWidget(self._color_picker)

        self._checklist = _GameChecklistPanel()
        edl.addWidget(self._checklist, 1)

        save_row = QHBoxLayout()
        self._status_lbl = QLabel("")
        self._status_lbl.setStyleSheet(f"font-size: 12px; color: {theme['play']}; font-weight: 600;")
        save_row.addWidget(self._status_lbl, 1)
        self._btn_save_folder = QPushButton("Lưu thư mục này")
        self._btn_save_folder.setObjectName("PlayButton")
        self._btn_save_folder.setCursor(Qt.PointingHandCursor)
        self._btn_save_folder.clicked.connect(self._save_current_folder)
        save_row.addWidget(self._btn_save_folder)
        edl.addLayout(save_row)

        rl.addWidget(self._editor_panel, 1)
        body.addWidget(self._right_card, 1)
        root.addLayout(body, 1)

        # Dialog footer
        footer = QHBoxLayout()
        footer.addStretch()
        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        root.addLayout(footer)

        self._reload_folders(select_id=initial_folder_id)

    def _reload_folders(self, select_id: Optional[int] = None) -> None:
        self._loading_list = True
        self._folders = self.db.list_folders()
        counts = self.db.get_folder_counts(include_hidden=False)
        self._folder_list.clear()

        target_row = -1
        for idx, f in enumerate(self._folders):
            cnt = counts.get(f.id, 0) if f.id is not None else 0
            item = QListWidgetItem(make_color_dot_icon(f.color, 12), f"{f.name} ({cnt})")
            item.setData(Qt.UserRole, f.id)
            self._folder_list.addItem(item)
            if select_id is not None and f.id == select_id:
                target_row = idx

        self._loading_list = False
        has_any = len(self._folders) > 0
        self._btn_delete.setEnabled(has_any)
        self._btn_move_up.setEnabled(len(self._folders) > 1)
        self._btn_move_down.setEnabled(len(self._folders) > 1)
        self._empty_panel.setVisible(not has_any)
        self._editor_panel.setVisible(has_any)

        if has_any:
            row = target_row if target_row >= 0 else 0
            self._folder_list.setCurrentRow(row)
            self._load_folder_into_editor(self._folders[row])
            self._sync_move_buttons()
        else:
            self._current_folder_id = None

    def _sync_move_buttons(self) -> None:
        row = self._folder_list.currentRow()
        cnt = len(self._folders)
        self._btn_move_up.setEnabled(cnt > 1 and row > 0)
        self._btn_move_down.setEnabled(cnt > 1 and 0 <= row < cnt - 1)

    def _move_current_folder(self, delta: int) -> None:
        row = self._folder_list.currentRow()
        if row < 0:
            return
        new_row = row + delta
        if not (0 <= new_row < len(self._folders)):
            return
        ordered = list(self._folders)
        ordered[row], ordered[new_row] = ordered[new_row], ordered[row]
        ids = [f.id for f in ordered if f.id is not None]
        self.db.reorder_folders(ids)
        self.folders_changed.emit()
        self._reload_folders(select_id=ordered[new_row].id)

    def _on_folder_selected(self, current: Optional[QListWidgetItem], previous: Optional[QListWidgetItem]) -> None:
        if self._loading_list or current is None:
            return
        fid = current.data(Qt.UserRole)
        folder = next((f for f in self._folders if f.id == fid), None)
        if folder is not None:
            self._load_folder_into_editor(folder)
            self._sync_move_buttons()

    def _load_folder_into_editor(self, folder: GameFolder) -> None:
        self._current_folder_id = folder.id
        self._name_edit.setText(folder.name)
        self._desc_edit.setText(folder.description or "")
        self._color_picker.set_color(folder.color or FOLDER_COLORS[0][0])
        gids = self.db.get_folder_game_ids(folder.id) if folder.id is not None else set()
        self._checklist.set_data(self._all_games, gids)
        self._status_lbl.setText("")

    def _create_folder(self) -> None:
        dlg = FolderEditorDialog(
            all_games=self._all_games,
            folder=None,
            selected_game_ids=set(),
            existing_names={f.name for f in self._folders},
            parent=self,
        )
        if dlg.exec_() and dlg.result_folder is not None:
            created = self.db.add_folder(dlg.result_folder)
            if created.id is not None:
                self.db.set_folder_games(created.id, dlg.result_game_ids)
            self.folders_changed.emit()
            self._reload_folders(select_id=created.id)
            self._status_lbl.setText(f"Đã tạo thư mục '{created.name}'.")

    def _save_current_folder(self) -> None:
        if self._current_folder_id is None:
            return
        folder = self.db.get_folder(self._current_folder_id)
        if folder is None:
            return
        folder.name = self._name_edit.text().strip()
        folder.description = self._desc_edit.text().strip()
        folder.color = self._color_picker.color()
        try:
            self.db.update_folder(folder)
        except ValueError as exc:
            QMessageBox.warning(self, "Không thể lưu thư mục", str(exc))
            return
        selected = self._checklist.selected_game_ids()
        self.db.set_folder_games(folder.id, selected)
        self.folders_changed.emit()
        self._reload_folders(select_id=folder.id)
        self._status_lbl.setText(f"Đã lưu '{folder.name}' ({len(selected)} trò chơi).")

    def _delete_current_folder(self) -> None:
        if self._current_folder_id is None:
            return
        folder = self.db.get_folder(self._current_folder_id)
        if folder is None:
            return
        ans = QMessageBox.question(
            self,
            "Xóa thư mục",
            f"Xóa thư mục '{folder.name}'?\n(Các trò chơi bên trong vẫn được giữ nguyên trong 'Tất cả game'.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            self.db.delete_folder(folder.id)
            self.folders_changed.emit()
            self._reload_folders(select_id=None)
