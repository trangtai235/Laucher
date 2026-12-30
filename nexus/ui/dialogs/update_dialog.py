import os
import sys
import tempfile
import time
import webbrowser
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from ... import APP_VERSION, GITHUB_RELEASES_URL
from ...config import APP_ROOT, IS_FROZEN, IS_PORTABLE
from ...updater import (
    ReleaseInfo,
    UpdateCheckResult,
    apply_installer_update,
    apply_portable_update,
    apply_source_zip_update,
    check_for_updates,
    download_release_file,
    fetch_release_history,
    fetch_sha256sums,
    get_install_mode,
    get_install_mode_label,
    git_pull_update,
    is_newer_version,
    verify_file_sha256,
)
from ..theme import get_current_theme


def _fmt_size_mb(size_bytes: int) -> str:
    if size_bytes <= 0:
        return ""
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def _fmt_speed(bps: float) -> str:
    if bps <= 0:
        return ""
    mbps = bps / (1024 * 1024)
    if mbps >= 0.1:
        return f"{mbps:.1f} MB/s"
    return f"{bps / 1024:.0f} KB/s"


class _CheckWorker(QThread):
    done = pyqtSignal(object)  # UpdateCheckResult

    def run(self):
        result = check_for_updates(APP_ROOT, IS_FROZEN, timeout=8.0)
        self.done.emit(result)


class _DownloadWorker(QThread):
    progress = pyqtSignal(int, int, float)  # downloaded, total, speed_bps
    status = pyqtSignal(str)
    done = pyqtSignal(bool, str)            # ok, path_or_error

    def __init__(self, url: str, filename: str, sha256_url: str, mode_action: str):
        super().__init__()
        self.url = url
        self.filename = filename
        self.sha256_url = sha256_url
        self.mode_action = mode_action

    def run(self):
        try:
            dest = Path(tempfile.gettempdir()) / self.filename
            self.status.emit(f"Đang tải {self.filename}...")
            started = time.monotonic()
            last_emit = 0.0

            def _on_progress(downloaded: int, total: int) -> None:
                nonlocal last_emit
                now = time.monotonic()
                if (now - last_emit) < 0.08 and (total <= 0 or downloaded < total):
                    return
                last_emit = now
                elapsed = max(0.05, now - started)
                self.progress.emit(downloaded, total, downloaded / elapsed)

            download_release_file(
                self.url,
                dest,
                progress_cb=_on_progress,
                cancel_check=self.isInterruptionRequested,
            )
            if self.isInterruptionRequested():
                try:
                    dest.unlink()
                except OSError:
                    pass
                self.done.emit(False, "Đã hủy tải xuống.")
                return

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


class _HistoryWorker(QThread):
    done = pyqtSignal(list, str)  # list[ReleaseInfo], error_text

    def run(self):
        try:
            self.done.emit(fetch_release_history(limit=8, timeout=8.0), "")
        except Exception as exc:
            self.done.emit([], str(exc))


