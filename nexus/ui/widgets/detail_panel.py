from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import (
    QAction,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...config import COMPLETION_STATUSES, get_platform_info
from ...models import Game, GameFolder
from ...pixmap_cache import get_pixmap_cache
from ...utils import format_disk_size, format_elapsed_clock, format_playtime, format_relative_time
from ..flow_layout import FlowLayout
from ..theme import get_current_theme
from .game_card import _initials, deterministic_palette


class _HeroHeader(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(118)
        self._hero_pm: Optional[QPixmap] = None
        self._cover_pm: Optional[QPixmap] = None
        self._scaled_bg: Optional[QPixmap] = None
        self._scaled_bg_key: Optional[tuple] = None
        self._title: str = ""

    def set_game(self, game: Game) -> None:
        self._title = game.title
        cache = get_pixmap_cache()
        self._hero_pm = cache.get_sync(game.hero_path, 340, 180) if game.hero_path else None
        cov_src = game.cover_path or game.icon_path
        self._cover_pm = cache.get_sync(cov_src, 88, 118) if cov_src else None
        self._scaled_bg = None
        self._scaled_bg_key = None
        self.update()

    def clear_pixmaps(self) -> None:
        self._hero_pm = None
        self._cover_pm = None
        self._scaled_bg = None
        self._scaled_bg_key = None

    def paintEvent(self, event):
        theme = get_current_theme()
        sb_c = QColor(theme["sidebar"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        w, h = self.width(), self.height()

        bg_pm = self._hero_pm or self._cover_pm
        if bg_pm is not None:
            key = (id(bg_pm), w, h)
            if self._scaled_bg is None or self._scaled_bg_key != key:
                self._scaled_bg = bg_pm.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                self._scaled_bg_key = key
            scaled = self._scaled_bg
            x = (w - scaled.width()) // 2
            y = (h - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
            overlay = QColor(theme["bg"])
            overlay.setAlpha(130)
            painter.fillRect(self.rect(), overlay)
        else:
            c1, c2, _ = deterministic_palette(self._title)
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0, QColor(c1))
            grad.setColorAt(1, QColor(c2))
            painter.fillRect(self.rect(), grad)

        fade = QLinearGradient(0, 0, 0, h)
        fade.setColorAt(0.0, QColor(sb_c.red(), sb_c.green(), sb_c.blue(), 45))
        fade.setColorAt(0.68, QColor(sb_c.red(), sb_c.green(), sb_c.blue(), 195))
        fade.setColorAt(1.0, QColor(sb_c.red(), sb_c.green(), sb_c.blue(), 255))
        painter.fillRect(self.rect(), fade)

        # Mini poster thumbnail in bottom-left of hero
        poster_rect = QRectF(14, h - 80, 54, 72)
        clip = QPainterPath()
        clip.addRoundedRect(poster_rect, 8, 8)
        painter.save()
        painter.setClipPath(clip)
        if self._cover_pm is not None:
            pm = self._cover_pm
            if pm.width() / max(1, pm.height()) > 1.2:
                painter.fillRect(poster_rect, QColor(theme["card"]))
                scaled_p = pm.scaled(54, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                px = int(poster_rect.x() + (54 - scaled_p.width()) / 2)
                py = int(poster_rect.y() + (72 - scaled_p.height()) / 2)
                painter.drawPixmap(px, py, scaled_p)
            else:
                scaled_p = pm.scaled(54, 72, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                px = int(poster_rect.x() + (54 - scaled_p.width()) / 2)
                py = int(poster_rect.y() + (72 - scaled_p.height()) / 2)
                painter.drawPixmap(px, py, scaled_p)
        else:
            c1, c2, _ = deterministic_palette(self._title)
            grad2 = QLinearGradient(poster_rect.topLeft(), poster_rect.bottomRight())
            grad2.setColorAt(0, QColor(c1))
            grad2.setColorAt(1, QColor(c2))
            painter.fillRect(poster_rect, grad2)
            painter.setFont(QFont("Segoe UI", 16, QFont.Bold))
            painter.setPen(QColor("#F8FAFC"))
            painter.drawText(poster_rect, Qt.AlignCenter, _initials(self._title))
        painter.restore()
        painter.setPen(QColor(theme["border_strong"]))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(poster_rect, 10, 10)


class DetailPanel(QWidget):
    closed = pyqtSignal()
    launch_requested = pyqtSignal(int)
    stop_tracking_requested = pyqtSignal(int)
    favorite_toggled = pyqtSignal(int)
    rating_changed = pyqtSignal(int, int)
    notes_changed = pyqtSignal(int, str)
    tags_changed = pyqtSignal(int, list)
    edit_requested = pyqtSignal(int)
    artwork_requested = pyqtSignal(int)
    open_folder_requested = pyqtSignal(int)
    hide_toggled = pyqtSignal(int)
    delete_requested = pyqtSignal(int)
    folder_add_requested = pyqtSignal(int)      # game_id
    folder_removed = pyqtSignal(int, int)       # game_id, folder_id
    status_changed = pyqtSignal(int, str)       # game_id, status_key
    extras_requested = pyqtSignal(int)          # game_id (saves & screenshots)
    pin_toggled = pyqtSignal(int)               # game_id (pin to top)
    artwork_file_dropped = pyqtSignal(int, str) # game_id, local image path
    locate_exe_requested = pyqtSignal(int)      # game_id (missing exe on this PC)
    scan_missing_requested = pyqtSignal()
    companion_add_requested = pyqtSignal(int)   # game_id
    companion_removed = pyqtSignal(int, int)    # game_id, index

    _DROP_IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("DetailPanel")
        self.setFixedWidth(326)
        self.setAcceptDrops(True)
        self._game: Optional[Game] = None
        self._running = False
        self._elapsed = 0
        self._drop_hover = False

        self._notes_timer = QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(450)
        self._notes_timer.timeout.connect(self._emit_notes)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Scrollable content
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)

        body = QWidget()
        body.setMaximumWidth(330)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 16)
        body_layout.setSpacing(0)

        # Hero container with floating close button
        self._hero = _HeroHeader()
        hero_wrap_layout = QHBoxLayout(self._hero)
        hero_wrap_layout.setContentsMargins(12, 10, 14, 10)
        hero_wrap_layout.setAlignment(Qt.AlignTop | Qt.AlignRight)
        btn_close = QPushButton("×")
        btn_close.setFixedSize(28, 28)
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.setStyleSheet(
            "QPushButton { background-color: rgba(11,15,23,210); border: 1px solid #334463; "
            "border-radius: 14px; color: #E2E8F0; font-size: 16px; font-weight: 700; padding: 0px; }"
            "QPushButton:hover { background-color: #EF4444; border-color: #EF4444; color: #FFF; }"
        )
        btn_close.clicked.connect(self.closed.emit)
        hero_wrap_layout.addWidget(btn_close)
        body_layout.addWidget(self._hero)

        inner = QVBoxLayout()
        inner.setContentsMargins(14, 6, 14, 8)
        inner.setSpacing(7)

        # Title & platform badge
        self._title_lbl = QLabel("")
        self._title_lbl.setWordWrap(True)
        self._title_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #F8FAFC;")
        inner.addWidget(self._title_lbl)

        self._plat_lbl = QLabel("")
        self._plat_lbl.setFixedHeight(22)
        self._status_btn = QPushButton("Trạng thái ▾")
        self._status_btn.setFixedHeight(22)
        self._status_btn.setCursor(Qt.PointingHandCursor)
        self._status_btn.clicked.connect(self._show_status_menu)
        self._size_lbl = QLabel("")
        self._size_lbl.setFixedHeight(22)
        self._size_lbl.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #94A3B8; background-color: #162338; "
            "border-radius: 6px; padding: 2px 7px;"
        )
        self._size_lbl.hide()
        plat_row = QHBoxLayout()
        plat_row.setSpacing(6)
        plat_row.addWidget(self._plat_lbl)
        plat_row.addWidget(self._status_btn)
        plat_row.addWidget(self._size_lbl)
        plat_row.addStretch()
        inner.addLayout(plat_row)

        # Primary Play / Stop Tracking button
        self._play_btn = QPushButton("▶  CHƠI NGAY")
        self._play_btn.setObjectName("PlayButton")
        self._play_btn.setFixedHeight(38)
        self._play_btn.setMinimumWidth(0)
        self._play_btn.setCursor(Qt.PointingHandCursor)
        self._play_btn.clicked.connect(self._on_play_click)
        inner.addWidget(self._play_btn)

        self._profile_lbl = QLabel("")
        self._profile_lbl.setWordWrap(True)
        self._profile_lbl.setStyleSheet("font-size: 11px; color: #38BDF8; font-weight: 600;")
        self._profile_lbl.hide()
        inner.addWidget(self._profile_lbl)

        # Quick companion apps strip (e.g. MetaTFT with TFT!)
        self._comp_hdr = QHBoxLayout()
        self._comp_hdr.setSpacing(6)
        c_lbl = QLabel("App chạy kèm")
        c_lbl.setStyleSheet("font-size: 11px; color: #94A3B8; font-weight: 600;")
        self._comp_hdr.addWidget(c_lbl)
        self._comp_hdr.addStretch()
        self._btn_add_comp = QPushButton("+ App kèm")
        self._btn_add_comp.setObjectName("GhostButton")
        self._btn_add_comp.setCursor(Qt.PointingHandCursor)
        self._btn_add_comp.setStyleSheet("font-size: 11px; color: #38BDF8; padding: 1px 6px;")
        self._btn_add_comp.clicked.connect(
            lambda: self._game and self._game.id and self.companion_add_requested.emit(self._game.id)
        )
        self._comp_hdr.addWidget(self._btn_add_comp)
        inner.addLayout(self._comp_hdr)

        self._comp_chips_wrap = QWidget()
        self._comp_chips_lay = FlowLayout(self._comp_chips_wrap, margin=0, h_spacing=5, v_spacing=4)
        inner.addWidget(self._comp_chips_wrap)

        # Missing executable banner (for games synced from another PC)
        self._missing_box = QFrame()
        self._missing_box.setStyleSheet(
            "QFrame { background-color: rgba(245,158,11,0.14); border: 1px solid rgba(245,158,11,0.5); border-radius: 8px; }"
        )
        mbl = QVBoxLayout(self._missing_box)
        mbl.setContentsMargins(9, 7, 9, 7)
        mbl.setSpacing(5)
        mb_lbl = QLabel("Chưa cài trên máy này (không thấy file chạy)")
        mb_lbl.setWordWrap(True)
        mb_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #FCD34D; border: none; background: transparent;")
        mbl.addWidget(mb_lbl)
        mb_row = QHBoxLayout()
        mb_row.setSpacing(6)
        b_loc = QPushButton("Chọn .exe...")
        b_loc.setFixedHeight(24)
        b_loc.setStyleSheet("padding: 1px 8px; font-size: 10px;")
        b_loc.setCursor(Qt.PointingHandCursor)
        b_loc.clicked.connect(lambda: self._game and self._game.id and self.locate_exe_requested.emit(self._game.id))
        b_scan = QPushButton("Quét máy")
        b_scan.setFixedHeight(24)
        b_scan.setStyleSheet("padding: 1px 8px; font-size: 10px;")
        b_scan.setCursor(Qt.PointingHandCursor)
        b_scan.clicked.connect(self.scan_missing_requested.emit)
        mb_row.addWidget(b_loc, 1)
        mb_row.addWidget(b_scan, 1)
        mbl.addLayout(mb_row)
        self._missing_box.hide()
        inner.addWidget(self._missing_box)

        # 3-column stats strip
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self._stat_time = self._make_stat_box("Thời gian chơi", "Chưa chơi")
        self._stat_last = self._make_stat_box("Lần cuối", "—")
        self._stat_count = self._make_stat_box("Số lần mở", "0")
        stats_row.addWidget(self._stat_time[0])
        stats_row.addWidget(self._stat_last[0])
        stats_row.addWidget(self._stat_count[0])
        inner.addLayout(stats_row)

        # Interactive 5-star rating
        rate_row = QHBoxLayout()
        rate_lbl = QLabel("Đánh giá của bạn")
        rate_lbl.setStyleSheet("font-size: 12px; color: #94A3B8; font-weight: 600;")
        rate_row.addWidget(rate_lbl)
        rate_row.addStretch()
        self._star_btns: list[QPushButton] = []
        for i in range(1, 6):
            sb = QPushButton("☆")
            sb.setFixedSize(26, 26)
            sb.setCursor(Qt.PointingHandCursor)
            sb.setStyleSheet(
                "QPushButton { background: transparent; border: none; font-size: 17px; padding: 0; color: #64748B; }"
                "QPushButton:hover { color: #FBBF24; }"
            )
            sb.clicked.connect(lambda checked=False, val=i: self._on_star_click(val))
            self._star_btns.append(sb)
            rate_row.addWidget(sb)
        inner.addLayout(rate_row)

        # Folders section
        folders_hdr = QHBoxLayout()
        fl = QLabel("Thư mục")
        fl.setStyleSheet("font-size: 12px; color: #94A3B8; font-weight: 600;")
        folders_hdr.addWidget(fl)
        folders_hdr.addStretch()
        add_folder_btn = QPushButton("+ Thư mục")
        add_folder_btn.setObjectName("GhostButton")
        add_folder_btn.setStyleSheet("font-size: 11px; color: #38BDF8; padding: 2px 6px;")
        add_folder_btn.setCursor(Qt.PointingHandCursor)
        add_folder_btn.clicked.connect(
            lambda: self._game and self._game.id and self.folder_add_requested.emit(self._game.id)
        )
        folders_hdr.addWidget(add_folder_btn)
        inner.addLayout(folders_hdr)

        self._folders_container = QWidget()
        self._folders_layout = FlowLayout(self._folders_container, margin=0, h_spacing=6, v_spacing=6)
        inner.addWidget(self._folders_container)

        # Tags section
        tags_hdr = QHBoxLayout()
        tl = QLabel("Thể loại / Thẻ")
        tl.setStyleSheet("font-size: 12px; color: #94A3B8; font-weight: 600;")
        tags_hdr.addWidget(tl)
        tags_hdr.addStretch()
        add_tag_btn = QPushButton("+ Thêm thẻ")
        add_tag_btn.setObjectName("GhostButton")
        add_tag_btn.setStyleSheet("font-size: 11px; color: #38BDF8; padding: 2px 6px;")
        add_tag_btn.setCursor(Qt.PointingHandCursor)
        add_tag_btn.clicked.connect(self._on_add_tag)
        tags_hdr.addWidget(add_tag_btn)
        inner.addLayout(tags_hdr)

        self._tags_container = QWidget()
        self._tags_layout = FlowLayout(self._tags_container, margin=0, h_spacing=6, v_spacing=6)
        inner.addWidget(self._tags_container)

        # Personal notes
        notes_lbl = QLabel("Ghi chú cá nhân")
        notes_lbl.setStyleSheet("font-size: 12px; color: #94A3B8; font-weight: 600;")
        inner.addWidget(notes_lbl)

        self._notes_edit = QPlainTextEdit()
        self._notes_edit.setPlaceholderText("Ví dụ: Save game, phím tắt, tiến độ cốt truyện, mod đã cài...")
        self._notes_edit.setFixedHeight(50)
        self._notes_edit.textChanged.connect(self._on_notes_text_changed)
        inner.addWidget(self._notes_edit)

        # Action toolbar grid (balanced 4x2 fits completely above the fold at 720px height)
        act_lbl = QLabel("Thao tác nhanh  (kéo thả ảnh vào đây để đổi ảnh bìa)")
        act_lbl.setStyleSheet("font-size: 11px; color: #94A3B8; font-weight: 600;")
        inner.addWidget(act_lbl)

        grid = QGridLayout()
        grid.setSpacing(5)
        self._btn_fav = QPushButton("☆ Yêu thích")
        self._btn_pin = QPushButton("Ghim đầu")
        self._btn_folder = QPushButton("Mở thư mục")
        self._btn_art = QPushButton("Ảnh bìa")
        self._btn_edit = QPushButton("Chỉnh sửa")
        self._btn_hide = QPushButton("Ẩn game")
        self._btn_extras = QPushButton("Save && Ảnh chụp")
        self._btn_delete = QPushButton("Xóa game")
        self._btn_delete.setObjectName("DangerButton")

        for b in (
            self._btn_fav,
            self._btn_pin,
            self._btn_folder,
            self._btn_art,
            self._btn_edit,
            self._btn_hide,
            self._btn_extras,
            self._btn_delete,
        ):
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(28)
            b.setStyleSheet("padding: 3px 7px; font-size: 11px;")

        self._btn_fav.clicked.connect(lambda: self._game and self._game.id and self.favorite_toggled.emit(self._game.id))
        self._btn_pin.clicked.connect(lambda: self._game and self._game.id and self.pin_toggled.emit(self._game.id))
        self._btn_folder.clicked.connect(lambda: self._game and self._game.id and self.open_folder_requested.emit(self._game.id))
        self._btn_art.clicked.connect(lambda: self._game and self._game.id and self.artwork_requested.emit(self._game.id))
        self._btn_edit.clicked.connect(lambda: self._game and self._game.id and self.edit_requested.emit(self._game.id))
        self._btn_hide.clicked.connect(lambda: self._game and self._game.id and self.hide_toggled.emit(self._game.id))
        self._btn_extras.clicked.connect(lambda: self._game and self._game.id and self.extras_requested.emit(self._game.id))
        self._btn_delete.clicked.connect(lambda: self._game and self._game.id and self.delete_requested.emit(self._game.id))

        grid.addWidget(self._btn_fav, 0, 0)
        grid.addWidget(self._btn_pin, 0, 1)
        grid.addWidget(self._btn_folder, 1, 0)
        grid.addWidget(self._btn_art, 1, 1)
        grid.addWidget(self._btn_edit, 2, 0)
        grid.addWidget(self._btn_extras, 2, 1)
        grid.addWidget(self._btn_hide, 3, 0)
        grid.addWidget(self._btn_delete, 3, 1)
        inner.addLayout(grid)

        # Executable path footer
        self._path_lbl = QLabel("")
        self._path_lbl.setWordWrap(True)
        self._path_lbl.setMaximumWidth(298)
        self._path_lbl.setStyleSheet("font-size: 11px; color: #475569; padding-top: 4px;")
        inner.addWidget(self._path_lbl)

        body_layout.addLayout(inner)
        body_layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll)

    def _make_stat_box(self, label: str, value: str):
        box = QFrame()
        box.setObjectName("StatBox")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(2)
        v = QLabel(value)
        v.setAlignment(Qt.AlignCenter)
        v.setStyleSheet("font-size: 12px; font-weight: 700; color: #F1F5F9;")
        l = QLabel(label)
        l.setAlignment(Qt.AlignCenter)
        l.setStyleSheet("font-size: 10px; color: #64748B;")
        lay.addWidget(v)
        lay.addWidget(l)
        return box, v

    def set_game(
        self,
        game: Optional[Game],
        running: bool = False,
        elapsed_seconds: int = 0,
        folders: Optional[list[GameFolder]] = None,
    ) -> None:
        self._game = game
        self._running = running
        self._elapsed = elapsed_seconds
        if game is None:
            self._hero.clear_pixmaps()
            self.hide()
            return

        self._hero.set_game(game)
        self._title_lbl.setText(game.title)
        pinfo = get_platform_info(game.platform)
        self._plat_lbl.setText(pinfo["label"])
        self._plat_lbl.setStyleSheet(
            f"font-size: 11px; font-weight: 700; color: {pinfo['color']}; "
            f"background-color: {pinfo['bg_tint']}; border-radius: 6px; padding: 2px 9px;"
        )
        self._update_status_btn(game.completion_status)
        self._update_profile_lbl(game)
        ltype = (game.launch_type or "exe").lower()
        exe_str = (game.executable_path or "").strip()
        is_missing = ltype in ("exe", "lnk") and (not exe_str or not Path(exe_str).is_file())
        self._missing_box.setVisible(is_missing)

        self._update_play_btn()
        self._stat_time[1].setText(format_playtime(game.total_playtime_seconds))
        self._stat_last[1].setText(format_relative_time(game.last_played_at))
        self._stat_count[1].setText(str(game.play_count))
        self._update_stars(game.rating)
        self._rebuild_folders(folders or [])
        self._rebuild_tags(game.tags)

        self._notes_edit.blockSignals(True)
        self._notes_edit.setPlainText(game.notes or "")
        self._notes_edit.blockSignals(False)

        self._btn_fav.setText("★ Bỏ thích" if game.is_favorite else "☆ Yêu thích")
        self._btn_pin.setText("Bỏ ghim đầu" if game.is_pinned else "Ghim đầu")
        self._btn_hide.setText("Hiện game" if game.is_hidden else "Ẩn game")
        sz_txt = format_disk_size(game.install_size_bytes)
        if sz_txt:
            self._size_lbl.setText(sz_txt)
            self._size_lbl.show()
        else:
            self._size_lbl.hide()
        self._path_lbl.setText(f"Nguồn: {game.executable_path}")
        self.show()

    def _first_dropped_image(self, event) -> Optional[str]:
        md = event.mimeData()
        if md is None or not md.hasUrls():
            return None
        for u in md.urls():
            if u.isLocalFile():
                fp = u.toLocalFile()
                if fp.lower().endswith(self._DROP_IMG_EXTS) and Path(fp).is_file():
                    return fp
        return None

    def _set_drop_hover(self, active: bool) -> None:
        if self._drop_hover == active:
            return
        self._drop_hover = active
        if active:
            ac = get_current_theme()["accent"]
            self.setStyleSheet(f"#DetailPanel {{ border-left: 2.5px dashed {ac}; }}")
        else:
            self.setStyleSheet("")

    def dragEnterEvent(self, event):
        if self._game is not None and self._first_dropped_image(event):
            event.acceptProposedAction()
            self._set_drop_hover(True)
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drop_hover(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_drop_hover(False)
        img_path = self._first_dropped_image(event)
        if img_path and self._game is not None and self._game.id is not None:
            event.acceptProposedAction()
            self.artwork_file_dropped.emit(self._game.id, img_path)
            return
        event.ignore()

    def release_memory(self) -> None:
        self._hero.clear_pixmaps()

    def set_running_state(self, running: bool, elapsed_seconds: int = 0) -> None:
        self._running = running
        self._elapsed = elapsed_seconds
        self._update_play_btn()

    def _update_status_btn(self, status_key: str) -> None:
        info = COMPLETION_STATUSES.get(status_key or "none", COMPLETION_STATUSES["none"])
        c = QColor(info["color"])
        bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.16)"
        border = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.48)"
        label = info["label"] if (status_key and status_key != "none") else "Trạng thái"
        self._status_btn.setText(f"● {label} ▾")
        self._status_btn.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; border: 1px solid {border}; border-radius: 6px; "
            f"color: {info['color']}; font-size: 11px; font-weight: 700; padding: 0px 8px; }}"
            f"QPushButton:hover {{ border-color: {info['color']}; }}"
        )

    def _update_profile_lbl(self, game: Game) -> None:
        parts: list[str] = []
        if (game.cpu_priority or "normal") != "normal":
            prio_txt = "High" if game.cpu_priority == "high" else "Above Normal"
            parts.append(f"CPU {prio_txt}")
        if parts:
            self._profile_lbl.setText("Hồ sơ: " + " • ".join(parts))
            self._profile_lbl.show()
        else:
            self._profile_lbl.hide()

        self._comp_chips_lay.clear_widgets()
        apps = list(game.companion_apps or [])
        if not apps:
            none_lbl = QLabel("Chưa gắn (VD: MetaTFT)")
            none_lbl.setStyleSheet("font-size: 10px; color: #475569;")
            self._comp_chips_lay.addWidget(none_lbl)
        else:
            for idx, item in enumerate(apps):
                if not isinstance(item, dict):
                    continue
                nm = str(item.get("name") or Path(str(item.get("path") or "")).stem or "App").replace("&", "&&")
                chip = QPushButton(f"● {nm} ×")
                chip.setCursor(Qt.PointingHandCursor)
                chip.setToolTip(f"Bấm để gỡ '{nm}' khỏi danh sách chạy kèm khi mở game")
                chip.setStyleSheet(
                    "QPushButton { background-color: rgba(56,189,248,0.14); border: 1px solid rgba(56,189,248,0.45); "
                    "border-radius: 9px; color: #38BDF8; font-size: 10px; font-weight: 700; padding: 2px 8px; }"
                    "QPushButton:hover { border-color: #EF4444; color: #FCA5A5; }"
                )
                chip.clicked.connect(
                    lambda checked=False, i=idx: self._game and self._game.id and self.companion_removed.emit(self._game.id, i)
                )
                self._comp_chips_lay.addWidget(chip)
        self._comp_chips_wrap.updateGeometry()

    def _show_status_menu(self) -> None:
        if not self._game or self._game.id is None:
            return
        menu = QMenu(self)
        cur = self._game.completion_status or "none"
        for skey, sinfo in COMPLETION_STATUSES.items():
            act = QAction(sinfo["label"], menu)
            act.setCheckable(True)
            act.setChecked(skey == cur)
            act.triggered.connect(lambda checked=False, k=skey: self._apply_status(k))
            menu.addAction(act)
        menu.exec_(self._status_btn.mapToGlobal(self._status_btn.rect().bottomLeft()))

    def _apply_status(self, status_key: str) -> None:
        if not self._game or self._game.id is None:
            return
        self._game.completion_status = status_key
        self._update_status_btn(status_key)
        self.status_changed.emit(self._game.id, status_key)

    def _update_play_btn(self) -> None:
        if self._running:
            self._play_btn.setText(f"■  Đang chạy ({format_elapsed_clock(self._elapsed)}) — Dừng theo dõi")
            self._play_btn.setObjectName("StopTrackButton")
        else:
            self._play_btn.setText("▶  CHƠI NGAY")
            self._play_btn.setObjectName("PlayButton")
        self._play_btn.style().unpolish(self._play_btn)
        self._play_btn.style().polish(self._play_btn)

    def _update_stars(self, rating: int) -> None:
        for i, btn in enumerate(self._star_btns, start=1):
            filled = i <= rating
            btn.setText("★" if filled else "☆")
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; font-size: 17px; padding: 0; "
                f"color: {'#F59E0B' if filled else '#475569'}; }}"
                "QPushButton:hover { color: #FBBF24; }"
            )

    def _rebuild_folders(self, folders: list[GameFolder]) -> None:
        self._folders_layout.clear_widgets()
        if not folders:
            none_lbl = QLabel("Chưa nằm trong thư mục nào")
            none_lbl.setStyleSheet("font-size: 11px; color: #475569;")
            self._folders_layout.addWidget(none_lbl)
        else:
            for f in folders:
                if f.id is None:
                    continue
                c = QColor(f.color or "#38BDF8")
                bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.14)"
                border = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.45)"
                safe_name = f.name.replace("&", "&&")
                chip = QPushButton(f"● {safe_name} ×")
                chip.setToolTip(f"Bấm để gỡ khỏi thư mục '{f.name}'")
                chip.setStyleSheet(
                    f"QPushButton {{ background-color: {bg}; border: 1px solid {border}; "
                    f"border-radius: 10px; color: {c.name()}; font-size: 11px; font-weight: 600; padding: 3px 9px; }}"
                    "QPushButton:hover { border-color: #EF4444; color: #FCA5A5; }"
                )
                chip.setCursor(Qt.PointingHandCursor)
                chip.clicked.connect(
                    lambda checked=False, fid=f.id: self._game and self._game.id and self.folder_removed.emit(self._game.id, fid)
                )
                self._folders_layout.addWidget(chip)
        self._folders_container.updateGeometry()

    def _rebuild_tags(self, tags: list[str]) -> None:
        self._tags_layout.clear_widgets()
        if not tags:
            none_lbl = QLabel("Chưa gắn thẻ")
            none_lbl.setStyleSheet("font-size: 11px; color: #475569;")
            self._tags_layout.addWidget(none_lbl)
        else:
            for t in tags[:6]:
                chip = QPushButton(f"{t} ×")
                chip.setStyleSheet(
                    "QPushButton { background-color: #162338; border: 1px solid #25324B; "
                    "border-radius: 10px; color: #CBD5E1; font-size: 11px; padding: 3px 9px; }"
                    "QPushButton:hover { border-color: #EF4444; color: #FCA5A5; }"
                )
                chip.setCursor(Qt.PointingHandCursor)
                chip.clicked.connect(lambda checked=False, tag=t: self._remove_tag(tag))
                self._tags_layout.addWidget(chip)
        self._tags_container.updateGeometry()

    def _on_play_click(self) -> None:
        if not self._game or self._game.id is None:
            return
        if self._running:
            self.stop_tracking_requested.emit(self._game.id)
        else:
            self.launch_requested.emit(self._game.id)

    def _on_star_click(self, val: int) -> None:
        if not self._game or self._game.id is None:
            return
        new_val = 0 if self._game.rating == val else val
        self._game.rating = new_val
        self._update_stars(new_val)
        self.rating_changed.emit(self._game.id, new_val)

    def _on_add_tag(self) -> None:
        if not self._game or self._game.id is None:
            return
        text, ok = QInputDialog.getText(self, "Thêm thẻ thể loại", "Nhập tên thẻ (vd: FPS, Co-op, Offline):")
        if ok and text.strip():
            new_tags = list(self._game.tags)
            for part in text.split(","):
                t = part.strip()
                if t and t.lower() not in {x.lower() for x in new_tags}:
                    new_tags.append(t)
            self._game.tags = new_tags
            self._rebuild_tags(new_tags)
            self.tags_changed.emit(self._game.id, new_tags)

    def _remove_tag(self, tag: str) -> None:
        if not self._game or self._game.id is None:
            return
        new_tags = [t for t in self._game.tags if t != tag]
        self._game.tags = new_tags
        self._rebuild_tags(new_tags)
        self.tags_changed.emit(self._game.id, new_tags)

    def _on_notes_text_changed(self) -> None:
        if self._game is not None:
            self._notes_timer.start()

    def _emit_notes(self) -> None:
        if self._game and self._game.id is not None:
            text = self._notes_edit.toPlainText()
            self._game.notes = text
            self.notes_changed.emit(self._game.id, text)
