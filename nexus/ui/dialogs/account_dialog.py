import os
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ... import APP_VERSION
from ...config import ACCOUNT_AVATAR_COLORS, ASSETS_DIR, PRESENCE_MODES
from ...database import GameDatabase
from ...supabase_sync import (
    SupabaseSyncClient,
    compute_gamer_level,
    estimate_cloud_footprint_kb,
    load_profile_from_db,
    load_session_from_db,
    save_session_to_db,
)
from ..avatar_utils import avatar_contrast_text, draw_google_g_icon, render_avatar_pixmap
from ..theme import get_current_theme


def format_sync_time(iso_ts: str) -> str:
    clean = str(iso_ts or "").strip()
    if not clean:
        return "Chưa đồng bộ"
    try:
        dt = datetime.fromisoformat(clean.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        delta = (datetime.now() - dt).total_seconds()
        if delta < 60:
            return "Vừa xong"
        if delta < 3600:
            return f"{max(1, int(delta // 60))} phút trước"
        if delta < 86400:
            return f"{int(delta // 3600)} giờ trước"
        return dt.strftime("%H:%M %d/%m")
    except Exception:
        return clean[:16].replace("T", " ")


class _AccountWorker(QThread):
    done = pyqtSignal(str, bool, str, object)  # action, ok, message, payload
    oauth_url_ready = pyqtSignal(str)

    def __init__(
        self,
        action: str,
        db: GameDatabase,
        email: str = "",
        password: str = "",
        display_name: str = "",
        avatar_color: str = "#38BDF8",
        avatar_frame: Optional[str] = None,
        avatar_preset: Optional[str] = None,
        bio: str = "",
        image_path: str = "",
        jpeg_bytes: bytes = b"",
        presence_mode: Optional[str] = None,
        custom_status: Optional[str] = None,
        show_playing_game: Optional[bool] = None,
        cancel_event: Optional[threading.Event] = None,
    ):
        super().__init__()
        self._action = action
        self._db = db
        self._email = email
        self._password = password
        self._display_name = display_name
        self._avatar_color = avatar_color
        self._avatar_frame = avatar_frame
        self._avatar_preset = avatar_preset
        self._bio = bio
        self._image_path = image_path
        self._jpeg_bytes = jpeg_bytes
        self._presence_mode = presence_mode
        self._custom_status = custom_status
        self._show_playing_game = show_playing_game
        self._cancel_event = cancel_event

    def run(self):
        client = SupabaseSyncClient()
        try:
            if self._action == "signin":
                ok, msg, sess = client.sign_in(self._email, self._password)
                if not ok or sess is None:
                    self.done.emit(self._action, False, msg, None)
                    return
                save_session_to_db(self._db, sess)
                client.fetch_profile(self._db)
                sync_ok, sync_msg, stats = client.sync_library(self._db, app_version=APP_VERSION, force=True)
                final_msg = f"Đăng nhập thành công! {sync_msg}" if sync_ok else f"Đăng nhập thành công ({sync_msg})"
                self.done.emit(self._action, True, final_msg, stats if sync_ok else {})
            elif self._action == "google_signin":
                def _on_url(url: str) -> None:
                    self.oauth_url_ready.emit(url)
                    try:
                        webbrowser.open(url)
                    except Exception:
                        pass

                ok, msg, sess, _auth_url = client.sign_in_with_google(
                    open_browser_cb=_on_url,
                    cancel_check=(lambda: bool(self._cancel_event and self._cancel_event.is_set())),
                    timeout_sec=180.0,
                )
                if not ok or sess is None:
                    self.done.emit(self._action, False, msg, None)
                    return
                save_session_to_db(self._db, sess)
                client.fetch_profile(self._db)
                if sess.google_name and not str(self._db.get_setting("account_display_name", "") or "").strip():
                    self._db.set_setting("account_display_name", sess.google_name)
                if sess.google_avatar_url and not str(self._db.get_setting("account_avatar_path", "") or "").strip():
                    client.import_avatar_from_url(self._db, sess.google_avatar_url)
                sync_ok, sync_msg, stats = client.sync_library(self._db, app_version=APP_VERSION, force=True)
                final_msg = f"Đăng nhập Google thành công! {sync_msg}" if sync_ok else f"Đăng nhập Google thành công ({sync_msg})"
                self.done.emit(self._action, True, final_msg, stats if sync_ok else {})
            elif self._action == "signup":
                ok, msg, sess = client.sign_up(self._email, self._password, display_name=self._display_name)
                if not ok:
                    self.done.emit(self._action, False, msg, None)
                    return
                if sess is not None:
                    save_session_to_db(self._db, sess)
                    if self._display_name.strip():
                        self._db.set_setting("account_display_name", self._display_name.strip())
                    sync_ok, sync_msg, stats = client.sync_library(self._db, app_version=APP_VERSION, force=True)
                    final_msg = f"{msg} {sync_msg}" if sync_ok else msg
                    self.done.emit(self._action, True, final_msg, {"signed_in": True, "stats": stats})
                else:
                    self.done.emit(self._action, True, msg, {"signed_in": False})
            elif self._action == "reset":
                ok, msg = client.send_password_reset(self._email)
                self.done.emit(self._action, ok, msg, None)
            elif self._action == "sync":
                ok, msg, stats = client.sync_library(self._db, app_version=APP_VERSION, force=True)
                devices = client.list_user_devices(self._db) if ok else []
                payload = dict(stats)
                payload["devices"] = devices
                self.done.emit(self._action, ok, msg, payload)
            elif self._action == "load_devices":
                devices = client.list_user_devices(self._db)
                self.done.emit(self._action, True, "", devices)
            elif self._action == "upload_avatar":
                ok, msg, local_path = client.upload_avatar(self._db, Path(self._image_path))
                self.done.emit(self._action, ok, msg, local_path)
            elif self._action == "upload_avatar_bytes":
                ok, msg, local_path = client.upload_avatar_bytes(
                    self._db,
                    self._jpeg_bytes,
                    avatar_frame=self._avatar_frame,
                    avatar_preset=self._avatar_preset,
                    avatar_color=self._avatar_color,
                )
                self.done.emit(self._action, ok, msg, local_path)
            elif self._action == "import_google_avatar":
                g_url = str(self._db.get_setting("account_google_avatar_url", "") or "").strip()
                ok, msg, local_path = client.import_avatar_from_url(self._db, g_url)
                if ok and self._avatar_frame is not None:
                    self._db.set_setting("account_avatar_frame", self._avatar_frame)
                self.done.emit(self._action, ok, msg, local_path)
            elif self._action == "delete_avatar":
                ok, msg = client.delete_avatar(self._db)
                self.done.emit(self._action, ok, msg, None)
            elif self._action == "update_profile":
                ok, msg, prof = client.update_profile(
                    self._db,
                    self._display_name,
                    self._avatar_color,
                    self._bio,
                    avatar_frame=self._avatar_frame,
                    avatar_preset=self._avatar_preset,
                    presence_mode=self._presence_mode,
                    custom_status=self._custom_status,
                    show_playing_game=self._show_playing_game,
                )
                self.done.emit(self._action, ok, msg, prof)
            elif self._action == "change_password":
                ok, msg = client.change_password(self._db, self._password)
                self.done.emit(self._action, ok, msg, None)
            elif self._action == "signout":
                try:
                    from ...social_sync import SocialSyncClient

                    sc = SocialSyncClient(client)
                    sc.mark_offline(self._db)
                except Exception:
                    pass
                sess = load_session_from_db(self._db)
                if sess and sess.access_token:
                    client.sign_out(sess.access_token)
                save_session_to_db(self._db, None)
                self.done.emit(
                    self._action,
                    True,
                    "Đã đăng xuất. Toàn bộ game trên máy vẫn được giữ nguyên.",
                    None,
                )
        except Exception as exc:
            self.done.emit(self._action, False, str(exc), None)
        finally:
            client.close()


class _ChangePasswordDialog(QDialog):
    def __init__(self, is_google_user: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Đặt mật khẩu bổ sung" if is_google_user else "Đổi mật khẩu")
        self.setFixedWidth(360)
        self.new_password = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        title = QLabel("Đặt mật khẩu bổ sung" if is_google_user else "Đặt mật khẩu mới")
        title.setStyleSheet("font-size: 15px; font-weight: 800; color: #F8FAFC;")
        lay.addWidget(title)

        if is_google_user:
            hint = QLabel("Sau khi đặt mật khẩu, bạn có thể đăng nhập bằng cả Google lẫn Email/Mật khẩu.")
            hint.setWordWrap(True)
            hint.setStyleSheet("font-size: 11px; color: #94A3B8;")
            lay.addWidget(hint)

        lbl1 = QLabel("Mật khẩu mới (ít nhất 6 ký tự)")
        lbl1.setStyleSheet("font-size: 12px; color: #94A3B8;")
        self._p1 = QLineEdit()
        self._p1.setEchoMode(QLineEdit.Password)
        self._p1.setPlaceholderText("Nhập mật khẩu mới...")
        lay.addWidget(lbl1)
        lay.addWidget(self._p1)

        lbl2 = QLabel("Nhập lại mật khẩu mới")
        lbl2.setStyleSheet("font-size: 12px; color: #94A3B8;")
        self._p2 = QLineEdit()
        self._p2.setEchoMode(QLineEdit.Password)
        self._p2.setPlaceholderText("Xác nhận mật khẩu...")
        self._p2.returnPressed.connect(self._confirm)
        lay.addWidget(lbl2)
        lay.addWidget(self._p2)

        self._err_lbl = QLabel("")
        self._err_lbl.setWordWrap(True)
        self._err_lbl.setStyleSheet("font-size: 11px; color: #FCA5A5;")
        self._err_lbl.hide()
        lay.addWidget(self._err_lbl)

        btns = QHBoxLayout()
        btns.addStretch()
        b_cancel = QPushButton("Hủy")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("Cập nhật")
        b_ok.setObjectName("AccentButton")
        b_ok.setCursor(Qt.PointingHandCursor)
        b_ok.clicked.connect(self._confirm)
        btns.addWidget(b_cancel)
        btns.addWidget(b_ok)
        lay.addLayout(btns)

    def _confirm(self) -> None:
        p1 = self._p1.text()
        p2 = self._p2.text()
        if len(p1) < 6:
            self._err_lbl.setText("Mật khẩu mới phải có ít nhất 6 ký tự.")
            self._err_lbl.show()
            return
        if p1 != p2:
            self._err_lbl.setText("Hai mật khẩu không khớp nhau.")
            self._err_lbl.show()
            return
        self.new_password = p1
        self.accept()


class AccountDialog(QDialog):
    account_changed = pyqtSignal()
    library_changed = pyqtSignal()

    def __init__(self, db: GameDatabase, initial_mode: str = "login", parent=None):
        super().__init__(parent)
        self.db = db
        self._worker: Optional[_AccountWorker] = None
        self._oauth_cancel_evt = threading.Event()
        self._last_oauth_url = ""
        self._mode = "register" if initial_mode == "register" else "login"
        self._selected_color = str(self.db.get_setting("account_avatar_color", "#38BDF8") or "#38BDF8")
        self._selected_frame = str(self.db.get_setting("account_avatar_frame", "none") or "none")
        self._selected_preset = str(self.db.get_setting("account_avatar_preset", "") or "")
        self._selected_presence = str(self.db.get_setting("account_presence_mode", "online") or "online")
        self._color_btns: dict[str, QPushButton] = {}
        self._presence_btns: dict[str, QPushButton] = {}

        self.setWindowTitle("Tài khoản Nexus")
        self.resize(540, 660)
        self.setMinimumWidth(480)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(0)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_auth_page())
        self._stack.addWidget(self._build_profile_page())
        root.addWidget(self._stack, 1)

        self._set_auth_mode(self._mode)
        self._refresh_view()
        if self._stack.currentIndex() == 1 and os.environ.get("NEXUS_NO_AUTO_FETCH") != "1":
            self._worker = _AccountWorker("load_devices", self.db)
            self._worker.done.connect(self._on_worker_done)
            self._worker.start()

    def _card(self, title: str = ""):
        card = QFrame()
        card.setObjectName("MonitorCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        if title:
            lbl = QLabel(title)
            lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.7px;")
            lay.addWidget(lbl)
        return card, lay

    # ---------- Page 0: Auth (Signed Out) ----------
    def _build_auth_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(10)

        # Branded header
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        logo = QLabel()
        logo.setFixedSize(40, 40)
        icon_png = ASSETS_DIR / "app_icon.png"
        if icon_png.is_file():
            logo.setPixmap(QPixmap(str(icon_png)).scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            logo.setText("N")
            logo.setAlignment(Qt.AlignCenter)
            logo.setStyleSheet(
                "background-color: #38BDF8; color: #0B0F17; font-size: 20px; font-weight: 800; border-radius: 10px;"
            )
        hdr.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        t_lbl = QLabel("Tài khoản Nexus")
        t_lbl.setStyleSheet("font-size: 18px; font-weight: 800; color: #F8FAFC;")
        sub_lbl = QLabel("Đồng bộ hồ sơ, kết bạn, chat 1-1 & thư viện mọi thiết bị.")
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet("font-size: 12px; color: #94A3B8;")
        title_col.addWidget(t_lbl)
        title_col.addWidget(sub_lbl)
        hdr.addLayout(title_col, 1)
        lay.addLayout(hdr)

        # Google OAuth 2.0 PKCE Button
        self._btn_google = QPushButton("  Tiếp tục với Google")
        self._btn_google.setIcon(draw_google_g_icon(18))
        self._btn_google.setFixedHeight(40)
        self._btn_google.setCursor(Qt.PointingHandCursor)
        self._btn_google.setStyleSheet(
            "QPushButton { background-color: #F8FAFC; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 10px; font-size: 13px; font-weight: 700; }"
            "QPushButton:hover { background-color: #E2E8F0; }"
            "QPushButton:disabled { background-color: #334155; color: #94A3B8; border-color: #475569; }"
        )
        self._btn_google.clicked.connect(self._on_google_signin)
        lay.addWidget(self._btn_google)

        # OAuth waiting action row (hidden unless Google browser flow is active)
        self._oauth_wait_row = QWidget()
        ow_lay = QHBoxLayout(self._oauth_wait_row)
        ow_lay.setContentsMargins(0, 0, 0, 0)
        ow_lay.setSpacing(6)
        self._btn_reopen_browser = QPushButton("Mở lại trình duyệt")
        self._btn_reopen_browser.setObjectName("SecondaryButton")
        self._btn_reopen_browser.setFixedHeight(28)
        self._btn_reopen_browser.setCursor(Qt.PointingHandCursor)
        self._btn_reopen_browser.clicked.connect(
            lambda: self._last_oauth_url and webbrowser.open(self._last_oauth_url)
        )
        self._btn_cancel_oauth = QPushButton("Hủy chờ Google")
        self._btn_cancel_oauth.setObjectName("DangerButton")
        self._btn_cancel_oauth.setFixedHeight(28)
        self._btn_cancel_oauth.setCursor(Qt.PointingHandCursor)
        self._btn_cancel_oauth.clicked.connect(self._on_cancel_google)
        ow_lay.addWidget(self._btn_reopen_browser, 1)
        ow_lay.addWidget(self._btn_cancel_oauth, 1)
        self._oauth_wait_row.hide()
        lay.addWidget(self._oauth_wait_row)

        # Divider
        div_row = QHBoxLayout()
        div_row.setSpacing(8)
        l1 = QFrame()
        l1.setFrameShape(QFrame.HLine)
        l1.setStyleSheet("color: #1E293B;")
        div_lbl = QLabel("hoặc bằng Email")
        div_lbl.setStyleSheet("font-size: 11px; color: #64748B;")
        l2 = QFrame()
        l2.setFrameShape(QFrame.HLine)
        l2.setStyleSheet("color: #1E293B;")
        div_row.addWidget(l1, 1)
        div_row.addWidget(div_lbl)
        div_row.addWidget(l2, 1)
        lay.addLayout(div_row)

        # Segmented Login | Register toggle
        seg = QFrame()
        seg.setStyleSheet(
            "QFrame { background-color: #0D1320; border: 1px solid #1E293B; border-radius: 10px; }"
        )
        seg_lay = QHBoxLayout(seg)
        seg_lay.setContentsMargins(4, 4, 4, 4)
        seg_lay.setSpacing(4)
        self._tab_login = QPushButton("Đăng nhập")
        self._tab_login.setCheckable(True)
        self._tab_login.setCursor(Qt.PointingHandCursor)
        self._tab_login.setFixedHeight(32)
        self._tab_login.clicked.connect(lambda: self._set_auth_mode("login"))
        self._tab_register = QPushButton("Đăng ký")
        self._tab_register.setCheckable(True)
        self._tab_register.setCursor(Qt.PointingHandCursor)
        self._tab_register.setFixedHeight(32)
        self._tab_register.clicked.connect(lambda: self._set_auth_mode("register"))
        seg_lay.addWidget(self._tab_login, 1)
        seg_lay.addWidget(self._tab_register, 1)
        lay.addWidget(seg)

        # Form Card
        form_card, fl = self._card()

        self._reg_name_wrap = QWidget()
        rn_lay = QVBoxLayout(self._reg_name_wrap)
        rn_lay.setContentsMargins(0, 0, 0, 0)
        rn_lay.setSpacing(4)
        rn_lbl = QLabel("Tên hiển thị (Gamer Tag)")
        rn_lbl.setStyleSheet("font-size: 12px; color: #A8B3CF; font-weight: 600;")
        self._edit_reg_name = QLineEdit()
        self._edit_reg_name.setPlaceholderText("VD: TaiGamer, ShadowVN...")
        self._edit_reg_name.setMinimumHeight(34)
        rn_lay.addWidget(rn_lbl)
        rn_lay.addWidget(self._edit_reg_name)
        fl.addWidget(self._reg_name_wrap)

        em_lbl = QLabel("Email")
        em_lbl.setStyleSheet("font-size: 12px; color: #A8B3CF; font-weight: 600;")
        self._edit_email = QLineEdit(str(self.db.get_setting("supabase_email", "") or ""))
        self._edit_email.setPlaceholderText("you@example.com")
        self._edit_email.setMinimumHeight(34)
        fl.addWidget(em_lbl)
        fl.addWidget(self._edit_email)

        pw_lbl = QLabel("Mật khẩu")
        pw_lbl.setStyleSheet("font-size: 12px; color: #A8B3CF; font-weight: 600;")
        fl.addWidget(pw_lbl)
        pw_row = QHBoxLayout()
        pw_row.setSpacing(6)
        self._edit_password = QLineEdit()
        self._edit_password.setPlaceholderText("Nhập mật khẩu (≥ 6 ký tự)...")
        self._edit_password.setEchoMode(QLineEdit.Password)
        self._edit_password.setMinimumHeight(34)
        self._edit_password.returnPressed.connect(self._submit_auth)
        self._btn_reveal_pw = QPushButton("Hiện")
        self._btn_reveal_pw.setCheckable(True)
        self._btn_reveal_pw.setFixedSize(58, 34)
        self._btn_reveal_pw.setCursor(Qt.PointingHandCursor)
        self._btn_reveal_pw.toggled.connect(self._toggle_pw_echo)
        pw_row.addWidget(self._edit_password, 1)
        pw_row.addWidget(self._btn_reveal_pw)
        fl.addLayout(pw_row)

        self._reg_pw2_wrap = QWidget()
        rp_lay = QVBoxLayout(self._reg_pw2_wrap)
        rp_lay.setContentsMargins(0, 0, 0, 0)
        rp_lay.setSpacing(4)
        rp_lbl = QLabel("Xác nhận mật khẩu")
        rp_lbl.setStyleSheet("font-size: 12px; color: #A8B3CF; font-weight: 600;")
        self._edit_password2 = QLineEdit()
        self._edit_password2.setPlaceholderText("Nhập lại mật khẩu...")
        self._edit_password2.setEchoMode(QLineEdit.Password)
        self._edit_password2.setMinimumHeight(34)
        self._edit_password2.returnPressed.connect(self._submit_auth)
        rp_lay.addWidget(rp_lbl)
        rp_lay.addWidget(self._edit_password2)
        fl.addWidget(self._reg_pw2_wrap)

        lay.addWidget(form_card)

        self._auth_status_lbl = QLabel("")
        self._auth_status_lbl.setWordWrap(True)
        self._auth_status_lbl.hide()
        lay.addWidget(self._auth_status_lbl)

        self._btn_auth_submit = QPushButton("Đăng nhập")
        self._btn_auth_submit.setObjectName("AccentButton")
        self._btn_auth_submit.setFixedHeight(40)
        self._btn_auth_submit.setCursor(Qt.PointingHandCursor)
        self._btn_auth_submit.clicked.connect(self._submit_auth)
        lay.addWidget(self._btn_auth_submit)

        util_row = QHBoxLayout()
        self._btn_forgot = QPushButton("Quên mật khẩu?")
        self._btn_forgot.setObjectName("GhostButton")
        self._btn_forgot.setCursor(Qt.PointingHandCursor)
        self._btn_forgot.setStyleSheet(
            "QPushButton { font-size: 12px; color: #38BDF8; padding: 2px 4px; border: none; }"
            "QPushButton:hover { text-decoration: underline; }"
        )
        self._btn_forgot.clicked.connect(self._on_forgot_password)
        util_row.addWidget(self._btn_forgot)
        util_row.addStretch()
        btn_guest = QPushButton("Để sau (Dùng Khách)")
        btn_guest.setObjectName("GhostButton")
        btn_guest.setCursor(Qt.PointingHandCursor)
        btn_guest.setStyleSheet(
            "QPushButton { font-size: 12px; color: #94A3B8; padding: 2px 4px; border: none; }"
            "QPushButton:hover { color: #E2E8F0; }"
        )
        btn_guest.clicked.connect(self.reject)
        util_row.addWidget(btn_guest)
        lay.addLayout(util_row)

        lay.addStretch()
        foot_note = QLabel("Dữ liệu game luôn lưu cục bộ trước — bạn có thể chơi hoàn toàn offline.")
        foot_note.setAlignment(Qt.AlignCenter)
        foot_note.setWordWrap(True)
        foot_note.setStyleSheet("font-size: 11px; color: #64748B;")
        lay.addWidget(foot_note)
        return page

    # ---------- Page 1: Gamer Profile & Sync Hub (Signed In) ----------
    def _build_profile_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(4, 2, 12, 4)
        lay.setSpacing(10)

        # Hero card
        hero_card, hl = self._card()
        hero_row = QHBoxLayout()
        hero_row.setSpacing(12)

        self._avatar_circle = QLabel("N")
        self._avatar_circle.setFixedSize(62, 62)
        self._avatar_circle.setAlignment(Qt.AlignCenter)
        hero_row.addWidget(self._avatar_circle)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(7)
        self._prof_name_lbl = QLabel("Game thủ")
        self._prof_name_lbl.setStyleSheet("font-size: 17px; font-weight: 800; color: #F8FAFC;")
        self._level_badge = QLabel("Lv.1")
        self._level_badge.setFixedHeight(20)
        self._level_badge.setAlignment(Qt.AlignCenter)
        self._level_badge.setStyleSheet(
            "background-color: rgba(56,189,248,0.18); border: 1px solid #38BDF8; "
            "border-radius: 10px; color: #38BDF8; font-size: 10px; font-weight: 800; padding: 0px 8px;"
        )
        name_row.addWidget(self._prof_name_lbl)
        name_row.addWidget(self._level_badge)
        name_row.addStretch()

        self._prof_email_lbl = QLabel("")
        self._prof_email_lbl.setStyleSheet("font-size: 11px; color: #94A3B8;")

        code_row = QHBoxLayout()
        code_row.setSpacing(6)
        self._friend_code_lbl = QLabel("Mã bạn bè: ...")
        self._friend_code_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #38BDF8;")
        self._btn_copy_code = QPushButton("Sao chép")
        self._btn_copy_code.setFixedHeight(20)
        self._btn_copy_code.setStyleSheet("padding: 0px 7px; font-size: 10px;")
        self._btn_copy_code.setCursor(Qt.PointingHandCursor)
        self._btn_copy_code.clicked.connect(self._on_copy_friend_code)
        code_row.addWidget(self._friend_code_lbl)
        code_row.addWidget(self._btn_copy_code)
        code_row.addStretch()

        self._prof_sync_badge = QLabel("● Đã đồng bộ")
        self._prof_sync_badge.setStyleSheet("font-size: 10px; font-weight: 700; color: #34D399;")
        meta_col.addLayout(name_row)
        meta_col.addWidget(self._prof_email_lbl)
        meta_col.addLayout(code_row)
        meta_col.addWidget(self._prof_sync_badge)
        hero_row.addLayout(meta_col, 1)

        av_btn_col = QVBoxLayout()
        av_btn_col.setSpacing(4)
        self._btn_customize_avatar = QPushButton("Tùy chỉnh Avatar")
        self._btn_customize_avatar.setObjectName("AccentButton")
        self._btn_customize_avatar.setCursor(Qt.PointingHandCursor)
        self._btn_customize_avatar.setFixedHeight(29)
        self._btn_customize_avatar.setStyleSheet("padding: 2px 10px; font-size: 11px; font-weight: 700;")
        self._btn_customize_avatar.clicked.connect(self._on_open_avatar_customizer)
        av_btn_col.addWidget(self._btn_customize_avatar)

        self._btn_delete_avatar = QPushButton("Xóa ảnh")
        self._btn_delete_avatar.setObjectName("DangerButton")
        self._btn_delete_avatar.setCursor(Qt.PointingHandCursor)
        self._btn_delete_avatar.setFixedHeight(24)
        self._btn_delete_avatar.setStyleSheet("padding: 1px 8px; font-size: 10px;")
        self._btn_delete_avatar.setToolTip("Xóa ảnh đại diện khỏi Supabase Storage để tiết kiệm dung lượng Free")
        self._btn_delete_avatar.clicked.connect(self._on_delete_avatar)
        self._btn_delete_avatar.hide()
        av_btn_col.addWidget(self._btn_delete_avatar)
        hero_row.addLayout(av_btn_col)
        hl.addLayout(hero_row)
        lay.addWidget(hero_card)

        # Presence & Privacy Card
        pres_card, prl = self._card("TRẠNG THÁI & QUYỀN RIÊNG TƯ")
        prow = QHBoxLayout()
        prow.setSpacing(6)
        for pkey in ("online", "away", "busy", "invisible"):
            info = PRESENCE_MODES[pkey]
            pb = QPushButton(info["label"])
            pb.setCheckable(True)
            pb.setFixedHeight(28)
            pb.setCursor(Qt.PointingHandCursor)
            pb.setToolTip(info["desc"])
            pb.clicked.connect(lambda checked=False, k=pkey: self._pick_presence_mode(k))
            self._presence_btns[pkey] = pb
            prow.addWidget(pb, 1)
        prl.addLayout(prow)

        self._edit_custom_status = QLineEdit()
        self._edit_custom_status.setMaxLength(80)
        self._edit_custom_status.setPlaceholderText("Dòng trạng thái tùy chỉnh (VD: Đang leo rank TFT...)")
        self._edit_custom_status.setMinimumHeight(31)
        prl.addWidget(self._edit_custom_status)

        self._chk_show_playing = QCheckBox("Hiện tên game đang chơi cho bạn bè")
        self._chk_show_playing.setChecked(bool(self.db.get_setting("account_show_playing_game", True)))
        prl.addWidget(self._chk_show_playing)

        self._privacy_note_lbl = QLabel("")
        self._privacy_note_lbl.setWordWrap(True)
        self._privacy_note_lbl.setStyleSheet("font-size: 10px; color: #94A3B8;")
        prl.addWidget(self._privacy_note_lbl)
        lay.addWidget(pres_card)

        # Gamer Profile Editor Card
        prof_card, pl = self._card("HỒ SƠ GAME THỦ")
        dn_lbl = QLabel("Tên hiển thị")
        dn_lbl.setStyleSheet("font-size: 12px; color: #A8B3CF; font-weight: 600;")
        self._edit_display_name = QLineEdit()
        self._edit_display_name.setPlaceholderText("Tên hiển thị của bạn...")
        self._edit_display_name.setMinimumHeight(32)
        pl.addWidget(dn_lbl)
        pl.addWidget(self._edit_display_name)

        bio_lbl = QLabel("Giới thiệu ngắn")
        bio_lbl.setStyleSheet("font-size: 12px; color: #A8B3CF; font-weight: 600;")
        self._edit_bio = QLineEdit()
        self._edit_bio.setPlaceholderText("VD: Fan GTA V, VALORANT & RPG...")
        self._edit_bio.setMinimumHeight(32)
        pl.addWidget(bio_lbl)
        pl.addWidget(self._edit_bio)

        col_lbl = QLabel("Màu avatar")
        col_lbl.setStyleSheet("font-size: 12px; color: #A8B3CF; font-weight: 600;")
        pl.addWidget(col_lbl)

        color_row = QHBoxLayout()
        color_row.setSpacing(7)
        for hex_col in ACCOUNT_AVATAR_COLORS:
            sw = QPushButton()
            sw.setFixedSize(26, 26)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip(hex_col)
            sw.clicked.connect(lambda checked=False, c=hex_col: self._pick_avatar_color(c))
            self._color_btns[hex_col] = sw
            color_row.addWidget(sw)
        color_row.addStretch()
        self._btn_save_profile = QPushButton("Lưu hồ sơ")
        self._btn_save_profile.setObjectName("AccentButton")
        self._btn_save_profile.setCursor(Qt.PointingHandCursor)
        self._btn_save_profile.setFixedHeight(32)
        self._btn_save_profile.clicked.connect(self._on_save_profile)
        color_row.addWidget(self._btn_save_profile)
        pl.addLayout(color_row)
        lay.addWidget(prof_card)

        # Cloud Library Sync Card
        sync_card, sl = self._card("ĐỒNG BỘ THƯ VIỆN & THIẾT BỊ")
        self._lib_counts_lbl = QLabel("")
        self._lib_counts_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; font-weight: 600;")
        sl.addWidget(self._lib_counts_lbl)

        self._devices_lbl = QLabel("Thiết bị đồng bộ: Chưa có dữ liệu thiết bị.")
        self._devices_lbl.setWordWrap(True)
        self._devices_lbl.setStyleSheet("font-size: 11px; color: #94A3B8;")
        sl.addWidget(self._devices_lbl)

        self._chk_auto_sync = QCheckBox("Tự động đồng bộ khi thay đổi thư viện hoặc chơi xong")
        self._chk_auto_sync.setChecked(bool(self.db.get_setting("account_auto_sync", True)))
        self._chk_auto_sync.toggled.connect(
            lambda checked: self.db.set_setting("account_auto_sync", bool(checked))
        )
        sl.addWidget(self._chk_auto_sync)

        self._btn_sync_now = QPushButton("Đồng bộ ngay")
        self._btn_sync_now.setObjectName("PlayButton")
        self._btn_sync_now.setCursor(Qt.PointingHandCursor)
        self._btn_sync_now.setFixedHeight(36)
        self._btn_sync_now.clicked.connect(self._on_sync_now)
        sl.addWidget(self._btn_sync_now)
        lay.addWidget(sync_card)

        self._prof_status_lbl = QLabel("")
        self._prof_status_lbl.setWordWrap(True)
        self._prof_status_lbl.hide()
        lay.addWidget(self._prof_status_lbl)

        lay.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Fixed bottom footer
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self._btn_change_pw = QPushButton("Đổi mật khẩu")
        self._btn_change_pw.setObjectName("SecondaryButton")
        self._btn_change_pw.setCursor(Qt.PointingHandCursor)
        self._btn_change_pw.clicked.connect(self._on_change_password)
        foot.addWidget(self._btn_change_pw)
        foot.addStretch()
        self._btn_signout = QPushButton("Đăng xuất")
        self._btn_signout.setObjectName("DangerButton")
        self._btn_signout.setCursor(Qt.PointingHandCursor)
        self._btn_signout.clicked.connect(self._on_signout)
        btn_close = QPushButton("Đóng")
        btn_close.setObjectName("SecondaryButton")
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        foot.addWidget(self._btn_signout)
        foot.addWidget(btn_close)
        outer.addLayout(foot)
        return page

    # ---------- UI Helpers ----------
    def _set_banner(self, label: QLabel, text: str, kind: str = "info") -> None:
        if not text:
            label.clear()
            label.hide()
            return
        palette = {
            "info": ("rgba(56,189,248,0.12)", "#38BDF8", "#BAE6FD"),
            "success": ("rgba(16,185,129,0.14)", "#10B981", "#A7F3D0"),
            "error": ("rgba(239,68,68,0.14)", "#EF4444", "#FECACA"),
        }
        bg, border, fg = palette.get(kind, palette["info"])
        label.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; border-radius: 8px; "
            f"color: {fg}; font-size: 12px; padding: 7px 10px;"
        )
        label.setText(text)
        label.show()

    def _set_auth_mode(self, mode: str) -> None:
        self._mode = "register" if mode == "register" else "login"
        is_reg = self._mode == "register"
        theme = get_current_theme()

        self._tab_login.setChecked(not is_reg)
        self._tab_register.setChecked(is_reg)
        active_css = (
            f"QPushButton {{ background-color: {theme['card_hover']}; color: {theme['accent']}; "
            f"border: 1px solid {theme['accent']}; border-radius: 7px; font-weight: 700; font-size: 13px; }}"
        )
        idle_css = (
            f"QPushButton {{ background-color: transparent; color: {theme['text_muted']}; "
            "border: 1px solid transparent; border-radius: 7px; font-weight: 600; font-size: 13px; }"
            f"QPushButton:hover {{ color: {theme['text_primary']}; }}"
        )
        self._tab_login.setStyleSheet(idle_css if is_reg else active_css)
        self._tab_register.setStyleSheet(active_css if is_reg else idle_css)

        self._reg_name_wrap.setVisible(is_reg)
        self._reg_pw2_wrap.setVisible(is_reg)
        self._btn_forgot.setVisible(not is_reg)
        self._btn_auth_submit.setText("Tạo tài khoản miễn phí" if is_reg else "Đăng nhập")
        self._btn_auth_submit.setObjectName("PlayButton" if is_reg else "AccentButton")
        self._btn_auth_submit.style().unpolish(self._btn_auth_submit)
        self._btn_auth_submit.style().polish(self._btn_auth_submit)
        self._set_banner(self._auth_status_lbl, "")

    def _toggle_pw_echo(self, shown: bool) -> None:
        mode = QLineEdit.Normal if shown else QLineEdit.Password
        self._edit_password.setEchoMode(mode)
        self._edit_password2.setEchoMode(mode)
        self._btn_reveal_pw.setText("Ẩn" if shown else "Hiện")

    def _pick_avatar_color(self, hex_col: str) -> None:
        self._selected_color = hex_col
        self._sync_color_swatches()
        self._sync_avatar_circle(self._edit_display_name.text().strip() or self._prof_name_lbl.text())

    def _pick_presence_mode(self, mode: str) -> None:
        self._selected_presence = mode if mode in PRESENCE_MODES else "online"
        self._sync_presence_buttons()
        self._sync_avatar_circle(self._edit_display_name.text().strip() or self._prof_name_lbl.text())

    def _sync_presence_buttons(self) -> None:
        for pkey, btn in self._presence_btns.items():
            sel = pkey == self._selected_presence
            col = PRESENCE_MODES[pkey]["color"]
            btn.setChecked(sel)
            btn.setStyleSheet(
                f"QPushButton {{ background-color: rgba(255,255,255,0.08); border: 1.5px solid {col}; "
                f"border-radius: 7px; color: {col}; font-size: 11px; font-weight: 800; padding: 0px 4px; }}"
                if sel
                else "QPushButton { background-color: #162033; border: 1px solid #2A3752; "
                "border-radius: 7px; color: #94A3B8; font-size: 11px; font-weight: 600; padding: 0px 4px; }"
            )
        is_inv = self._selected_presence == "invisible"
        self._chk_show_playing.setEnabled(not is_inv)
        if is_inv:
            self._privacy_note_lbl.setText(
                "Bảo mật server: Khi bật Ẩn trạng thái, máy chủ chỉ trả về Offline, ẩn game đang chơi và ngừng gửi heartbeat."
            )
            self._privacy_note_lbl.setStyleSheet("font-size: 10px; color: #38BDF8;")
        else:
            self._privacy_note_lbl.setText(PRESENCE_MODES[self._selected_presence]["desc"])
            self._privacy_note_lbl.setStyleSheet("font-size: 10px; color: #94A3B8;")

    def _sync_color_swatches(self) -> None:
        for hex_col, btn in self._color_btns.items():
            selected = hex_col.lower() == self._selected_color.lower()
            border = "2.5px solid #F8FAFC" if selected else "1px solid rgba(255,255,255,0.18)"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hex_col}; border: {border}; border-radius: 13px; padding: 0px; }}"
                f"QPushButton:hover {{ border: 2px solid #E2E8F0; }}"
            )

    def _sync_avatar_circle(self, display_name: str) -> None:
        local_av = str(self.db.get_setting("account_avatar_local", "") or "").strip()
        remote_av = str(self.db.get_setting("account_avatar_path", "") or "").strip()
        has_local_photo = bool(local_av and Path(local_av).is_file() and not self._selected_preset)
        self._btn_delete_avatar.setVisible(bool(has_local_photo or remote_av))

        if has_local_photo or self._selected_frame != "none" or self._selected_preset:
            pm = render_avatar_pixmap(
                60,
                display_name=display_name,
                avatar_color=self._selected_color,
                photo_path=local_av if has_local_photo else "",
                avatar_frame=self._selected_frame,
                avatar_preset=self._selected_preset,
                presence_dot=self._selected_presence,
                dot_border_color=get_current_theme()["card"],
            )
            self._avatar_circle.setPixmap(pm)
            self._avatar_circle.setText("")
            self._avatar_circle.setStyleSheet("background: transparent;")
            return

        self._avatar_circle.clear()
        initial = (display_name.strip()[:1] or "N").upper()
        fg = avatar_contrast_text(self._selected_color)
        self._avatar_circle.setText(initial)
        self._avatar_circle.setStyleSheet(
            f"background-color: {self._selected_color}; color: {fg}; "
            "font-size: 24px; font-weight: 800; border-radius: 31px;"
        )

    def _update_devices_label(self, devices: list) -> None:
        if not devices:
            self._devices_lbl.setText("Thiết bị đồng bộ: Chưa có thiết bị nào được ghi nhận.")
            return
        parts = []
        for d in devices[:3]:
            if not isinstance(d, dict):
                continue
            dname = str(d.get("device_name") or "PC")
            dver = str(d.get("app_version") or "").strip()
            parts.append(f"{dname} (v{dver})" if dver else dname)
        if parts:
            extra = f" +{len(devices) - 3}" if len(devices) > 3 else ""
            self._devices_lbl.setText("Thiết bị đồng bộ: " + "  •  ".join(parts) + extra)

    def _refresh_view(self) -> None:
        sess = load_session_from_db(self.db)
        if sess is None:
            self._stack.setCurrentIndex(0)
            return
        prof = load_profile_from_db(self.db)
        self._selected_color = prof.avatar_color or "#38BDF8"
        self._selected_frame = prof.avatar_frame or "none"
        self._selected_preset = prof.avatar_preset or ""
        self._selected_presence = prof.presence_mode or "online"
        self._prof_name_lbl.setText(prof.display_name or "Game thủ")
        self._prof_email_lbl.setText(prof.email)
        fc = prof.friend_code or "(Đang tạo mã...)"
        self._friend_code_lbl.setText(f"Mã bạn bè: {fc}")
        self._btn_copy_code.setEnabled(bool(prof.friend_code))

        last_txt = format_sync_time(prof.last_synced_at)
        self._prof_sync_badge.setText(f"● Đã đồng bộ • {last_txt}" if prof.last_synced_at else "● Sẵn sàng đồng bộ")
        self._edit_display_name.setText(prof.display_name)
        self._edit_bio.setText(prof.bio)
        self._edit_custom_status.setText(prof.custom_status)
        self._chk_show_playing.setChecked(bool(prof.show_playing_game))
        self._chk_auto_sync.blockSignals(True)
        self._chk_auto_sync.setChecked(bool(self.db.get_setting("account_auto_sync", True)))
        self._chk_auto_sync.blockSignals(False)
        self._btn_change_pw.setText(
            "Đặt mật khẩu bổ sung" if sess.auth_provider == "google" else "Đổi mật khẩu"
        )
        self._sync_presence_buttons()
        self._sync_color_swatches()
        self._sync_avatar_circle(prof.display_name)

        all_games = self.db.list_games(include_hidden=True)
        g_cnt = len(all_games)
        f_cnt = len(self.db.list_folders())
        s_cnt = len(self.db.list_all_play_sessions(limit=500))
        total_sec = sum(max(0, int(g.total_playtime_seconds or 0)) for g in all_games)
        lv, pct = compute_gamer_level(total_sec)
        self._level_badge.setText(f"Lv.{lv}")
        self._level_badge.setToolTip(f"Tổng thời gian chơi: {total_sec / 3600:.1f} giờ • Tiến độ lên cấp: {pct}%")
        kb = estimate_cloud_footprint_kb(self.db)
        self._lib_counts_lbl.setText(
            f"Thư viện: {g_cnt} game  •  {f_cnt} thư mục  •  {s_cnt} phiên chơi  (~{kb:.0f} KB Cloud)"
        )
        self._stack.setCurrentIndex(1)

    def _set_busy(self, busy: bool, oauth_wait: bool = False) -> None:
        for w in (
            self._btn_google,
            self._tab_login,
            self._tab_register,
            self._btn_auth_submit,
            self._btn_forgot,
            self._btn_customize_avatar,
            self._btn_delete_avatar,
            self._btn_save_profile,
            self._btn_sync_now,
            self._btn_change_pw,
            self._btn_signout,
        ):
            w.setEnabled(not busy)
        self._oauth_wait_row.setVisible(bool(busy and oauth_wait))

    def _start_worker(
        self, action: str, banner_lbl: QLabel, loading_text: str, oauth_wait: bool = False, **kwargs
    ) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._set_busy(True, oauth_wait=oauth_wait)
        self._set_banner(banner_lbl, loading_text, "info")
        self._worker = _AccountWorker(action, self.db, **kwargs)
        if oauth_wait:
            self._worker.oauth_url_ready.connect(lambda u: setattr(self, "_last_oauth_url", u))
        self._worker.done.connect(self._on_worker_done)
        self._worker.start()

    # ---------- Action Handlers ----------
    def _on_google_signin(self) -> None:
        self._oauth_cancel_evt.clear()
        self._last_oauth_url = ""
        self._start_worker(
            "google_signin",
            self._auth_status_lbl,
            "Đang mở trình duyệt để đăng nhập Google... (Chọn tài khoản xong app sẽ tự vào.)",
            oauth_wait=True,
            cancel_event=self._oauth_cancel_evt,
        )

    def _on_cancel_google(self) -> None:
        self._oauth_cancel_evt.set()
        self._set_banner(self._auth_status_lbl, "Đang hủy chờ đăng nhập Google...", "info")

    def _on_copy_friend_code(self) -> None:
        fc = str(self.db.get_setting("account_friend_code", "") or "").strip()
        if fc:
            QApplication.clipboard().setText(fc)
            self._set_banner(self._prof_status_lbl, f"Đã sao chép mã bạn bè: {fc}", "success")

    def _submit_auth(self) -> None:
        email = self._edit_email.text().strip()
        pw = self._edit_password.text()
        if not email or "@" not in email:
            self._set_banner(self._auth_status_lbl, "Vui lòng nhập địa chỉ email hợp lệ.", "error")
            return
        if len(pw) < 6:
            self._set_banner(self._auth_status_lbl, "Mật khẩu phải có ít nhất 6 ký tự.", "error")
            return
        if self._mode == "register":
            pw2 = self._edit_password2.text()
            if pw != pw2:
                self._set_banner(self._auth_status_lbl, "Xác nhận mật khẩu chưa khớp.", "error")
                return
            disp = self._edit_reg_name.text().strip()
            self._start_worker(
                "signup",
                self._auth_status_lbl,
                "Đang tạo tài khoản & đồng bộ...",
                email=email,
                password=pw,
                display_name=disp,
            )
        else:
            self._start_worker(
                "signin",
                self._auth_status_lbl,
                "Đang đăng nhập & đồng bộ thư viện...",
                email=email,
                password=pw,
            )

    def _on_forgot_password(self) -> None:
        email = self._edit_email.text().strip()
        if not email or "@" not in email:
            self._set_banner(self._auth_status_lbl, "Hãy nhập email của bạn ở trên trước khi bấm Quên mật khẩu.", "error")
            return
        self._start_worker(
            "reset",
            self._auth_status_lbl,
            "Đang gửi hướng dẫn đặt lại mật khẩu...",
            email=email,
        )

    def _on_open_avatar_customizer(self) -> None:
        from .avatar_dialog import AvatarCustomizerDialog

        local_av = str(self.db.get_setting("account_avatar_local", "") or "").strip()
        remote_av = str(self.db.get_setting("account_avatar_path", "") or "").strip()
        g_url = str(self.db.get_setting("account_google_avatar_url", "") or "").strip()
        dlg = AvatarCustomizerDialog(
            display_name=self._edit_display_name.text().strip() or self._prof_name_lbl.text(),
            avatar_color=self._selected_color,
            avatar_frame=self._selected_frame,
            avatar_preset=self._selected_preset,
            current_photo_path=local_av,
            has_remote_photo=bool(remote_av),
            google_avatar_url=g_url,
            parent=self,
        )
        if not dlg.exec_():
            return
        self._selected_color = dlg.result_color
        self._selected_frame = dlg.result_frame
        self._selected_preset = dlg.result_preset
        if dlg.result_mode == "photo" and dlg.result_jpeg_bytes:
            self._start_worker(
                "upload_avatar_bytes",
                self._prof_status_lbl,
                "Đang nén & tải avatar mới lên Cloud...",
                jpeg_bytes=dlg.result_jpeg_bytes,
                avatar_frame=self._selected_frame,
                avatar_preset="",
                avatar_color=self._selected_color,
            )
        elif dlg.result_mode == "google":
            self._start_worker(
                "import_google_avatar",
                self._prof_status_lbl,
                "Đang nhập ảnh đại diện từ Google...",
                avatar_frame=self._selected_frame,
            )
        elif dlg.result_mode == "delete_photo":
            self._on_delete_avatar()
        else:
            self._on_save_profile()

    def _on_delete_avatar(self) -> None:
        self._start_worker("delete_avatar", self._prof_status_lbl, "Đang xóa ảnh đại diện...")

    def _on_save_profile(self) -> None:
        disp = self._edit_display_name.text().strip()
        bio = self._edit_bio.text().strip()
        cstatus = self._edit_custom_status.text().strip()[:80]
        show_game = self._chk_show_playing.isChecked()
        self._start_worker(
            "update_profile",
            self._prof_status_lbl,
            "Đang lưu hồ sơ & trạng thái...",
            display_name=disp,
            avatar_color=self._selected_color,
            avatar_frame=self._selected_frame,
            avatar_preset=self._selected_preset,
            bio=bio,
            presence_mode=self._selected_presence,
            custom_status=cstatus,
            show_playing_game=show_game,
        )

    def _on_sync_now(self) -> None:
        self._start_worker("sync", self._prof_status_lbl, "Đang đồng bộ 2 chiều với máy chủ Nexus...")

    def _on_change_password(self) -> None:
        sess = load_session_from_db(self.db)
        is_google = bool(sess and sess.auth_provider == "google")
        dlg = _ChangePasswordDialog(is_google_user=is_google, parent=self)
        if dlg.exec_() and dlg.new_password:
            self._start_worker(
                "change_password",
                self._prof_status_lbl,
                "Đang cập nhật mật khẩu...",
                password=dlg.new_password,
            )

    def _on_signout(self) -> None:
        ans = QMessageBox.question(
            self,
            "Đăng xuất",
            "Đăng xuất khỏi tài khoản Nexus?\n(Toàn bộ game & thư mục trên máy này vẫn được giữ nguyên.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self._start_worker("signout", self._prof_status_lbl, "Đang đăng xuất...")

    def _on_worker_done(self, action: str, ok: bool, msg: str, payload) -> None:
        self._set_busy(False, oauth_wait=False)
        if action == "load_devices":
            if ok and isinstance(payload, list):
                self._update_devices_label(payload)
            return
        if action in ("signin", "google_signin", "signup", "reset"):
            self._set_banner(self._auth_status_lbl, msg, "success" if ok else "error")
            if ok and action in ("signin", "google_signin"):
                self._edit_password.clear()
                self._set_banner(self._prof_status_lbl, msg, "success")
                self._refresh_view()
                self.account_changed.emit()
                if isinstance(payload, dict) and (
                    payload.get("pulled_games", 0) > 0 or payload.get("pulled_folders", 0) > 0
                ):
                    self.library_changed.emit()
            elif ok and action == "signup":
                self._edit_password.clear()
                self._edit_password2.clear()
                if isinstance(payload, dict) and payload.get("signed_in"):
                    self._set_banner(self._prof_status_lbl, msg, "success")
                    self._refresh_view()
                    self.account_changed.emit()
                    st = payload.get("stats") or {}
                    if st.get("pulled_games", 0) > 0 or st.get("pulled_folders", 0) > 0:
                        self.library_changed.emit()
        elif action == "signout":
            self._set_banner(self._prof_status_lbl, "")
            self._set_banner(self._auth_status_lbl, msg, "info")
            self._refresh_view()
            self.account_changed.emit()
        else:
            self._set_banner(self._prof_status_lbl, msg, "success" if ok else "error")
            if ok:
                self._refresh_view()
                if action in ("update_profile", "upload_avatar", "upload_avatar_bytes", "import_google_avatar", "delete_avatar"):
                    self.account_changed.emit()
                elif action == "sync":
                    self.account_changed.emit()
                    if isinstance(payload, dict):
                        if isinstance(payload.get("devices"), list):
                            self._update_devices_label(payload["devices"])
                        if (
                            payload.get("pulled_games", 0) > 0
                            or payload.get("pulled_folders", 0) > 0
                            or payload.get("merged_games", 0) > 0
                        ):
                            self.library_changed.emit()

    def _stop_worker(self) -> None:
        self._oauth_cancel_evt.set()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(2500)

    def reject(self) -> None:
        self._stop_worker()
        super().reject()

    def closeEvent(self, event) -> None:
        self._stop_worker()
        super().closeEvent(event)