class UpdateDialog(QDialog):
    check_completed = pyqtSignal(object)  # UpdateCheckResult
    restart_requested = pyqtSignal(bool)  # True = MainWindow relaunches app; False = updater bat relaunches

    def __init__(
        self,
        release_info: Optional[ReleaseInfo] = None,
        auto_check: bool = True,
        check_result: Optional[UpdateCheckResult] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._mode = get_install_mode(APP_ROOT, IS_FROZEN, IS_PORTABLE)
        if check_result is None and release_info is not None:
            check_result = UpdateCheckResult(
                current_version=APP_VERSION,
                release=release_info,
                has_release_update=is_newer_version(release_info.version, APP_VERSION),
            )
        self._result: Optional[UpdateCheckResult] = check_result
        self._release: Optional[ReleaseInfo] = check_result.release if check_result else release_info
        self._primary_action = ""
        self._active_dl_action = ""
        self._busy = False

        self._check_worker: Optional[_CheckWorker] = None
        self._dl_worker: Optional[_DownloadWorker] = None
        self._git_worker: Optional[_GitPullWorker] = None
        self._history_worker: Optional[_HistoryWorker] = None
        self._showing_history = False
        self._saved_notes_text = ""

        self._restart_timer = QTimer(self)
        self._restart_timer.setSingleShot(True)
        self._restart_timer.timeout.connect(self._emit_git_restart)

        self.setWindowTitle("Cập nhật — Nexus Game Launcher")
        self.resize(680, 540)
        self.setMinimumSize(560, 450)

        self._build_ui()

        if self._result is not None:
            self._apply_result(self._result)
            if auto_check:
                self._run_check()
        elif auto_check:
            self._run_check()
        else:
            self._set_pill("Sẵn sàng", "idle")
            self._status_lbl.setText("Nhấn \"Kiểm tra lại\" để kiểm tra bản mới nhất từ GitHub.")

    def _build_ui(self) -> None:
        theme = get_current_theme()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        # Header card
        header_card = QFrame()
        header_card.setObjectName("MonitorCard")
        hc_lay = QVBoxLayout(header_card)
        hc_lay.setContentsMargins(16, 14, 16, 14)
        hc_lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        self._title_lbl = QLabel(f"Kiểm tra cập nhật (hiện tại: v{APP_VERSION})")
        self._title_lbl.setWordWrap(True)
        self._title_lbl.setStyleSheet(
            f"font-size: 16px; font-weight: 800; color: {theme['text_primary']}; background: transparent;"
        )
        top_row.addWidget(self._title_lbl, 1)

        self._btn_recheck = QPushButton("Kiểm tra lại")
        self._btn_recheck.setObjectName("SecondaryButton")
        self._btn_recheck.setCursor(Qt.PointingHandCursor)
        self._btn_recheck.clicked.connect(self._run_check)
        top_row.addWidget(self._btn_recheck, 0, Qt.AlignTop)
        hc_lay.addLayout(top_row)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(8)

        self._ver_badge = self._make_badge(
            f"Phiên bản: v{APP_VERSION}", theme["card_hover"], theme["text_secondary"], theme["border_strong"]
        )
        badge_row.addWidget(self._ver_badge)

        self._mode_badge = self._make_badge(
            get_install_mode_label(self._mode), theme["card_hover"], theme["accent"], theme["border_strong"]
        )
        badge_row.addWidget(self._mode_badge)

        self._state_pill = self._make_badge("Sẵn sàng", theme["card_hover"], theme["text_secondary"], theme["border"])
        badge_row.addWidget(self._state_pill)
        badge_row.addStretch()
        hc_lay.addLayout(badge_row)

        self._status_lbl = QLabel("Đang chuẩn bị kết nối GitHub...")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet(
            f"font-size: 12px; color: {theme['text_secondary']}; background: transparent;"
        )
        hc_lay.addWidget(self._status_lbl)

        layout.addWidget(header_card)

        # Toolbar row above release notes (keeps bottom footer clean & unclipped)
        notes_hdr = QHBoxLayout()
        notes_hdr.setSpacing(8)
        notes_title = QLabel("Ghi chú phát hành & thay đổi")
        notes_title.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {theme['text_secondary']};")
        notes_hdr.addWidget(notes_title)
        notes_hdr.addStretch()

        self._btn_github = QPushButton("Mở GitHub")
        self._btn_github.setObjectName("ChipButton")
        self._btn_github.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_github.setCursor(Qt.PointingHandCursor)
        self._btn_github.clicked.connect(self._open_github)
        notes_hdr.addWidget(self._btn_github)

        self._btn_history = QPushButton("Lịch sử phiên bản")
        self._btn_history.setObjectName("ChipButton")
        self._btn_history.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_history.setCursor(Qt.PointingHandCursor)
        self._btn_history.clicked.connect(self._toggle_history)
        notes_hdr.addWidget(self._btn_history)
        layout.addLayout(notes_hdr)

        # Release notes / commit list
        self._notes_edit = QPlainTextEdit()
        self._notes_edit.setReadOnly(True)
        self._notes_edit.setPlaceholderText(
            "Ghi chú phát hành (Release Notes) và danh sách thay đổi mới sẽ hiển thị ở đây..."
        )
        layout.addWidget(self._notes_edit, 1)

        # Progress bar + speed label + data safety note
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(10)
        self._progress.hide()
        layout.addWidget(self._progress)

        self._safety_lbl = QLabel("Thư viện game, giờ chơi và cài đặt của bạn luôn được giữ nguyên 100%.")
        self._safety_lbl.setStyleSheet(f"font-size: 11px; color: {theme['text_muted']};")
        layout.addWidget(self._safety_lbl)

        # Bottom action buttons (spacious, fixed size policy -> zero text clipping)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        self._btn_cancel_dl = QPushButton("Hủy tải")
        self._btn_cancel_dl.setObjectName("DangerButton")
        self._btn_cancel_dl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_cancel_dl.setCursor(Qt.PointingHandCursor)
        self._btn_cancel_dl.clicked.connect(self._cancel_download)
        self._btn_cancel_dl.hide()
        btn_row.addWidget(self._btn_cancel_dl)

        self._btn_alt_exe = QPushButton("Cài bản Windows (.exe)")
        self._btn_alt_exe.setObjectName("SecondaryButton")
        self._btn_alt_exe.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_alt_exe.setCursor(Qt.PointingHandCursor)
        self._btn_alt_exe.clicked.connect(lambda: self._start_download("installer"))
        self._btn_alt_exe.hide()
        btn_row.addWidget(self._btn_alt_exe)

        self._btn_install = QPushButton("Cập nhật && Khởi động lại")
        self._btn_install.setObjectName("PlayButton")
        self._btn_install.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_install.setCursor(Qt.PointingHandCursor)
        self._btn_install.clicked.connect(self._trigger_primary_action)
        self._btn_install.hide()
        btn_row.addWidget(self._btn_install)

        self._btn_restart_now = QPushButton("Khởi động lại ngay")
        self._btn_restart_now.setObjectName("PlayButton")
        self._btn_restart_now.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_restart_now.setCursor(Qt.PointingHandCursor)
        self._btn_restart_now.clicked.connect(self._emit_git_restart)
        self._btn_restart_now.hide()
        btn_row.addWidget(self._btn_restart_now)

        self._btn_close = QPushButton("Đóng")
        self._btn_close.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self._btn_close)

        layout.addLayout(btn_row)

    def _make_badge(self, text: str, bg: str, fg: str, border: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            "border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: 700;"
        )
        return lbl

    def _set_pill(self, text: str, kind: str) -> None:
        theme = get_current_theme()
        styles = {
            "checking": (theme["card_hover"], theme["accent"], theme["accent"]),
            "uptodate": ("#0D2D22", theme["play"], theme["play"]),
            "available": ("#0D2D22", "#34D399", "#10B981"),
            "error": ("#3A151A", theme["danger"], theme["danger"]),
            "idle": (theme["card_hover"], theme["text_secondary"], theme["border_strong"]),
        }
        bg, fg, border = styles.get(kind, styles["idle"])
        self._state_pill.setText(text)
        self._state_pill.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            "border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: 700;"
        )

    def _set_busy(self, busy: bool, pulse: bool = False) -> None:
        self._busy = busy
        self._btn_recheck.setEnabled(not busy)
        self._btn_install.setEnabled(not busy)
        self._btn_alt_exe.setEnabled(not busy)
        if busy and pulse:
            self._progress.setRange(0, 0)
            self._progress.show()
        elif not busy:
            self._progress.setRange(0, 100)
            self._progress.hide()

    def _run_check(self) -> None:
        if self._busy:
            return
        self._restart_timer.stop()
        self._btn_restart_now.hide()
        self._set_busy(True, pulse=True)
        self._set_pill("Đang kiểm tra...", "checking")
        self._status_lbl.setText("Đang kiểm tra bản phát hành và cập nhật mới nhất trên GitHub...")
        self._check_worker = _CheckWorker()
        self._check_worker.done.connect(self._on_check_done)
        self._check_worker.start()

    def _on_check_done(self, result: UpdateCheckResult) -> None:
        self._set_busy(False)
        self._result = result
        self._release = result.release
        self._apply_result(result)
        self.check_completed.emit(result)

    def _apply_result(self, result: UpdateCheckResult) -> None:
        rel = result.release
        git_info = result.git_info
        self._btn_install.hide()
        self._btn_alt_exe.hide()
        self._btn_cancel_dl.hide()
        self._btn_restart_now.hide()
        self._primary_action = ""

        # Pure error (no release data and no git status)
        if result.error and rel is None and (git_info is None or git_info.error):
            self._title_lbl.setText(f"Không thể kiểm tra cập nhật (hiện tại: v{APP_VERSION})")
            self._set_pill("Lỗi kết nối", "error")
            self._status_lbl.setText(result.error)
            self._notes_edit.setPlainText(
                "Không thể kết nối tới GitHub để kiểm tra phiên bản mới.\n\n"
                f"Chi tiết: {result.error}\n\n"
                "Bạn vẫn có thể nhấn \"Kiểm tra lại\" hoặc \"Mở GitHub\" khi có kết nối mạng."
            )
            return

        # Build rich notes body
        sections: list[str] = []
        if git_info and git_info.is_git and git_info.behind_count > 0:
            sections.append(
                f"=== CÁC THAY ĐỔI MỚI TRÊN GITHUB (origin/{git_info.branch}) ===\n"
                f"Bạn đang chậm hơn {git_info.behind_count} commit ({git_info.local_sha or '?'} → {git_info.remote_sha or '?'})."
            )
            if git_info.commits:
                sections.append("\n".join(f"• {c}" for c in git_info.commits))
            if git_info.dirty:
                sections.append(
                    "Lưu ý: Thư mục mã nguồn đang có thay đổi cục bộ chưa commit. "
                    "Hãy commit/stash nếu git pull báo xung đột."
                )

        if rel is not None:
            meta_lines = [f"Bản phát hành: {rel.tag_name}"]
            if rel.published_at:
                meta_lines.append(f"Ngày phát hành: {rel.published_at[:10]}")
            if self._mode == "portable" and rel.portable_size > 0:
                meta_lines.append(f"Dung lượng Portable: {_fmt_size_mb(rel.portable_size)}")
            elif rel.installer_size > 0:
                meta_lines.append(f"Dung lượng bộ cài Windows: {_fmt_size_mb(rel.installer_size)}")
            if rel.sha256sums_url:
                meta_lines.append("Xác thực toàn vẹn: SHA256SUMS.txt")
            sections.append(" • ".join(meta_lines))
            sections.append(rel.body or "(Không có ghi chú phát hành chi tiết.)")
        elif git_info and git_info.is_git:
            if git_info.error:
                sections.append(f"Không kiểm tra được nhánh Git: {git_info.error}")
            elif git_info.behind_count == 0:
                sections.append(f"Nhánh Git '{git_info.branch}' đã đồng bộ với GitHub ({git_info.local_sha or 'HEAD'}).")
        else:
            sections.append("Chưa có bản Release chính thức nào trên GitHub.")

        self._notes_edit.setPlainText("\n\n".join(sections))

        # Status & Action routing
        git_behind = bool(git_info and git_info.behind_count > 0)
        checked_note = f" (Kiểm tra lúc {result.checked_at})" if result.checked_at else ""

        if result.has_release_update and rel is not None:
            self._title_lbl.setText(f"Có phiên bản mới: v{rel.version} (hiện tại v{APP_VERSION})")
            self._set_pill(f"⬆ Có bản mới v{rel.version}", "available")
            self._status_lbl.setText(
                f"Sẵn sàng cập nhật tự động và khởi động lại ngay{checked_note}."
            )
        elif git_behind and git_info is not None:
            self._title_lbl.setText(f"Có {git_info.behind_count} thay đổi mới trên GitHub (v{APP_VERSION})")
            self._set_pill(f"⬆ +{git_info.behind_count} commit mới", "available")
            self._status_lbl.setText(
                f"Nhánh origin/{git_info.branch} có bản cập nhật mới hơn máy của bạn{checked_note}."
            )
        elif result.error:
            self._title_lbl.setText(f"Phiên bản hiện tại: v{APP_VERSION}")
            self._set_pill("Lỗi một phần", "error")
            self._status_lbl.setText(f"{result.error}{checked_note}")
        else:
            self._title_lbl.setText(f"Bạn đang dùng bản mới nhất (v{APP_VERSION})")
            self._set_pill("✓ Đã mới nhất", "uptodate")
            if rel is not None:
                self._status_lbl.setText(f"Release mới nhất trên GitHub: {rel.tag_name}{checked_note}")
            else:
                self._status_lbl.setText(f"Đã đồng bộ với GitHub{checked_note}")

        # Configure action buttons based on install mode
        if self._mode == "installer":
            if result.has_release_update and rel and rel.installer_url:
                self._primary_action = "installer"
                self._btn_install.setText("Cập nhật && Khởi động lại")
                self._btn_install.show()
        elif self._mode == "portable":
            if result.has_release_update and rel and rel.portable_url:
                self._primary_action = "portable"
                self._btn_install.setText("Cập nhật && Khởi động lại")
                self._btn_install.show()
        elif self._mode == "git":
            if git_behind:
                self._primary_action = "git"
                self._btn_install.setText("Cập nhật && Khởi động lại")
                self._btn_install.show()
            elif result.has_release_update and rel and rel.installer_url:
                self._primary_action = "installer"
                self._btn_install.setText("Tải && Cài bản Windows (.exe)")
                self._btn_install.show()
            elif git_info and not git_info.error:
                self._primary_action = "git"
                self._btn_install.setText("Kiểm tra && Pull Git")
                self._btn_install.show()
            if rel and rel.installer_url and self._primary_action != "installer":
                self._btn_alt_exe.show()
        else:  # source without .git
            if result.has_release_update and rel and rel.zipball_url:
                self._primary_action = "source"
                self._btn_install.setText("Cập nhật && Khởi động lại")
                self._btn_install.show()
            if rel and rel.installer_url:
                self._btn_alt_exe.show()

    def _trigger_primary_action(self) -> None:
        if self._primary_action == "git":
            self._run_git_pull()
        elif self._primary_action in ("installer", "portable", "source"):
            self._start_download(self._primary_action)

    def _run_git_pull(self) -> None:
        if self._busy:
            return
        self._set_busy(True, pulse=True)
        self._btn_close.setEnabled(False)
        self._set_pill("Đang cập nhật...", "checking")
        self._status_lbl.setText("Đang tải mã nguồn mới từ GitHub (git pull --ff-only)...")
        self._git_worker = _GitPullWorker()
        self._git_worker.done.connect(self._on_git_pull_done)
        self._git_worker.start()

    def _on_git_pull_done(self, ok: bool, msg: str) -> None:
        self._set_busy(False)
        self._btn_close.setEnabled(True)
        self._status_lbl.setText(msg.splitlines()[0] if msg else "")
        self._notes_edit.setPlainText(msg)
        if not ok:
            self._set_pill("Cập nhật thất bại", "error")
            return
        if "đã cập nhật mã nguồn thành công" in msg.lower():
            self._title_lbl.setText("Đã cập nhật xong! Đang khởi động lại...")
            self._set_pill("✓ Hoàn tất", "available")
            self._status_lbl.setText("Ứng dụng sẽ tự khởi động lại trong giây lát để áp dụng phiên bản mới.")
            self._btn_install.hide()
            self._btn_alt_exe.hide()
            self._btn_restart_now.show()
            self._restart_timer.start(800)
        else:
            self._set_pill("✓ Đã mới nhất", "uptodate")
            self._title_lbl.setText(f"Bạn đang dùng bản mới nhất (v{APP_VERSION})")

    def _emit_git_restart(self) -> None:
        self._restart_timer.stop()
        self.restart_requested.emit(True)
        self.accept()

    def _start_download(self, action: str) -> None:
        if self._busy or not self._release:
            return
        rel = self._release
        if action == "portable" and rel.portable_url:
            url, name, sha_url = rel.portable_url, rel.portable_name, rel.sha256sums_url
        elif action == "installer" and rel.installer_url:
            url, name, sha_url = rel.installer_url, rel.installer_name, rel.sha256sums_url
        elif action == "source" and rel.zipball_url:
            url = rel.zipball_url
            name = f"NexusGameLauncher-Source-{rel.tag_name}.zip"
            sha_url = ""
        else:
            self._open_github()
            return

        self._active_dl_action = action
        self._set_busy(True, pulse=False)
        self._btn_close.setEnabled(False)
        self._btn_cancel_dl.setEnabled(True)
        self._btn_cancel_dl.show()
        self._set_pill("Đang tải...", "checking")
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.show()

        self._dl_worker = _DownloadWorker(url, name, sha_url, action)
        self._dl_worker.progress.connect(self._on_dl_progress)
        self._dl_worker.status.connect(self._status_lbl.setText)
        self._dl_worker.done.connect(self._on_dl_done)
        self._dl_worker.start()

    def _cancel_download(self) -> None:
        if self._dl_worker and self._dl_worker.isRunning():
            self._btn_cancel_dl.setEnabled(False)
            self._status_lbl.setText("Đang hủy tải xuống...")
            self._dl_worker.requestInterruption()

    def _on_dl_progress(self, downloaded: int, total: int, speed_bps: float) -> None:
        speed_txt = _fmt_speed(speed_bps)
        speed_part = f" • {speed_txt}" if speed_txt else ""
        if total > 0:
            pct = min(100, int(downloaded * 100 / total))
            self._progress.setRange(0, 100)
            self._progress.setValue(pct)
            self._status_lbl.setText(
                f"Đang tải... {downloaded / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB{speed_part} ({pct}%)"
            )
        else:
            self._progress.setRange(0, 0)
            self._status_lbl.setText(f"Đang tải... {downloaded / (1024 * 1024):.1f} MB{speed_part}")

    def _on_dl_done(self, ok: bool, payload: str) -> None:
        self._btn_cancel_dl.hide()
        self._btn_close.setEnabled(True)
        self._set_busy(False)
        if not ok:
            cancelled = "đã hủy" in payload.lower()
            self._set_pill("Đã hủy" if cancelled else "Lỗi tải", "idle" if cancelled else "error")
            self._status_lbl.setText(payload if cancelled else f"Lỗi cập nhật: {payload}")
            return

        path = Path(payload)
        self._progress.setRange(0, 100)
        self._progress.setValue(100)
        self._progress.show()

        if self._active_dl_action == "installer" and path.suffix.lower() == ".exe":
            self._status_lbl.setText("Đang khởi chạy bộ cài nâng cấp tự động và sẽ mở lại app...")
            relaunch_exe = Path(sys.executable) if IS_FROZEN else None
            if apply_installer_update(path, current_pid=os.getpid(), relaunch_exe=relaunch_exe):
                self.restart_requested.emit(False)
                self.accept()
            else:
                self._set_pill("Lỗi cài đặt", "error")
                self._status_lbl.setText(f"Không thể tự chạy bộ cài. Tệp đã tải tại: {path}")
        elif self._active_dl_action == "portable" and path.suffix.lower() == ".zip":
            self._status_lbl.setText("Đang giải nén, giữ nguyên dữ liệu và mở lại bản Portable...")
            if apply_portable_update(path, APP_ROOT, os.getpid()):
                self.restart_requested.emit(False)
                self.accept()
            else:
                self._set_pill("Lỗi cài đặt", "error")
                self._status_lbl.setText(f"Không thể tự giải nén. Tệp tại: {path}")
        elif self._active_dl_action == "source" and path.suffix.lower() == ".zip":
            self._status_lbl.setText("Đang cập nhật mã nguồn, giữ nguyên thư viện game và mở lại app...")
            if apply_source_zip_update(path, APP_ROOT, os.getpid()):
                self.restart_requested.emit(False)
                self.accept()
            else:
                self._set_pill("Lỗi cài đặt", "error")
                self._status_lbl.setText(f"Không thể tự cập nhật mã nguồn. Tệp tại: {path}")
        else:
            self._status_lbl.setText(f"Đã tải xong tại: {path}")

    def _open_github(self) -> None:
        url = self._release.html_url if self._release else GITHUB_RELEASES_URL
        webbrowser.open(url)

    def _toggle_history(self) -> None:
        if self._showing_history:
            self._showing_history = False
            self._btn_history.setText("Lịch sử phiên bản")
            if self._saved_notes_text:
                self._notes_edit.setPlainText(self._saved_notes_text)
            return
        self._saved_notes_text = self._notes_edit.toPlainText()
        self._showing_history = True
        self._btn_history.setText("Quay lại chi tiết")
        self._btn_history.setEnabled(False)
        self._notes_edit.setPlainText("Đang tải lịch sử các phiên bản từ GitHub Releases...")
        self._history_worker = _HistoryWorker()
        self._history_worker.done.connect(self._on_history_done)
        self._history_worker.start()

    def _on_history_done(self, items: list, err: str) -> None:
        self._btn_history.setEnabled(True)
        if err:
            self._notes_edit.setPlainText(f"Không thể tải lịch sử phiên bản: {err}")
            return
        if not items:
            self._notes_edit.setPlainText("Chưa có phiên bản phát hành nào trên GitHub.")
            return
        blocks: list[str] = []
        for rel in items:
            dt = rel.published_at[:10] if rel.published_at else ""
            header = f"=== {rel.tag_name}" + (f" ({dt})" if dt else "") + " ==="
            body = (rel.body or "(Không có ghi chú)").strip()
            blocks.append(f"{header}\n{body}")
        self._notes_edit.setPlainText("\n\n".join(blocks))

    def _stop_workers(self) -> None:
        self._restart_timer.stop()
        for w in (self._check_worker, self._dl_worker, self._git_worker, self._history_worker):
            if w is not None and w.isRunning():
                w.requestInterruption()
                w.wait(1500)

    def reject(self) -> None:
        self._stop_workers()
        super().reject()

    def closeEvent(self, event) -> None:
        self._stop_workers()
        super().closeEvent(event)
