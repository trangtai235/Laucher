import os
import tempfile
import webbrowser
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from ... import APP_VERSION, GITHUB_RELEASES_URL
from ...config import APP_ROOT, IS_FROZEN, IS_PORTABLE
from ...updater import (
    ReleaseInfo,
    apply_installer_update,
    apply_portable_update,
    check_latest_release,
    download_release_file,
    fetch_sha256sums,
    git_pull_update,
    is_git_checkout,
    is_newer_version,
    verify_file_sha256,
)


class _CheckWorker(QThread):
    done = pyqtSignal(object)  # ReleaseInfo | None
    failed = pyqtSignal(str)

    def run(self):
        try:
            self.done.emit(check_latest_release())
        except Exception as exc:
            self.failed.emit(str(exc))


class _DownloadWorker(QThread):
    progress = pyqtSignal(int, int)  # downloaded, total
    status = pyqtSignal(str)
    done = pyqtSignal(bool, str)     # ok, path_or_error

    def __init__(self, url: str, filename: str, sha256_url: str):
        super().__init__()
        self.url = url
        self.filename = filename
        self.sha256_url = sha256_url

    def run(self):
        try:
            dest = Path(tempfile.gettempdir()) / self.filename
            self.status.emit(f"Đang tải {self.filename}...")
            download_release_file(
                self.url,
                dest,
                progress_cb=lambda d, t: self.progress.emit(d, t),
                cancel_check=self.isInterruptionRequested,
            )
            if self.sha256_url:
                self.status.emit("Đang kiểm tra chữ ký toàn vẹn SHA256...")
                sums = fetch_sha256sums(self.sha256_url)
                expected = sums.get(self.filename.lower())
                if expected and not verify_file_sha256(dest, expected):
                    try:
                        dest.unlink()
                    except OSError:
                        pass
                    self.done.emit(False, "Mã SHA256 không khớp! Tệp tải về đã bị hủy để đảm bảo an toàn.")
                    return
            self.done.emit(True, str(dest))
        except Exception as exc:
            self.done.emit(False, str(exc))


class _GitPullWorker(QThread):
    done = pyqtSignal(bool, str)

    def run(self):
        ok, msg = git_pull_update(APP_ROOT)
        self.done.emit(ok, msg)


