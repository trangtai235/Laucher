from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...database import GameDatabase
from ...icon_extractor import load_safe_pixmap
from ...models import Game
from ...save_backup import (
    backup_game_save,
    get_save_backups_dir,
    list_game_save_backups,
    restore_game_save,
    suggest_save_folders,
)
from ...supabase_sync import SupabaseSyncClient, load_session_from_db
from ...utils import open_folder_in_explorer
from ..theme import get_current_theme


class _CloudSaveWorker(QThread):
    done = pyqtSignal(str, bool, str, object)  # action, ok, message, path_or_none

    def __init__(self, action: str, db: GameDatabase, game: Game, zip_path: Optional[Path] = None, dest_dir: Optional[Path] = None):
        super().__init__()
        self._action = action
        self._db = db
        self._game = game
        self._zip_path = zip_path
        self._dest_dir = dest_dir

    def run(self):
        client = SupabaseSyncClient()
        try:
            if self._action == "upload":
                zp = self._zip_path
                if zp is None:
                    ok_bak, msg_bak, created = backup_game_save(self._game)
                    if not ok_bak or created is None:
                        self.done.emit("upload", False, msg_bak, None)
                        return
                    zp = created
                ok, msg = client.upload_game_save_zip(self._db, self._game, zp)
                self.done.emit("upload", ok, msg, str(zp) if ok else None)
            elif self._action == "download":
                dest = self._dest_dir or (get_save_backups_dir() / f"game_{self._game.id}")
                ok, msg, out_p = client.download_game_save_zip(self._db, self._game, dest)
                self.done.emit("download", ok, msg, str(out_p) if out_p else None)
            elif self._action == "delete":
                ok, msg = client.delete_game_save_zip(self._db, self._game)
                self.done.emit("delete", ok, msg, None)
        except Exception as exc:
            self.done.emit(self._action, False, str(exc), None)
        finally:
            client.close()


