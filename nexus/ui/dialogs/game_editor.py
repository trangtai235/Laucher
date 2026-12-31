from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...config import (
    COMPLETION_STATUSES,
    COVERS_DIR,
    CPU_PRIORITY_OPTIONS,
    DEFAULT_TAGS,
    HEROES_DIR,
    ICONS_DIR,
    PLATFORMS,
)
from ...icon_extractor import cache_image_copy, extract_exe_icon
from ...models import Game, GameFolder, GameLauncherApp
from ...utils import clean_game_title
from ..flow_layout import FlowLayout
from .artwork_dialog import ArtworkDialog


class GameEditorDialog(QDialog):
    def __init__(
        self,
        game: Optional[Game] = None,
        parent=None,
        all_folders: Optional[list[GameFolder]] = None,
        selected_folder_ids: Optional[list[int]] = None,
        available_launchers: Optional[list[GameLauncherApp]] = None,
    ):
        super().__init__(parent)
        self._editing = game is not None
        self.result_game: Optional[Game] = None
        self._source_game = game
        self._icon_path = game.icon_path if game else ""
        self._all_folders: list[GameFolder] = list(all_folders or [])
        self.selected_folder_ids: list[int] = list(selected_folder_ids or [])
        self._available_launchers: list[GameLauncherApp] = list(available_launchers or [])
        self._companion_apps: list[dict] = [dict(c) for c in (game.companion_apps if game else [])]
        self._folder_chip_btns: dict[int, QPushButton] = {}

        self.setWindowTitle("Chỉnh sửa trò chơi" if self._editing else "Thêm trò chơi mới")
        screen = QApplication.primaryScreen()
        avail_h = screen.availableGeometry().height() if screen is not None else 768
        self.resize(700, min(740, max(540, avail_h - 60)))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(10)

        hdr = QLabel("Chỉnh sửa thông tin game" if self._editing else "Thêm trò chơi vào thư viện")
        hdr.setStyleSheet("font-size: 17px; font-weight: 800; color: #F8FAFC;")
        outer.addWidget(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        form = QVBoxLayout(body)
        form.setContentsMargins(0, 2, 6, 2)
        form.setSpacing(8)

        # Cover preview + quick artwork controls
        preview_row = QHBoxLayout()
        preview_row.setSpacing(14)
        self._cover_preview = QLabel("Chưa có ảnh bìa")
        self._cover_preview.setFixedSize(92, 128)
        self._cover_preview.setAlignment(Qt.AlignCenter)
        self._cover_preview.setWordWrap(True)
        self._cover_preview.setStyleSheet(
            "background-color: #141C2B; border: 1px dashed #334463; border-radius: 10px; "
            "color: #64748B; font-size: 11px;"
        )
        preview_row.addWidget(self._cover_preview)

        art_btns = QVBoxLayout()
        art_btns.setSpacing(8)
        art_hint = QLabel("Ảnh bìa dọc (khuyên dùng tỷ lệ 2:3) giúp thẻ game nổi bật trong thư viện.")
        art_hint.setWordWrap(True)
        art_hint.setStyleSheet("font-size: 12px; color: #94A3B8;")
        art_btns.addWidget(art_hint)

        art_act_row = QHBoxLayout()
        art_act_row.setSpacing(8)
        btn_pick_cover = QPushButton("Chọn ảnh bìa")
        btn_pick_cover.clicked.connect(self._pick_cover)
        btn_online_art = QPushButton("Tìm ảnh online")
        btn_online_art.setObjectName("AccentButton")
        btn_online_art.clicked.connect(self._find_online_art)
        btn_pick_hero = QPushButton("Ảnh nền")
        btn_pick_hero.clicked.connect(self._pick_hero)
        art_act_row.addWidget(btn_pick_cover)
        art_act_row.addWidget(btn_online_art)
        art_act_row.addWidget(btn_pick_hero)
        art_act_row.addStretch()
        art_btns.addLayout(art_act_row)
        art_btns.addStretch()
        preview_row.addLayout(art_btns, 1)
        form.addLayout(preview_row)

        # Form fields
        fl = QFormLayout()
        fl.setSpacing(7)
        fl.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self.title_edit = QLineEdit(game.title if game else "")
        self.title_edit.setPlaceholderText("Ví dụ: Elden Ring, Valorant, Liên Minh Huyền Thoại...")
        fl.addRow("Tên trò chơi *", self.title_edit)

        self.platform_combo = QComboBox()
        for key, info in PLATFORMS.items():
            self.platform_combo.addItem(info["label"], key)
        if game:
            idx = self.platform_combo.findData(game.platform)
            if idx >= 0:
                self.platform_combo.setCurrentIndex(idx)
        else:
            idx = self.platform_combo.findData("pc")
            if idx >= 0:
                self.platform_combo.setCurrentIndex(idx)
        fl.addRow("Nền tảng", self.platform_combo)

        # Launch type
        self.launch_type_combo = QComboBox()
        self.launch_type_combo.addItem("Tệp thực thi (.exe)", "exe")
        self.launch_type_combo.addItem("Lối tắt Windows (.lnk)", "lnk")
        self.launch_type_combo.addItem("Đường dẫn URI (steam://, epic://...)", "uri")
        self.launch_type_combo.addItem("Ứng dụng Xbox / MS Store (UWP)", "uwp")
        if game:
            idx = self.launch_type_combo.findData(game.launch_type)
            if idx >= 0:
                self.launch_type_combo.setCurrentIndex(idx)
        fl.addRow("Kiểu khởi chạy", self.launch_type_combo)

        # Executable path + browse
        exe_row = QHBoxLayout()
        self.exe_edit = QLineEdit(game.executable_path if game else "")
        self.exe_edit.setPlaceholderText("C:\\Games\\TenGame\\Game.exe hoặc URI...")
        btn_browse_exe = QPushButton("Chọn tệp...")
        btn_browse_exe.clicked.connect(self._pick_exe)
        exe_row.addWidget(self.exe_edit, 1)
        exe_row.addWidget(btn_browse_exe)
        fl.addRow("Đường dẫn *", exe_row)

        self.args_edit = QLineEdit(game.launch_args if game else "")
        self.args_edit.setPlaceholderText("Tùy chọn: vd -windowed, --launch-product=...")
        fl.addRow("Tham số chạy", self.args_edit)

        # Working / install dirs
        inst_row = QHBoxLayout()
        self.install_dir_edit = QLineEdit(game.install_dir if game else "")
        self.install_dir_edit.setPlaceholderText("Dùng để mở nhanh thư mục & theo dõi giờ chơi")
        btn_browse_inst = QPushButton("Chọn...")
        btn_browse_inst.clicked.connect(self._pick_install_dir)
        inst_row.addWidget(self.install_dir_edit, 1)
        inst_row.addWidget(btn_browse_inst)
        fl.addRow("Thư mục game", inst_row)

        self.cover_edit = QLineEdit(game.cover_path if game else "")
        self.cover_edit.setPlaceholderText("Đường dẫn ảnh bìa (tùy chọn)")
        self.cover_edit.textChanged.connect(self._refresh_cover_preview)
        fl.addRow("Tệp ảnh bìa", self.cover_edit)

        self.hero_edit = QLineEdit(game.hero_path if game else "")
        self.hero_edit.setPlaceholderText("Đường dẫn ảnh nền rộng (tùy chọn)")
        fl.addRow("Tệp ảnh nền", self.hero_edit)

        self.tags_edit = QLineEdit(", ".join(game.tags) if game and game.tags else "")
        self.tags_edit.setPlaceholderText("Ngăn cách bằng dấu phẩy, vd: FPS, Co-op, Offline")
        fl.addRow("Thể loại / Thẻ", self.tags_edit)

        self.status_combo = QComboBox()
        for skey, sinfo in COMPLETION_STATUSES.items():
            self.status_combo.addItem(sinfo["label"], skey)
        sidx = self.status_combo.findData(game.completion_status if game else "none")
        if sidx >= 0:
            self.status_combo.setCurrentIndex(sidx)
        fl.addRow("Trạng thái chơi", self.status_combo)

        self.cpu_prio_combo = QComboBox()
        for pkey, plbl in CPU_PRIORITY_OPTIONS:
            self.cpu_prio_combo.addItem(plbl, pkey)
        pidx = self.cpu_prio_combo.findData(game.cpu_priority if game else "normal")
        if pidx >= 0:
            self.cpu_prio_combo.setCurrentIndex(pidx)
        fl.addRow("Ưu tiên CPU", self.cpu_prio_combo)

        save_row = QHBoxLayout()
        self.save_dir_edit = QLineEdit(game.save_dir if game else "")
        self.save_dir_edit.setPlaceholderText("Tùy chọn: tự sao lưu Save khi thoát game")
        btn_pick_save = QPushButton("Chọn...")
        btn_pick_save.clicked.connect(self._pick_save_dir)
        save_row.addWidget(self.save_dir_edit, 1)
        save_row.addWidget(btn_pick_save)
        fl.addRow("Thư mục Save", save_row)

        shot_row = QHBoxLayout()
        self.shot_dir_edit = QLineEdit(game.screenshots_dir if game else "")
        self.shot_dir_edit.setPlaceholderText("Tùy chọn: thư mục ảnh chụp màn hình")
        btn_pick_shot = QPushButton("Chọn...")
        btn_pick_shot.clicked.connect(self._pick_shot_dir)
        shot_row.addWidget(self.shot_dir_edit, 1)
        shot_row.addWidget(btn_pick_shot)
        fl.addRow("Ảnh chụp", shot_row)

        form.addLayout(fl)

        # Quick preset tag chips
        chip_hint = QLabel("Chọn nhanh thể loại:")
        chip_hint.setStyleSheet("font-size: 11px; color: #64748B;")
        form.addWidget(chip_hint)

        self._chip_buttons: list[QPushButton] = []
        chips_wrap = QWidget()
        chips_row1 = QHBoxLayout()
        chips_row1.setSpacing(6)
        chips_row2 = QHBoxLayout()
        chips_row2.setSpacing(6)
        existing_low = {t.lower() for t in (game.tags if game else [])}
        for i, tag in enumerate(DEFAULT_TAGS):
            cb = QPushButton(tag)
            cb.setObjectName("ChipButton")
            cb.setCheckable(True)
            cb.setChecked(tag.lower() in existing_low)
            cb.clicked.connect(lambda checked=False, t=tag: self._toggle_tag_chip(t, checked))
            self._chip_buttons.append(cb)
            if i < 6:
                chips_row1.addWidget(cb)
            else:
                chips_row2.addWidget(cb)
        chips_row1.addStretch()
        chips_row2.addStretch()
        cv = QVBoxLayout(chips_wrap)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(6)
        cv.addLayout(chips_row1)
        cv.addLayout(chips_row2)
        form.addWidget(chips_wrap)

        if self._all_folders:
            fld_hint = QLabel("Thêm vào thư mục:")
            fld_hint.setStyleSheet("font-size: 11px; color: #64748B;")
            form.addWidget(fld_hint)

            fld_wrap = QWidget()
            fld_flow = FlowLayout(fld_wrap, margin=0, h_spacing=6, v_spacing=6)
            sel_set = {int(fid) for fid in self.selected_folder_ids}
            for f in self._all_folders:
                if f.id is None:
                    continue
                safe_name = f.name.replace("&", "&&")
                fb = QPushButton(f"● {safe_name}")
                fb.setObjectName("ChipButton")
                fb.setCheckable(True)
                fb.setChecked(f.id in sel_set)
                fb.setCursor(Qt.PointingHandCursor)
                fb.setStyleSheet(
                    f"QPushButton {{ border-color: {f.color}; }}"
                    f"QPushButton:checked {{ background-color: {f.color}; color: #0B0F17; font-weight: 700; }}"
                )
                fb.clicked.connect(lambda checked=False, fid=f.id: self._toggle_folder_chip(fid, checked))
                self._folder_chip_btns[f.id] = fb
                fld_flow.addWidget(fb)
            form.addWidget(fld_wrap)

        notes_lbl = QLabel("Ghi chú cá nhân")
        notes_lbl.setStyleSheet("font-size: 12px; color: #94A3B8; font-weight: 600;")
        form.addWidget(notes_lbl)
        self.notes_edit = QPlainTextEdit(game.notes if game else "")
        self.notes_edit.setFixedHeight(58)
        self.notes_edit.setPlaceholderText("Lưu phím tắt, vị trí save game, tiến độ...")
        form.addWidget(self.notes_edit)

        self.fav_check = QCheckBox("Đánh dấu là trò chơi Yêu thích (★)")
        self.fav_check.setChecked(bool(game.is_favorite) if game else False)
        form.addWidget(self.fav_check)

        # Companion Apps section
        comp_lbl = QLabel("Ứng dụng chạy kèm khi mở game (VD: MetaTFT, Discord...)")
        comp_lbl.setStyleSheet("font-size: 12px; color: #94A3B8; font-weight: 600; padding-top: 6px;")
        form.addWidget(comp_lbl)

        self._comp_list = QListWidget()
        self._comp_list.setFixedHeight(74)
        form.addWidget(self._comp_list)

        comp_btns = QHBoxLayout()
        btn_comp_scan = QPushButton("+ Quét App kèm")
        btn_comp_scan.setToolTip("Tự động tìm MetaTFT, Blitz, Porofessor, U.GG, Overwolf, Discord trên máy")
        btn_comp_scan.clicked.connect(lambda: self._add_companion_from_scan(btn_comp_scan))
        btn_comp_launcher = QPushButton("+ Từ Launcher")
        btn_comp_launcher.clicked.connect(lambda: self._add_companion_from_launcher(btn_comp_launcher))
        btn_comp_exe = QPushButton("+ .exe / .lnk...")
        btn_comp_exe.clicked.connect(self._add_companion_exe)
        self.chk_comp_autoclose = QCheckBox("Tự đóng khi thoát game")
        self.chk_comp_autoclose.toggled.connect(self._toggle_selected_companion_autoclose)
        btn_comp_rem = QPushButton("− Xóa")
        btn_comp_rem.clicked.connect(self._remove_companion_app)
        comp_btns.addWidget(btn_comp_scan)
        comp_btns.addWidget(btn_comp_launcher)
        comp_btns.addWidget(btn_comp_exe)
        comp_btns.addWidget(btn_comp_rem)
        comp_btns.addStretch()
        comp_btns.addWidget(self.chk_comp_autoclose)
        form.addLayout(comp_btns)
        self._comp_list.currentRowChanged.connect(self._sync_companion_checkbox)
        self._refresh_companion_list()

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # Bottom buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Lưu thay đổi" if self._editing else "+ Thêm vào thư viện")
        btn_save.setObjectName("PlayButton")
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        outer.addLayout(btn_row)

        self._refresh_cover_preview()

    def _refresh_cover_preview(self) -> None:
        path = self.cover_edit.text().strip()
        if path and Path(path).is_file():
            pm = QPixmap(path)
            if not pm.isNull():
                self._cover_preview.setPixmap(
                    pm.scaled(90, 126, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                )
                self._cover_preview.setStyleSheet("border-radius: 10px; border: 1px solid #334463;")
                return
        self._cover_preview.clear()
        self._cover_preview.setText("Chưa có\nảnh bìa")
        self._cover_preview.setStyleSheet(
            "background-color: #141C2B; border: 1px dashed #334463; border-radius: 10px; "
            "color: #64748B; font-size: 11px;"
        )

    def _pick_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn tệp thực thi hoặc lối tắt game",
            "",
            "Game Executable (*.exe *.lnk *.url);;Tất cả tệp (*.*)",
        )
        if not path:
            return
        p = Path(path)
        self.exe_edit.setText(str(p))
        if p.suffix.lower() == ".lnk":
            self.launch_type_combo.setCurrentIndex(self.launch_type_combo.findData("lnk"))
        elif p.suffix.lower() == ".exe":
            self.launch_type_combo.setCurrentIndex(self.launch_type_combo.findData("exe"))
            icon = extract_exe_icon(str(p), ICONS_DIR)
            if icon:
                self._icon_path = icon
        if not self.title_edit.text().strip():
            self.title_edit.setText(clean_game_title(p.parent.name if p.stem.lower() in ("game", "launcher", "start") else p.stem))
        if not self.install_dir_edit.text().strip():
            self.install_dir_edit.setText(str(p.parent))

    def _pick_install_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục cài đặt game")
        if folder:
            self.install_dir_edit.setText(folder)

    def _pick_save_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục Save Game")
        if folder:
            self.save_dir_edit.setText(folder)

    def _pick_shot_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục Ảnh chụp màn hình")
        if folder:
            self.shot_dir_edit.setText(folder)

    def _pick_cover(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Chọn ảnh bìa game", "", "Hình ảnh (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if path:
            cached = cache_image_copy(path, COVERS_DIR, max_size=(900, 1350), prefix="cover")
            self.cover_edit.setText(cached or path)

    def _pick_hero(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Chọn ảnh nền rộng", "", "Hình ảnh (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if path:
            cached = cache_image_copy(path, HEROES_DIR, max_size=(1920, 700), prefix="hero")
            self.hero_edit.setText(cached or path)

    def _find_online_art(self) -> None:
        dlg = ArtworkDialog(self.title_edit.text().strip(), self)
        if dlg.exec_() == QDialog.Accepted:
            if dlg.selected_cover:
                self.cover_edit.setText(dlg.selected_cover)
            if dlg.selected_hero:
                self.hero_edit.setText(dlg.selected_hero)

    def _refresh_companion_list(self) -> None:
        self._comp_list.clear()
        for app in self._companion_apps:
            name = str(app.get("name") or Path(app.get("path", "")).stem)
            tag = " [tự đóng]" if app.get("auto_close") else ""
            self._comp_list.addItem(QListWidgetItem(f"{name}{tag} — {app.get('path', '')}"))

    def _sync_companion_checkbox(self, row: int) -> None:
        if 0 <= row < len(self._companion_apps):
            self.chk_comp_autoclose.blockSignals(True)
            self.chk_comp_autoclose.setChecked(bool(self._companion_apps[row].get("auto_close", False)))
            self.chk_comp_autoclose.blockSignals(False)

    def _toggle_selected_companion_autoclose(self, checked: bool) -> None:
        row = self._comp_list.currentRow()
        if 0 <= row < len(self._companion_apps):
            self._companion_apps[row]["auto_close"] = checked
            self._refresh_companion_list()
            self._comp_list.setCurrentRow(row)

    def _add_companion_from_launcher(self, anchor_btn: QPushButton) -> None:
        exe_launchers = [l for l in self._available_launchers if (l.launch_type or "exe").lower() == "exe" and l.executable_path]
        if not exe_launchers:
            QMessageBox.information(self, "Chưa có Launcher .exe", "Hãy thêm Launcher trước hoặc bấm '+ Chọn .exe...'.")
            return
        menu = QMenu(self)
        for l in exe_launchers:
            act = QAction(l.name.replace("&", "&&"), menu)
            act.triggered.connect(
                lambda checked=False, nm=l.name, p=l.executable_path, a=l.launch_args: self._append_companion(nm, p, a)
            )
            menu.addAction(act)
        menu.exec_(anchor_btn.mapToGlobal(anchor_btn.rect().bottomLeft()))

    def _add_companion_from_scan(self, anchor_btn: QPushButton) -> None:
        from ...companion_apps import discover_installed_companions

        found = discover_installed_companions(existing_launchers=self._available_launchers)
        if not found:
            QMessageBox.information(
                self,
                "Không tìm thấy App kèm quen thuộc",
                "Không tự quét thấy MetaTFT / Blitz / Porofessor / Discord.\nBạn có thể bấm '+ .exe / .lnk...' để chọn thủ công!",
            )
            return
        menu = QMenu(self)
        for item in found:
            safe_nm = str(item["name"]).replace("&", "&&")
            act = QAction(safe_nm, menu)
            act.triggered.connect(
                lambda checked=False, nm=item["name"], p=item["path"], a=item.get("args", ""): self._append_companion(nm, p, a)
            )
            menu.addAction(act)
        menu.exec_(anchor_btn.mapToGlobal(anchor_btn.rect().bottomLeft()))

    def _add_companion_exe(self) -> None:
        from ...companion_apps import resolve_companion_file

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn ứng dụng chạy kèm (.exe hoặc lối tắt .lnk như MetaTFT)",
            "",
            "Ứng dụng & Lối tắt (*.exe *.lnk);;Tất cả tệp (*.*)",
        )
        if path:
            resolved = resolve_companion_file(path)
            if resolved:
                self._append_companion(resolved["name"], resolved["path"], resolved.get("args", ""))

    def _append_companion(self, name: str, path: str, args: str) -> None:
        from ...companion_apps import companion_dedup_key

        new_key = companion_dedup_key({"path": path, "args": args})
        if any(companion_dedup_key(c) == new_key for c in self._companion_apps):
            return
        self._companion_apps.append(
            {"name": name, "path": path, "args": args, "auto_close": self.chk_comp_autoclose.isChecked()}
        )
        self._refresh_companion_list()
        self._comp_list.setCurrentRow(len(self._companion_apps) - 1)

    def _remove_companion_app(self) -> None:
        row = self._comp_list.currentRow()
        if 0 <= row < len(self._companion_apps):
            self._companion_apps.pop(row)
            self._refresh_companion_list()

    def _toggle_folder_chip(self, folder_id: int, checked: bool) -> None:
        if checked:
            if folder_id not in self.selected_folder_ids:
                self.selected_folder_ids.append(folder_id)
        else:
            self.selected_folder_ids = [fid for fid in self.selected_folder_ids if fid != folder_id]

    def _toggle_tag_chip(self, tag: str, checked: bool) -> None:
        current = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        if checked:
            if tag.lower() not in {x.lower() for x in current}:
                current.append(tag)
        else:
            current = [x for x in current if x.lower() != tag.lower()]
        self.tags_edit.setText(", ".join(current))

    def _on_save(self) -> None:
        title = self.title_edit.text().strip()
        exe = self.exe_edit.text().strip()
        if not title:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập tên trò chơi.")
            self.title_edit.setFocus()
            return
        if not exe:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng chọn đường dẫn khởi chạy game.")
            self.exe_edit.setFocus()
            return

        tags = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        ltype = str(self.launch_type_combo.currentData())
        inst_dir = self.install_dir_edit.text().strip()
        work_dir = inst_dir if inst_dir and Path(inst_dir).is_dir() else (
            str(Path(exe).parent) if ltype == "exe" and Path(exe).is_file() else ""
        )

        # Ensure icon extracted for .exe games
        if ltype == "exe" and not self._icon_path and Path(exe).is_file():
            self._icon_path = extract_exe_icon(exe, ICONS_DIR) or ""

        if self._source_game is not None:
            g = self._source_game
            g.title = title
            g.sort_title = title.lower()
            g.platform = str(self.platform_combo.currentData())
            g.launch_type = ltype
            g.executable_path = exe
            g.launch_args = self.args_edit.text().strip()
            g.working_dir = work_dir
            g.install_dir = inst_dir
            g.cover_path = self.cover_edit.text().strip()
            g.hero_path = self.hero_edit.text().strip()
            g.icon_path = self._icon_path
            g.tags = tags
            g.notes = self.notes_edit.toPlainText()
            g.is_favorite = self.fav_check.isChecked()
            g.completion_status = str(self.status_combo.currentData() or "none")
            g.cpu_priority = str(self.cpu_prio_combo.currentData() or "normal")
            g.companion_apps = list(self._companion_apps)
            g.save_dir = self.save_dir_edit.text().strip()
            g.screenshots_dir = self.shot_dir_edit.text().strip()
            self.result_game = g
        else:
            self.result_game = Game(
                title=title,
                sort_title=title.lower(),
                platform=str(self.platform_combo.currentData()),
                launch_type=ltype,
                executable_path=exe,
                launch_args=self.args_edit.text().strip(),
                working_dir=work_dir,
                install_dir=inst_dir,
                cover_path=self.cover_edit.text().strip(),
                hero_path=self.hero_edit.text().strip(),
                icon_path=self._icon_path,
                tags=tags,
                notes=self.notes_edit.toPlainText(),
                is_favorite=self.fav_check.isChecked(),
                completion_status=str(self.status_combo.currentData() or "none"),
                cpu_priority=str(self.cpu_prio_combo.currentData() or "normal"),
                companion_apps=list(self._companion_apps),
                save_dir=self.save_dir_edit.text().strip(),
                screenshots_dir=self.shot_dir_edit.text().strip(),
            )
        self.accept()