class UpdateDialog(QDialog):
    restart_requested = pyqtSignal()

    def __init__(
        self,
        release_info: Optional[ReleaseInfo] = None,
        auto_check: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self._release: Optional[ReleaseInfo] = release_info
        self._check_worker: Optional[_CheckWorker] = None
        self._dl_worker: Optional[_DownloadWorker] = None
        self._git_worker: Optional[_GitPullWorker] = None

        self.setWindowTitle("Cập nhật — Nexus Game Launcher")
        self.resize(560, 440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        self._title_lbl = QLabel(f"Kiểm tra cập nhật (hiện tại: v{APP_VERSION})")
        self._title_lbl.setStyleSheet("font-size: 17px; font-weight: 800; color: #F8FAFC;")
        layout.addWidget(self._title_lbl)

        self._status_lbl = QLabel("Đang kết nối GitHub Releases...")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet("font-size: 13px; color: #A8B3CF;")
        layout.addWidget(self._status_lbl)

        self._notes_edit = QPlainTextEdit()
        self._notes_edit.setReadOnly(True)
        self._notes_edit.setPlaceholderText("Ghi chú phát hành (Release Notes) sẽ hiển thị ở đây...")
        layout.addWidget(self._notes_edit, 1)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.hide()
        layout.addWidget(self._progress)

        # Action row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self._btn_github = QPushButton("Mở trang GitHub Release")
        self._btn_github.setObjectName("SecondaryButton")
        self._btn_github.setCursor(Qt.PointingHandCursor)
        self._btn_github.clicked.connect(self._open_github)
        btn_row.addWidget(self._btn_github)

        btn_row.addStretch()

        self._btn_git_pull = QPushButton("Cập nhật mã nguồn (git pull)")
        self._btn_git_pull.setObjectName("AccentButton")
        self._btn_git_pull.setCursor(Qt.PointingHandCursor)
        self._btn_git_pull.clicked.connect(self._run_git_pull)
        self._btn_git_pull.hide()
        btn_row.addWidget(self._btn_git_pull)

        self._btn_install = QPushButton("Tải & Cài đặt bản mới")
        self._btn_install.setObjectName("PlayButton")
        self._btn_install.setCursor(Qt.PointingHandCursor)
        self._btn_install.clicked.connect(self._start_download)
        self._btn_install.hide()
        btn_row.addWidget(self._btn_install)

        self._btn_close = QPushButton("Đóng")
        self._btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self._btn_close)

        layout.addLayout(btn_row)

        if self._release is not None:
            self._show_release(self._release)
        elif auto_check:
            self._run_check()
        else:
            self._status_lbl.setText("Nhấn nút mở GitHub Release hoặc kiểm tra khi có mạng.")

    def _run_check(self) -> None:
        self._status_lbl.setText("Đang kiểm tra phiên bản mới nhất trên GitHub...")
        self._check_worker = _CheckWorker()
        self._check_worker.done.connect(self._on_check_done)
        self._check_worker.failed.connect(self._on_check_failed)
        self._check_worker.start()

    def _on_check_failed(self, err: str) -> None:
        self._status_lbl.setText(f"Không thể kiểm tra cập nhật (kiểm tra mạng): {err}")

    def _on_check_done(self, info: Optional[ReleaseInfo]) -> None:
        if info is None:
            self._status_lbl.setText("Chưa có bản Release chính thức nào trên GitHub.")
            if is_git_checkout(APP_ROOT) and not IS_FROZEN:
                self._btn_git_pull.show()
            return
        self._release = info
        self._show_release(info)

    def _show_release(self, info: ReleaseInfo) -> None:
        newer = is_newer_version(info.version, APP_VERSION)
        if newer:
            self._title_lbl.setText(f"Có phiên bản mới: v{info.version} (hiện tại v{APP_VERSION})")
            self._status_lbl.setText(f"Phát hành: {info.published_at[:10] if info.published_at else 'Mới nhất'} — Sẵn sàng cập nhật an toàn (giữ nguyên thư viện game của bạn).")
        else:
            self._title_lbl.setText(f"Bạn đang dùng bản mới nhất (v{APP_VERSION})")
            self._status_lbl.setText(f"Release mới nhất trên GitHub: {info.tag_name}")

        self._notes_edit.setPlainText(info.body or "(Không có ghi chú phát hành chi tiết.)")

        if IS_FROZEN:
            if IS_PORTABLE and info.portable_url:
                self._btn_install.setText("Tải & Cập nhật bản Portable")
                self._btn_install.setVisible(newer)
            elif info.installer_url:
                self._btn_install.setText("Tải & Cài đặt bản mới")
                self._btn_install.setVisible(newer)
        else:
            if is_git_checkout(APP_ROOT):
                self._btn_git_pull.show()
            if info.installer_url:
                self._btn_install.setText("Tải bản cài Windows (.exe)")
                self._btn_install.show()

    def _open_github(self) -> None:
        url = self._release.html_url if self._release else GITHUB_RELEASES_URL
        webbrowser.open(url)

    def _run_git_pull(self) -> None:
        self._btn_git_pull.setEnabled(False)
        self._status_lbl.setText("Đang chạy git pull --ff-only origin main...")
        self._git_worker = _GitPullWorker()
        self._git_worker.done.connect(self._on_git_pull_done)
        self._git_worker.start()

    def _on_git_pull_done(self, ok: bool, msg: str) -> None:
        self._btn_git_pull.setEnabled(True)
        self._status_lbl.setText(msg)
        if ok and "đã cập nhật mã nguồn thành công" in msg.lower():
            self._title_lbl.setText("Đã cập nhật xong — hãy mở lại app!")

    def _start_download(self) -> None:
        if not self._release:
            return
        if IS_FROZEN and IS_PORTABLE and self._release.portable_url:
            url, name = self._release.portable_url, self._release.portable_name
        elif self._release.installer_url:
            url, name = self._release.installer_url, self._release.installer_name
        elif self._release.portable_url:
            url, name = self._release.portable_url, self._release.portable_name
        else:
            self._open_github()
            return

        self._btn_install.setEnabled(False)
        self._btn_close.setEnabled(False)
        self._progress.setValue(0)
        self._progress.show()

        self._dl_worker = _DownloadWorker(url, name, self._release.sha256sums_url)
        self._dl_worker.progress.connect(self._on_dl_progress)
        self._dl_worker.status.connect(self._status_lbl.setText)
        self._dl_worker.done.connect(self._on_dl_done)
        self._dl_worker.start()

    def _on_dl_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = int(downloaded * 100 / total)
            self._progress.setValue(min(100, pct))
            self._status_lbl.setText(
                f"Đang tải... {downloaded / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB ({pct}%)"
            )
        else:
            self._status_lbl.setText(f"Đang tải... {downloaded / (1024 * 1024):.1f} MB")

    def _on_dl_done(self, ok: bool, payload: str) -> None:
        self._btn_close.setEnabled(True)
        if not ok:
            self._btn_install.setEnabled(True)
            self._status_lbl.setText(f"Lỗi cập nhật: {payload}")
            return

        path = Path(payload)
        self._progress.setValue(100)
        if path.suffix.lower() == ".exe":
            self._status_lbl.setText("Đang khởi chạy bộ cài nâng cấp tự động...")
            if apply_installer_update(path):
                if IS_FROZEN:
                    self.restart_requested.emit()
                self.accept()
            else:
                self._status_lbl.setText(f"Đã tải xong tại: {path}")
                self._btn_install.setEnabled(True)
        elif IS_FROZEN and IS_PORTABLE and path.suffix.lower() == ".zip":
            self._status_lbl.setText("Đang giải nén và thay thế bản Portable...")
            if apply_portable_update(path, APP_ROOT, os.getpid()):
                self.restart_requested.emit()
                self.accept()
            else:
                self._status_lbl.setText(f"Không thể tự giải nén. Tệp ở: {path}")
                self._btn_install.setEnabled(True)
        else:
            self._status_lbl.setText(f"Đã tải xong tại: {path}")
            self._btn_install.setEnabled(True)