class _ImageLightboxDialog(QDialog):
    def __init__(self, image_path: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(image_path.name)
        self.resize(960, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignCenter)
        pm = load_safe_pixmap(str(image_path))
        if pm is not None:
            lbl.setPixmap(pm.scaled(920, 540, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            lbl.setText("Không thể đọc ảnh này.")
        lay.addWidget(lbl, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel(str(image_path)))
        row.addStretch()
        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.accept)
        row.addWidget(btn_close)
        lay.addLayout(row)


class GameExtrasDialog(QDialog):
    game_paths_changed = pyqtSignal(int, str, str)  # game_id, save_dir, screenshots_dir

    def __init__(self, db: GameDatabase, game: Game, initial_tab: int = 0, parent=None):
        super().__init__(parent)
        self.db = db
        self.game = game
        self._cloud_worker: Optional[_CloudSaveWorker] = None

        self.setWindowTitle(f"Save Game & Ảnh chụp — {game.title}")
        self.resize(720, 540)
        self.setMinimumSize(600, 460)
        theme = get_current_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        hdr = QLabel(f"{game.title} — Save Game & Ảnh chụp màn hình")
        hdr.setStyleSheet(f"font-size: 17px; font-weight: 800; color: {theme['text_primary']};")
        root.addWidget(hdr)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_saves_tab(), "Sao lưu Save Game")
        self.tabs.addTab(self._build_screenshots_tab(), "Ảnh chụp màn hình")
        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)
        root.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        root.addLayout(footer)

        self._refresh_backups()
        self._refresh_screenshots()

    def _build_saves_tab(self) -> QWidget:
        theme = get_current_theme()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        card = QFrame()
        card.setObjectName("MonitorCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        lbl = QLabel("THƯ MỤC SAVE GAME (TỰ NÉN ZIP GIỮ 5 BẢN GẦN NHẤT)")
        lbl.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {theme['text_muted']};")
        cl.addWidget(lbl)

        row = QHBoxLayout()
        self.save_dir_edit = QLineEdit(self.game.save_dir or "")
        self.save_dir_edit.setPlaceholderText("Chọn thư mục chứa file save của game...")
        btn_pick = QPushButton("Chọn...")
        btn_pick.clicked.connect(self._pick_save_dir)
        row.addWidget(self.save_dir_edit, 1)
        row.addWidget(btn_pick)
        cl.addLayout(row)

        suggestions = suggest_save_folders(self.game.title)
        if suggestions:
            sug_row = QHBoxLayout()
            sug_row.setSpacing(6)
            for slbl, spath in suggestions[:3]:
                cb = QPushButton(slbl[:28])
                cb.setObjectName("ChipButton")
                cb.setCursor(Qt.PointingHandCursor)
                cb.clicked.connect(lambda checked=False, p=spath: self._set_save_dir(p))
                sug_row.addWidget(cb)
            sug_row.addStretch()
            cl.addLayout(sug_row)

        act = QHBoxLayout()
        act.setSpacing(8)
        btn_backup = QPushButton("Sao lưu ngay")
        btn_backup.setObjectName("PlayButton")
        btn_backup.setCursor(Qt.PointingHandCursor)
        btn_backup.setFixedHeight(36)
        btn_backup.setStyleSheet("padding: 4px 16px; font-size: 13px;")
        btn_backup.clicked.connect(self._backup_now)
        btn_open_bak = QPushButton("Mở thư mục Backup")
        btn_open_bak.setObjectName("SecondaryButton")
        btn_open_bak.setCursor(Qt.PointingHandCursor)
        btn_open_bak.setFixedHeight(36)
        btn_open_bak.setStyleSheet("padding: 4px 14px; font-size: 12px;")
        btn_open_bak.clicked.connect(self._open_backup_folder)
        act.addWidget(btn_backup)
        act.addWidget(btn_open_bak)
        act.addStretch()
        cl.addLayout(act)

        cloud_row = QHBoxLayout()
        cloud_row.setContentsMargins(0, 6, 0, 2)
        cloud_row.setSpacing(8)
        signed_in = load_session_from_db(self.db) is not None
        self._btn_cloud_push = QPushButton("Đẩy Save lên Cloud")
        self._btn_cloud_push.setObjectName("AccentButton")
        self._btn_cloud_push.setCursor(Qt.PointingHandCursor)
        self._btn_cloud_push.setFixedHeight(34)
        self._btn_cloud_push.setStyleSheet("padding: 4px 13px; font-size: 12px;")
        self._btn_cloud_push.setEnabled(signed_in)
        self._btn_cloud_push.clicked.connect(self._cloud_upload_save)
        self._btn_cloud_pull = QPushButton("Tải Save từ Cloud")
        self._btn_cloud_pull.setObjectName("SecondaryButton")
        self._btn_cloud_pull.setCursor(Qt.PointingHandCursor)
        self._btn_cloud_pull.setFixedHeight(34)
        self._btn_cloud_pull.setStyleSheet("padding: 4px 13px; font-size: 12px;")
        self._btn_cloud_pull.setEnabled(signed_in)
        self._btn_cloud_pull.clicked.connect(self._cloud_download_save)
        self._btn_cloud_del = QPushButton("Xóa Save Cloud")
        self._btn_cloud_del.setObjectName("DangerButton")
        self._btn_cloud_del.setCursor(Qt.PointingHandCursor)
        self._btn_cloud_del.setFixedHeight(34)
        self._btn_cloud_del.setStyleSheet("padding: 4px 13px; font-size: 12px;")
        self._btn_cloud_del.setEnabled(signed_in)
        self._btn_cloud_del.clicked.connect(self._cloud_delete_save)
        tip = (
            "Sao lưu/khôi phục file save ZIP (tối đa 5 MB gói Free) qua Supabase Storage"
            if signed_in
            else "Đăng nhập tài khoản Nexus để sao lưu Save lên Cloud (tối đa 5 MB)"
        )
        self._btn_cloud_push.setToolTip(tip)
        self._btn_cloud_pull.setToolTip(tip)
        self._btn_cloud_del.setToolTip(tip)
        cloud_row.addWidget(self._btn_cloud_push)
        cloud_row.addWidget(self._btn_cloud_pull)
        cloud_row.addWidget(self._btn_cloud_del)
        cloud_row.addStretch()
        cl.addLayout(cloud_row)

        self._cloud_save_status = QLabel(
            "Lưu trữ Cloud gói Free: tối đa 5 MB mỗi game." if signed_in else "Đăng nhập để dùng Cloud Save (≤ 5 MB)."
        )
        self._cloud_save_status.setWordWrap(True)
        self._cloud_save_status.setStyleSheet(f"font-size: 11px; color: {theme['text_muted']};")
        cl.addWidget(self._cloud_save_status)
        lay.addWidget(card)

        list_card = QFrame()
        list_card.setObjectName("MonitorCard")
        ll = QVBoxLayout(list_card)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)
        lt = QLabel("CÁC BẢN SAO LƯU ĐÃ LƯU")
        lt.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {theme['text_muted']};")
        ll.addWidget(lt)

        self._backup_list = QListWidget()
        self._backup_list.setStyleSheet(
            f"QListWidget {{ background-color: {theme['bg']}; border: 1px solid {theme['border']}; border-radius: 9px; padding: 4px; }}"
            f"QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}"
        )
        ll.addWidget(self._backup_list, 1)

        rrow = QHBoxLayout()
        rrow.addStretch()
        self._btn_restore = QPushButton("Khôi phục bản đang chọn")
        self._btn_restore.setObjectName("AccentButton")
        self._btn_restore.setCursor(Qt.PointingHandCursor)
        self._btn_restore.clicked.connect(self._restore_selected)
        rrow.addWidget(self._btn_restore)
        ll.addLayout(rrow)
        lay.addWidget(list_card, 1)
        return page

    def _build_screenshots_tab(self) -> QWidget:
        theme = get_current_theme()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.shot_dir_edit = QLineEdit(self.game.screenshots_dir or "")
        self.shot_dir_edit.setPlaceholderText("Chọn thư mục chứa ảnh chụp màn hình game...")
        btn_pick = QPushButton("Chọn...")
        btn_pick.clicked.connect(self._pick_shot_dir)
        btn_cap = QPushButton("Gợi ý Videos\\Captures")
        btn_cap.setObjectName("ChipButton")
        btn_cap.setCursor(Qt.PointingHandCursor)
        btn_cap.clicked.connect(self._use_default_captures)
        btn_open = QPushButton("Mở thư mục")
        btn_open.setObjectName("SecondaryButton")
        btn_open.clicked.connect(lambda: open_folder_in_explorer(self.shot_dir_edit.text().strip()))
        top.addWidget(self.shot_dir_edit, 1)
        top.addWidget(btn_pick)
        top.addWidget(btn_cap)
        top.addWidget(btn_open)
        lay.addLayout(top)

        self._shot_status = QLabel("")
        self._shot_status.setStyleSheet(f"font-size: 12px; color: {theme['text_secondary']};")
        lay.addWidget(self._shot_status)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._shot_host = QWidget()
        self._shot_grid = QGridLayout(self._shot_host)
        self._shot_grid.setSpacing(10)
        scroll.setWidget(self._shot_host)
        lay.addWidget(scroll, 1)
        return page

    def _save_paths(self) -> None:
        self.game.save_dir = self.save_dir_edit.text().strip()
        self.game.screenshots_dir = self.shot_dir_edit.text().strip()
        self.db.update_game(self.game)
        if self.game.id is not None:
            self.game_paths_changed.emit(self.game.id, self.game.save_dir, self.game.screenshots_dir)

    def _set_save_dir(self, path_str: str) -> None:
        self.save_dir_edit.setText(path_str)
        self._save_paths()

    def _pick_save_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục Save Game")
        if folder:
            self._set_save_dir(folder)

    def _backup_now(self) -> None:
        self._save_paths()
        cloud_dir_raw = str(self.db.get_setting("cloud_sync_dir", "") or "").strip()
        cloud_p = Path(cloud_dir_raw) if (cloud_dir_raw and self.db.get_setting("cloud_sync_enabled", False)) else None
        ok, msg, _ = backup_game_save(self.game, cloud_sync_dir=cloud_p)
        if ok:
            QMessageBox.information(self, "Sao lưu thành công", msg)
            self._refresh_backups()
        else:
            QMessageBox.warning(self, "Không thể sao lưu", msg)

    def _cloud_upload_save(self) -> None:
        if self._cloud_worker is not None and self._cloud_worker.isRunning():
            return
        self._save_paths()
        it = self._backup_list.currentItem()
        selected_zip = Path(str(it.data(Qt.UserRole))) if (it is not None and it.data(Qt.UserRole)) else None
        if selected_zip is None and not self.game.save_dir:
            QMessageBox.warning(self, "Thiếu thư mục Save", "Vui lòng chọn thư mục Save Game trước.")
            return
        self._btn_cloud_push.setEnabled(False)
        self._btn_cloud_pull.setEnabled(False)
        self._btn_cloud_del.setEnabled(False)
        self._cloud_save_status.setStyleSheet("font-size: 11px; color: #38BDF8;")
        self._cloud_save_status.setText("Đang đẩy Save lên Cloud...")
        self._cloud_worker = _CloudSaveWorker("upload", self.db, self.game, zip_path=selected_zip)
        self._cloud_worker.done.connect(self._on_cloud_save_done)
        self._cloud_worker.start()

    def _cloud_download_save(self) -> None:
        if self._cloud_worker is not None and self._cloud_worker.isRunning():
            return
        self._save_paths()
        self._btn_cloud_push.setEnabled(False)
        self._btn_cloud_pull.setEnabled(False)
        self._btn_cloud_del.setEnabled(False)
        self._cloud_save_status.setStyleSheet("font-size: 11px; color: #38BDF8;")
        self._cloud_save_status.setText("Đang tải Save từ Cloud...")
        dest = get_save_backups_dir() / f"game_{self.game.id}" if self.game.id is not None else get_save_backups_dir()
        self._cloud_worker = _CloudSaveWorker("download", self.db, self.game, dest_dir=dest)
        self._cloud_worker.done.connect(self._on_cloud_save_done)
        self._cloud_worker.start()

    def _cloud_delete_save(self) -> None:
        if self._cloud_worker is not None and self._cloud_worker.isRunning():
            return
        ans = QMessageBox.question(
            self,
            "Xóa Save trên Cloud",
            f"Xóa bản sao lưu Save trên Cloud của '{self.game.title}'?\n(Các bản backup trên máy này vẫn được giữ nguyên.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self._btn_cloud_push.setEnabled(False)
        self._btn_cloud_pull.setEnabled(False)
        self._btn_cloud_del.setEnabled(False)
        self._cloud_save_status.setStyleSheet("font-size: 11px; color: #38BDF8;")
        self._cloud_save_status.setText("Đang xóa Save trên Cloud...")
        self._cloud_worker = _CloudSaveWorker("delete", self.db, self.game)
        self._cloud_worker.done.connect(self._on_cloud_save_done)
        self._cloud_worker.start()

    def _on_cloud_save_done(self, action: str, ok: bool, msg: str, path_str) -> None:
        signed_in = load_session_from_db(self.db) is not None
        self._btn_cloud_push.setEnabled(signed_in)
        self._btn_cloud_pull.setEnabled(signed_in)
        self._btn_cloud_del.setEnabled(signed_in)
        self._cloud_save_status.setStyleSheet(f"font-size: 11px; color: {'#34D399' if ok else '#FCA5A5'};")
        self._cloud_save_status.setText(msg)
        if action == "upload" and ok:
            self._refresh_backups()
        elif action == "download" and ok and path_str:
            target = self.save_dir_edit.text().strip()
            if target:
                ans = QMessageBox.question(
                    self,
                    "Khôi phục Save từ Cloud",
                    f"{msg}\nGiải nén & ghi đè vào:\n{target}?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans == QMessageBox.Yes:
                    r_ok, r_msg = restore_game_save(Path(str(path_str)), Path(target))
                    if r_ok:
                        QMessageBox.information(self, "Khôi phục thành công", r_msg)
                    else:
                        QMessageBox.warning(self, "Khôi phục thất bại", r_msg)

    def _open_backup_folder(self) -> None:
        if self.game.id is None:
            return
        d = get_save_backups_dir() / f"game_{self.game.id}"
        d.mkdir(parents=True, exist_ok=True)
        open_folder_in_explorer(str(d))

    def _refresh_backups(self) -> None:
        self._backup_list.clear()
        if self.game.id is None:
            return
        items = list_game_save_backups(self.game.id)
        if not items:
            empty = QListWidgetItem("(Chưa có bản sao lưu Save nào)")
            empty.setFlags(Qt.NoItemFlags)
            self._backup_list.addItem(empty)
            self._btn_restore.setEnabled(False)
            return
        for rec in items:
            sz_kb = rec["size"] / 1024
            it = QListWidgetItem(f"{rec['created']}   —   {rec['name']}   ({sz_kb:.1f} KB)")
            it.setData(Qt.UserRole, str(rec["path"]))
            self._backup_list.addItem(it)
        self._backup_list.setCurrentRow(0)
        self._btn_restore.setEnabled(True)

    def _restore_selected(self) -> None:
        it = self._backup_list.currentItem()
        if it is None or not it.data(Qt.UserRole):
            return
        target = self.save_dir_edit.text().strip()
        if not target:
            QMessageBox.warning(self, "Thiếu thư mục Save", "Vui lòng chọn thư mục Save đích trước khi khôi phục.")
            return
        zp = Path(str(it.data(Qt.UserRole)))
        ans = QMessageBox.question(
            self,
            "Khôi phục Save Game",
            f"Ghi đè bản sao lưu '{zp.name}' vào:\n{target}?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            ok, msg = restore_game_save(zp, Path(target))
            if ok:
                QMessageBox.information(self, "Khôi phục xong", msg)
            else:
                QMessageBox.warning(self, "Khôi phục thất bại", msg)

    def _pick_shot_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục Ảnh chụp màn hình")
        if folder:
            self.shot_dir_edit.setText(folder)
            self._save_paths()
            self._refresh_screenshots()

    def _use_default_captures(self) -> None:
        cap = Path.home() / "Videos" / "Captures"
        if cap.is_dir():
            self.shot_dir_edit.setText(str(cap))
            self._save_paths()
            self._refresh_screenshots()
        else:
            QMessageBox.information(self, "Không tìm thấy", f"Không tìm thấy thư mục mặc định:\n{cap}")

    def _refresh_screenshots(self) -> None:
        while self._shot_grid.count():
            item = self._shot_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        raw = self.shot_dir_edit.text().strip()
        if not raw or not Path(raw).is_dir():
            self._shot_status.setText("Chưa chọn thư mục ảnh chụp hợp lệ.")
            return
        imgs = [
            p for p in Path(raw).iterdir()
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp")
        ]
        imgs.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        if not imgs:
            self._shot_status.setText("Không tìm thấy ảnh nào trong thư mục này.")
            return
        self._shot_status.setText(f"Đang hiển thị {min(24, len(imgs))}/{len(imgs)} ảnh mới nhất (bấm vào ảnh để phóng to).")
        cols = 3
        for idx, fp in enumerate(imgs[:24]):
            btn = QPushButton()
            btn.setFixedSize(204, 124)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(fp.name)
            btn.setStyleSheet("QPushButton { background-color: #0B0F17; border: 1px solid #263152; border-radius: 8px; padding: 2px; }")
            pm = load_safe_pixmap(str(fp))
            if pm is not None:
                btn.setIconSize(btn.size())
                btn.setIcon(QIcon(pm.scaled(198, 118, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)))
            else:
                btn.setText(fp.name[:16])
            btn.clicked.connect(lambda checked=False, p=fp: _ImageLightboxDialog(p, self).exec_())
            self._shot_grid.addWidget(btn, idx // cols, idx % cols)

    def _stop_cloud_worker(self) -> None:
        if self._cloud_worker is not None and self._cloud_worker.isRunning():
            self._cloud_worker.wait(2500)

    def reject(self) -> None:
        self._stop_cloud_worker()
        super().reject()

    def closeEvent(self, event) -> None:
        self._stop_cloud_worker()
        super().closeEvent(event)
