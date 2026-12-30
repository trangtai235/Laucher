from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ...config import ICONS_DIR, LAUNCHER_ACCENT_PRESETS, LAUNCHER_CATEGORIES
from ...icon_extractor import cache_image_copy, extract_exe_icon, load_safe_pixmap
from ...models import GameLauncherApp
from ...utils import clean_game_title


class LauncherEditorDialog(QDialog):
    def __init__(self, launcher: Optional[GameLauncherApp] = None, parent=None):
        super().__init__(parent)
        self._source = launcher
        self._editing = launcher is not None
        self.result_launcher: Optional[GameLauncherApp] = None
        self._icon_path = launcher.icon_path if launcher else ""
        self._accent_color = launcher.accent_color if launcher else LAUNCHER_ACCENT_PRESETS[0]

        self.setWindowTitle("Chỉnh sửa trình khởi chạy" if self._editing else "Thêm trình khởi chạy game khác")
        self.resize(560, 520)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(14)

        hdr = QLabel("Chỉnh sửa Launcher" if self._editing else "Thêm Launcher / Cửa hàng Game / Giả lập")
        hdr.setStyleSheet("font-size: 17px; font-weight: 800; color: #F8FAFC;")
        outer.addWidget(hdr)

        # Icon preview row
        prev_row = QHBoxLayout()
        prev_row.setSpacing(14)
        self._icon_preview = QLabel()
        self._icon_preview.setFixedSize(64, 64)
        self._icon_preview.setAlignment(Qt.AlignCenter)
        prev_row.addWidget(self._icon_preview)

        icon_meta = QVBoxLayout()
        icon_meta.setSpacing(6)
        hint = QLabel("Chọn tệp .exe sẽ tự động trích xuất logo gốc. Bạn cũng có thể tự chọn ảnh icon khác.")
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size: 12px; color: #A8B3CF;")
        icon_meta.addWidget(hint)
        btn_pick_icon = QPushButton("Chọn ảnh icon...")
        btn_pick_icon.setFixedWidth(150)
        btn_pick_icon.clicked.connect(self._pick_icon)
        icon_meta.addWidget(btn_pick_icon)
        prev_row.addLayout(icon_meta, 1)
        outer.addLayout(prev_row)

        fl = QFormLayout()
        fl.setSpacing(10)

        self.name_edit = QLineEdit(launcher.name if launcher else "")
        self.name_edit.setPlaceholderText("Ví dụ: Steam, Garena, BlueStacks, Discord, PCSX2...")
        fl.addRow("Tên Launcher *", self.name_edit)

        self.cat_combo = QComboBox()
        for k, label in LAUNCHER_CATEGORIES.items():
            self.cat_combo.addItem(label, k)
        if launcher:
            idx = self.cat_combo.findData(launcher.category)
            if idx >= 0:
                self.cat_combo.setCurrentIndex(idx)
        fl.addRow("Phân loại", self.cat_combo)

        self.ltype_combo = QComboBox()
        self.ltype_combo.addItem("Tệp thực thi (.exe)", "exe")
        self.ltype_combo.addItem("Lối tắt Windows (.lnk)", "lnk")
        self.ltype_combo.addItem("Đường dẫn URI (steam://, ...)", "uri")
        self.ltype_combo.addItem("Ứng dụng Xbox / UWP", "uwp")
        if launcher:
            idx = self.ltype_combo.findData(launcher.launch_type)
            if idx >= 0:
                self.ltype_combo.setCurrentIndex(idx)
        fl.addRow("Kiểu khởi chạy", self.ltype_combo)

        exe_row = QHBoxLayout()
        self.exe_edit = QLineEdit(launcher.executable_path if launcher else "")
        self.exe_edit.setPlaceholderText(r"C:\Program Files\...\Launcher.exe")
        btn_browse = QPushButton("Chọn tệp...")
        btn_browse.clicked.connect(self._pick_exe)
        exe_row.addWidget(self.exe_edit, 1)
        exe_row.addWidget(btn_browse)
        fl.addRow("Đường dẫn *", exe_row)

        self.args_edit = QLineEdit(launcher.launch_args if launcher else "")
        self.args_edit.setPlaceholderText("Tùy chọn: vd --processStart Discord.exe")
        fl.addRow("Tham số chạy", self.args_edit)

        # Accent color swatches
        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(8)
        self._swatch_btns: list[tuple[str, QPushButton]] = []
        for col in LAUNCHER_ACCENT_PRESETS:
            sb = QPushButton()
            sb.setFixedSize(26, 26)
            sb.setCursor(Qt.PointingHandCursor)
            sb.clicked.connect(lambda checked=False, c=col: self._set_accent(c))
            swatch_row.addWidget(sb)
            self._swatch_btns.append((col, sb))
        swatch_row.addStretch()
        fl.addRow("Màu điểm nhấn", swatch_row)

        outer.addLayout(fl)

        self.pin_check = QCheckBox("Ghim lên thanh Trình khởi chạy nhanh ở màn hình chính")
        self.pin_check.setChecked(True if not launcher else bool(launcher.is_pinned))
        outer.addWidget(self.pin_check)

        outer.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Lưu thay đổi" if self._editing else "+ Thêm Launcher")
        btn_save.setObjectName("PlayButton")
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        outer.addLayout(btn_row)

        self._sync_swatches()
        self._refresh_icon_preview()

    def _set_accent(self, color: str) -> None:
        self._accent_color = color
        self._sync_swatches()
        self._refresh_icon_preview()

    def _sync_swatches(self) -> None:
        for col, btn in self._swatch_btns:
            is_sel = col.lower() == self._accent_color.lower()
            border = "2.5px solid #FFFFFF" if is_sel else "1px solid #334463"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {col}; border: {border}; border-radius: 13px; padding: 0; }}"
            )

    def _refresh_icon_preview(self) -> None:
        pm = load_safe_pixmap(self._icon_path)
        if pm is not None:
            self._icon_preview.clear()
            self._icon_preview.setPixmap(pm.scaled(48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self._icon_preview.setStyleSheet(
                f"background-color: #151B30; border: 1.5px solid {self._accent_color}; border-radius: 14px;"
            )
        else:
            self._icon_preview.clear()
            initial = (self.name_edit.text().strip() or "L")[:1].upper()
            self._icon_preview.setText(initial)
            self._icon_preview.setStyleSheet(
                f"background-color: #151B30; border: 1.5px solid {self._accent_color}; border-radius: 14px; "
                f"color: {self._accent_color}; font-size: 24px; font-weight: 800;"
            )

    def _pick_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn tệp thực thi Launcher",
            "",
            "Chương trình / Lối tắt (*.exe *.lnk);;Tất cả tệp (*.*)",
        )
        if not path:
            return
        p = Path(path)
        self.exe_edit.setText(str(p))
        if p.suffix.lower() == ".lnk":
            self.ltype_combo.setCurrentIndex(self.ltype_combo.findData("lnk"))
        else:
            self.ltype_combo.setCurrentIndex(self.ltype_combo.findData("exe"))
            icon = extract_exe_icon(str(p), ICONS_DIR)
            if icon:
                self._icon_path = icon
        if not self.name_edit.text().strip():
            self.name_edit.setText(clean_game_title(p.stem))
        self._refresh_icon_preview()

    def _pick_icon(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Chọn biểu tượng Launcher", "", "Hình ảnh / Icon (*.png *.jpg *.jpeg *.webp *.ico)"
        )
        if not path:
            return
        if path.lower().endswith(".ico"):
            ext = extract_exe_icon(path, ICONS_DIR)
            self._icon_path = ext or path
        else:
            cached = cache_image_copy(path, ICONS_DIR, max_size=(256, 256), prefix="launcher", preserve_alpha=True)
            self._icon_path = cached or path
        self._refresh_icon_preview()

    def _on_save(self) -> None:
        name = self.name_edit.text().strip()
        exe = self.exe_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập tên Launcher.")
            self.name_edit.setFocus()
            return
        if not exe:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng chọn đường dẫn khởi chạy.")
            self.exe_edit.setFocus()
            return

        ltype = str(self.ltype_combo.currentData())
        wdir = str(Path(exe).parent) if ltype == "exe" and Path(exe).is_file() else ""
        if ltype == "exe" and not self._icon_path and Path(exe).is_file():
            self._icon_path = extract_exe_icon(exe, ICONS_DIR) or ""

        if self._source is not None:
            app = self._source
            app.name = name
            app.category = str(self.cat_combo.currentData())
            app.launch_type = ltype
            app.executable_path = exe
            app.launch_args = self.args_edit.text().strip()
            app.working_dir = wdir or app.working_dir
            app.icon_path = self._icon_path
            app.accent_color = self._accent_color
            app.is_pinned = self.pin_check.isChecked()
            self.result_launcher = app
        else:
            self.result_launcher = GameLauncherApp(
                name=name,
                category=str(self.cat_combo.currentData()),
                launch_type=ltype,
                executable_path=exe,
                launch_args=self.args_edit.text().strip(),
                working_dir=wdir,
                icon_path=self._icon_path,
                accent_color=self._accent_color,
                is_pinned=self.pin_check.isChecked(),
            )
        self.accept()
