from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...config import PRESENCE_MODES
from ...database import GameDatabase
from ...models import Game
from ...social_sync import (
    MAX_MESSAGE_LENGTH,
    DirectMessage,
    FriendProfile,
    FriendRequest,
    SocialSnapshot,
    SocialSyncClient,
    SquadInfo,
    SquadMessage,
)
from ...supabase_sync import load_profile_from_db, load_session_from_db
from ..avatar_utils import render_avatar_pixmap
from ..theme import get_current_theme


class _SocialTaskWorker(QThread):
    done = pyqtSignal(str, bool, str, object)

    def __init__(self, action: str, db: GameDatabase, **kwargs):
        super().__init__()
        self._action = action
        self._db = db
        self._kwargs = kwargs

    def run(self):
        client = SocialSyncClient()
        try:
            act = self._action
            if act == "snapshot":
                ok, msg, snap = client.fetch_social_snapshot(self._db)
                self.done.emit(act, ok, msg, snap)
            elif act == "add_friend":
                ok, msg = client.send_friend_request(self._db, self._kwargs["friend_code"])
                self.done.emit(act, ok, msg, None)
            elif act == "respond":
                ok, msg = client.respond_friend_request(
                    self._db, self._kwargs["friendship_id"], self._kwargs["accept"]
                )
                self.done.emit(act, ok, msg, None)
            elif act == "remove":
                ok, msg = client.remove_friendship(self._db, self._kwargs["friendship_id"])
                self.done.emit(act, ok, msg, self._kwargs["friendship_id"])
            elif act == "block":
                ok, msg = client.block_user(self._db, self._kwargs["friendship_id"])
                self.done.emit(act, ok, msg, self._kwargs["friendship_id"])
            elif act == "load_chat":
                ok, msg, msgs = client.fetch_conversation(
                    self._db,
                    self._kwargs["peer_id"],
                    limit=50,
                    before_id=self._kwargs.get("before_id"),
                    after_id=self._kwargs.get("after_id"),
                )
                if ok and not self._kwargs.get("before_id"):
                    client.mark_conversation_read(self._db, self._kwargs["peer_id"])
                self.done.emit(
                    act,
                    ok,
                    msg,
                    {
                        "peer_id": self._kwargs["peer_id"],
                        "messages": msgs,
                        "mode": "older"
                        if self._kwargs.get("before_id")
                        else ("newer" if self._kwargs.get("after_id") else "initial"),
                    },
                )
            elif act == "send_msg":
                ok, msg, dm = client.send_message(
                    self._db,
                    self._kwargs["peer_id"],
                    self._kwargs["body"],
                    msg_type=self._kwargs.get("msg_type", "text"),
                    meta=self._kwargs.get("meta"),
                )
                self.done.emit(act, ok, msg, dm)
            elif act == "recall":
                ok, msg = client.recall_message(self._db, self._kwargs["message_id"])
                self.done.emit(act, ok, msg, self._kwargs["message_id"])
            elif act == "send_image":
                ok, msg, dm = client.send_image_message(
                    self._db, self._kwargs["peer_id"], Path(self._kwargs["image_path"])
                )
                self.done.emit(act, ok, msg, dm)
            elif act == "dl_image":
                local = client.download_chat_image(self._db, self._kwargs["remote_path"])
                self.done.emit(
                    act,
                    bool(local),
                    "",
                    {"remote_path": self._kwargs["remote_path"], "local_path": local},
                )
            elif act == "squad_list":
                ok, msg, items = client.list_my_squads(self._db)
                self.done.emit(act, ok, msg, items)
            elif act == "squad_create":
                ok, msg, info = client.create_squad(
                    self._db,
                    self._kwargs["name"],
                    accent_color=self._kwargs.get("accent_color", "#38BDF8"),
                )
                self.done.emit(act, ok, msg, info)
            elif act == "squad_join":
                ok, msg, info = client.join_squad_by_code(self._db, self._kwargs["invite_code"])
                self.done.emit(act, ok, msg, info)
            elif act == "squad_leave":
                ok, msg = client.leave_squad(self._db, self._kwargs["squad_id"])
                self.done.emit(act, ok, msg, self._kwargs["squad_id"])
            elif act == "squad_msgs":
                ok, msg, items = client.fetch_squad_messages(self._db, self._kwargs["squad_id"], limit=50)
                self.done.emit(act, ok, msg, {"squad_id": self._kwargs["squad_id"], "messages": items})
            elif act == "squad_send":
                ok, msg, sm = client.send_squad_message(
                    self._db, self._kwargs["squad_id"], self._kwargs["body"]
                )
                self.done.emit(act, ok, msg, sm)
        except Exception as exc:
            self.done.emit(self._action, False, str(exc), None)
        finally:
            client.close()


class _FriendRow(QPushButton):
    context_requested = pyqtSignal(object, object)

    def __init__(self, friend: FriendProfile, selected: bool = False, parent=None):
        super().__init__(parent)
        self.friend = friend
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(58)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.context_requested.emit(self.friend, self.mapToGlobal(pos)))
        theme = get_current_theme()
        bg = theme["nav_active_bg"] if selected else "transparent"
        border = theme["accent"] if selected else "transparent"
        self.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; border: 1px solid {border}; border-radius: 10px; text-align: left; }}"
            f"QPushButton:hover {{ background-color: {theme['card_hover']}; }}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(9)

        av = QLabel()
        av.setFixedSize(38, 38)
        av.setAttribute(Qt.WA_TransparentForMouseEvents)
        av.setPixmap(
            render_avatar_pixmap(
                38,
                display_name=friend.display_name,
                avatar_color=friend.avatar_color,
                photo_path=friend.avatar_local_path,
                avatar_frame=friend.avatar_frame,
                avatar_preset=friend.avatar_preset,
                presence_dot=friend.effective_status,
                dot_border_color=theme["card"],
            )
        )
        row.addWidget(av)

        col = QVBoxLayout()
        col.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(5)
        name_lbl = QLabel(friend.display_name)
        name_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        name_lbl.setStyleSheet(f"color: {theme['text_primary']}; font-size: 12px; font-weight: 700; background: transparent;")
        lv_lbl = QLabel(f"Lv.{friend.gamer_level}")
        lv_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        lv_lbl.setStyleSheet(f"color: {theme['text_muted']}; font-size: 10px; font-weight: 600; background: transparent;")
        top.addWidget(name_lbl)
        top.addWidget(lv_lbl)
        top.addStretch()
        col.addLayout(top)

        if friend.current_game:
            sub_txt = f"Đang chơi: {friend.current_game}"
            sub_col = "#34D399"
        elif friend.custom_status:
            sub_txt = friend.custom_status
            sub_col = theme["text_secondary"]
        else:
            st_lbl = PRESENCE_MODES.get(friend.effective_status, {"label": "Ngoại tuyến"})["label"]
            sub_txt = st_lbl if friend.effective_status != "offline" else "Ngoại tuyến"
            sub_col = theme["text_muted"]
        sub_lbl = QLabel(sub_txt)
        sub_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        sub_lbl.setStyleSheet(f"color: {sub_col}; font-size: 10px; background: transparent;")
        col.addWidget(sub_lbl)
        row.addLayout(col, 1)

        if friend.unread_count > 0:
            bdg = QLabel(str(min(99, friend.unread_count)))
            bdg.setAlignment(Qt.AlignCenter)
            bdg.setFixedHeight(19)
            bdg.setMinimumWidth(19)
            bdg.setAttribute(Qt.WA_TransparentForMouseEvents)
            bdg.setStyleSheet(
                "background-color: #EF4444; color: #FFFFFF; border-radius: 9px; "
                "font-size: 10px; font-weight: 800; padding: 0px 5px;"
            )
            row.addWidget(bdg)


class FriendsChatView(QWidget):
    login_requested = pyqtSignal()
    presence_change_requested = pyqtSignal(str)
    launch_game_by_title = pyqtSignal(str)
    badge_updated = pyqtSignal(int)
    toast_requested = pyqtSignal(str, str)

    def __init__(self, db: GameDatabase, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self._snapshot = SocialSnapshot()
        self._selected_peer_id: str = ""
        self._messages: list[DirectMessage] = []
        self._has_more_older = False
        self._left_tab = "friends"  # "friends" | "requests" | "squads"
        self._squads: list[SquadInfo] = []
        self._selected_squad_id: int = 0
        self._squad_messages: list[SquadMessage] = []
        self._image_cache_paths: dict[str, str] = {}
        self._image_pending: set[str] = set()
        self._workers: list[_SocialTaskWorker] = []
        self._games_provider = lambda: []
        self._running_title_provider = lambda: ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._gate_stack = QStackedWidget()
        self._gate_stack.addWidget(self._build_signed_out_gate())
        self._gate_stack.addWidget(self._build_social_workspace())
        root.addWidget(self._gate_stack, 1)

        self.refresh_auth_state()

    def set_context_providers(self, games_fn, running_title_fn) -> None:
        self._games_provider = games_fn
        self._running_title_provider = running_title_fn

    def active_chat_peer_id(self) -> str:
        return self._selected_peer_id if self.isVisible() else ""

    def _build_signed_out_gate(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignCenter)
        card = QFrame()
        card.setObjectName("MonitorCard")
        card.setFixedWidth(420)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(28, 28, 28, 28)
        cl.setSpacing(12)
        title = QLabel("Bạn bè & Chat Nexus")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #F8FAFC;")
        desc = QLabel(
            "Đăng nhập tài khoản Nexus (Email hoặc Google) để kết bạn bằng Mã bạn bè, "
            "xem trạng thái Online/Offline/Ẩn, chat 1-1 và mời chơi game cùng bạn bè."
        )
        desc.setWordWrap(True)
        desc.setAlignment(Qt.AlignCenter)
        desc.setStyleSheet("font-size: 13px; color: #94A3B8;")
        btn = QPushButton("Đăng nhập / Đăng ký")
        btn.setObjectName("AccentButton")
        btn.setFixedHeight(40)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(self.login_requested.emit)
        cl.addWidget(title)
        cl.addWidget(desc)
        cl.addWidget(btn)
        lay.addWidget(card)
        return page

    def _build_social_workspace(self) -> QWidget:
        wrap = QWidget()
        outer = QHBoxLayout(wrap)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(12)

        # ---- Left Column: My code, quick status, add friend, friends/requests ----
        left_card = QFrame()
        left_card.setObjectName("MonitorCard")
        left_card.setFixedWidth(324)
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(12, 12, 12, 12)
        ll.setSpacing(9)

        # Self code & copy
        code_row = QHBoxLayout()
        code_row.setSpacing(6)
        self._my_code_lbl = QLabel("Mã bạn bè: ...")
        self._my_code_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #38BDF8;")
        btn_copy = QPushButton("Sao chép")
        btn_copy.setFixedHeight(24)
        btn_copy.setStyleSheet("padding: 1px 8px; font-size: 10px;")
        btn_copy.setCursor(Qt.PointingHandCursor)
        btn_copy.clicked.connect(self._copy_own_code)
        code_row.addWidget(self._my_code_lbl, 1)
        code_row.addWidget(btn_copy)
        ll.addLayout(code_row)

        # Quick status strip
        st_row = QHBoxLayout()
        st_row.setSpacing(4)
        self._status_btns: dict[str, QPushButton] = {}
        for skey, short_lbl in (("online", "Online"), ("away", "Vắng"), ("busy", "Bận"), ("invisible", "Ẩn")):
            b = QPushButton(short_lbl)
            b.setCheckable(True)
            b.setFixedHeight(25)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda checked=False, k=skey: self._on_pick_status(k))
            self._status_btns[skey] = b
            st_row.addWidget(b, 1)
        ll.addLayout(st_row)

        # Add friend by code
        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self._add_code_edit = QLineEdit()
        self._add_code_edit.setPlaceholderText("Mã bạn (vd: Ten#1234)")
        self._add_code_edit.setFixedHeight(32)
        self._add_code_edit.returnPressed.connect(self._on_add_friend)
        btn_add = QPushButton("+ Kết bạn")
        btn_add.setObjectName("AccentButton")
        btn_add.setFixedHeight(32)
        btn_add.setStyleSheet("padding: 0px 10px; font-size: 11px; font-weight: 700;")
        btn_add.setCursor(Qt.PointingHandCursor)
        btn_add.clicked.connect(self._on_add_friend)
        add_row.addWidget(self._add_code_edit, 1)
        add_row.addWidget(btn_add)
        ll.addLayout(add_row)

        # Tabs: Friends | Requests | Squads
        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        self._btn_tab_friends = QPushButton("Bạn bè (0)")
        self._btn_tab_friends.setCheckable(True)
        self._btn_tab_friends.setFixedHeight(30)
        self._btn_tab_friends.setCursor(Qt.PointingHandCursor)
        self._btn_tab_friends.clicked.connect(lambda: self._switch_left_tab("friends"))
        self._btn_tab_requests = QPushButton("Lời mời (0)")
        self._btn_tab_requests.setCheckable(True)
        self._btn_tab_requests.setFixedHeight(30)
        self._btn_tab_requests.setCursor(Qt.PointingHandCursor)
        self._btn_tab_requests.clicked.connect(lambda: self._switch_left_tab("requests"))
        self._btn_tab_squads = QPushButton("Nhóm (0)")
        self._btn_tab_squads.setCheckable(True)
        self._btn_tab_squads.setFixedHeight(30)
        self._btn_tab_squads.setCursor(Qt.PointingHandCursor)
        self._btn_tab_squads.clicked.connect(lambda: self._switch_left_tab("squads"))
        tab_row.addWidget(self._btn_tab_friends, 1)
        tab_row.addWidget(self._btn_tab_requests, 1)
        tab_row.addWidget(self._btn_tab_squads, 1)
        ll.addLayout(tab_row)

        # Scrollable list
        self._left_scroll = QScrollArea()
        self._left_scroll.setWidgetResizable(True)
        self._left_scroll.setFrameShape(QFrame.NoFrame)
        self._left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._left_container = QWidget()
        self._left_list_lay = QVBoxLayout(self._left_container)
        self._left_list_lay.setContentsMargins(0, 2, 2, 2)
        self._left_list_lay.setSpacing(4)
        self._left_list_lay.addStretch()
        self._left_scroll.setWidget(self._left_container)
        ll.addWidget(self._left_scroll, 1)

        btn_refresh = QPushButton("Làm mới danh sách")
        btn_refresh.setObjectName("SecondaryButton")
        btn_refresh.setFixedHeight(30)
        btn_refresh.setCursor(Qt.PointingHandCursor)
        btn_refresh.clicked.connect(self.refresh_snapshot)
        ll.addWidget(btn_refresh)
        outer.addWidget(left_card)

        # ---- Right Column: 1-on-1 Chat Panel ----
        chat_card = QFrame()
        chat_card.setObjectName("MonitorCard")
        cl = QVBoxLayout(chat_card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(10)

        # Chat header
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self._chat_avatar_lbl = QLabel()
        self._chat_avatar_lbl.setFixedSize(38, 38)
        self._chat_avatar_lbl.setCursor(Qt.PointingHandCursor)
        self._chat_avatar_lbl.setToolTip("Bấm để xem hồ sơ bạn bè")
        self._chat_avatar_lbl.mousePressEvent = lambda ev: self._open_peer_profile() if ev.button() == Qt.LeftButton else None
        self._chat_avatar_lbl.hide()
        hdr.addWidget(self._chat_avatar_lbl)

        hcol = QVBoxLayout()
        hcol.setSpacing(1)
        self._chat_title_lbl = QLabel("Chọn một người bạn hoặc nhóm để trò chuyện")
        self._chat_title_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #F8FAFC;")
        self._chat_sub_lbl = QLabel("Nhắn văn bản nhẹ (≤ 500 ký tự), gửi ảnh nén hoặc thẻ mời chơi game.")
        self._chat_sub_lbl.setStyleSheet("font-size: 11px; color: #94A3B8;")
        hcol.addWidget(self._chat_title_lbl)
        hcol.addWidget(self._chat_sub_lbl)
        hdr.addLayout(hcol, 1)

        self._btn_peer_profile = QPushButton("Hồ sơ")
        self._btn_peer_profile.setObjectName("SecondaryButton")
        self._btn_peer_profile.setFixedHeight(32)
        self._btn_peer_profile.setCursor(Qt.PointingHandCursor)
        self._btn_peer_profile.clicked.connect(self._open_peer_profile)
        self._btn_peer_profile.hide()
        hdr.addWidget(self._btn_peer_profile)

        self._btn_copy_squad_code = QPushButton("Chép mã")
        self._btn_copy_squad_code.setObjectName("SecondaryButton")
        self._btn_copy_squad_code.setFixedHeight(32)
        self._btn_copy_squad_code.setCursor(Qt.PointingHandCursor)
        self._btn_copy_squad_code.clicked.connect(self._copy_active_squad_code)
        self._btn_copy_squad_code.hide()
        hdr.addWidget(self._btn_copy_squad_code)

        self._btn_invite_game = QPushButton("Mời chơi")
        self._btn_invite_game.setObjectName("PlayButton")
        self._btn_invite_game.setFixedHeight(32)
        self._btn_invite_game.setCursor(Qt.PointingHandCursor)
        self._btn_invite_game.clicked.connect(self._on_invite_game_clicked)
        self._btn_invite_game.hide()
        hdr.addWidget(self._btn_invite_game)
        cl.addLayout(hdr)

        # Load older button
        self._btn_load_older = QPushButton("Tải tin nhắn cũ hơn")
        self._btn_load_older.setObjectName("GhostButton")
        self._btn_load_older.setCursor(Qt.PointingHandCursor)
        self._btn_load_older.setStyleSheet("font-size: 11px; color: #38BDF8; padding: 3px;")
        self._btn_load_older.clicked.connect(self._on_load_older)
        self._btn_load_older.hide()
        cl.addWidget(self._btn_load_older)

        # Messages scroll area
        self._msg_scroll = QScrollArea()
        self._msg_scroll.setWidgetResizable(True)
        self._msg_scroll.setFrameShape(QFrame.NoFrame)
        self._msg_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._msg_container = QWidget()
        self._msg_lay = QVBoxLayout(self._msg_container)
        self._msg_lay.setContentsMargins(2, 4, 6, 4)
        self._msg_lay.setSpacing(8)
        self._msg_lay.addStretch()
        self._msg_scroll.setWidget(self._msg_container)
        cl.addWidget(self._msg_scroll, 1)

        # Composer row
        comp_row = QHBoxLayout()
        comp_row.setSpacing(8)
        self._btn_send_img = QPushButton("Ảnh")
        self._btn_send_img.setObjectName("SecondaryButton")
        self._btn_send_img.setFixedSize(54, 38)
        self._btn_send_img.setEnabled(False)
        self._btn_send_img.setCursor(Qt.PointingHandCursor)
        self._btn_send_img.setToolTip("Gửi ảnh đã nén nhẹ (≤ 95 KB JPEG)")
        self._btn_send_img.clicked.connect(self._on_send_image_clicked)
        self._msg_edit = QLineEdit()
        self._msg_edit.setMaxLength(MAX_MESSAGE_LENGTH)
        self._msg_edit.setPlaceholderText("Nhập tin nhắn... (tối đa 500 ký tự)")
        self._msg_edit.setFixedHeight(38)
        self._msg_edit.setEnabled(False)
        self._msg_edit.returnPressed.connect(self._on_send_message)
        self._btn_send = QPushButton("Gửi")
        self._btn_send.setObjectName("AccentButton")
        self._btn_send.setFixedSize(76, 38)
        self._btn_send.setEnabled(False)
        self._btn_send.setCursor(Qt.PointingHandCursor)
        self._btn_send.clicked.connect(self._on_send_message)
        comp_row.addWidget(self._btn_send_img)
        comp_row.addWidget(self._msg_edit, 1)
        comp_row.addWidget(self._btn_send)
        cl.addLayout(comp_row)

        outer.addWidget(chat_card, 1)
        return wrap

    def _spawn(self, action: str, **kwargs) -> None:
        w = _SocialTaskWorker(action, self.db, **kwargs)
        w.done.connect(self._on_worker_done)
        w.finished.connect(lambda wk=w: self._workers.remove(wk) if wk in self._workers else None)
        self._workers.append(w)
        w.start()

    def refresh_auth_state(self) -> None:
        sess = load_session_from_db(self.db)
        if sess is None:
            self._gate_stack.setCurrentIndex(0)
            self._selected_peer_id = ""
            self._selected_squad_id = 0
            self._messages = []
            self._squad_messages = []
            return
        self._gate_stack.setCurrentIndex(1)
        prof = load_profile_from_db(self.db)
        fc = prof.friend_code or "(Đang đồng bộ...)"
        self._my_code_lbl.setText(f"Mã bạn: {fc}")
        self._sync_status_buttons(prof.presence_mode)
        self._sync_tab_styles()

    def _sync_status_buttons(self, mode: str) -> None:
        for k, b in self._status_btns.items():
            sel = k == mode
            col = PRESENCE_MODES.get(k, {"color": "#38BDF8"})["color"]
            b.setChecked(sel)
            if sel:
                b.setStyleSheet(
                    f"QPushButton {{ background-color: rgba(255,255,255,0.08); border: 1.5px solid {col}; "
                    f"border-radius: 6px; color: {col}; font-size: 10px; font-weight: 800; padding: 0px 2px; }}"
                )
            else:
                b.setStyleSheet(
                    "QPushButton { background-color: #162033; border: 1px solid #2A3752; "
                    "border-radius: 6px; color: #94A3B8; font-size: 10px; font-weight: 600; padding: 0px 2px; }"
                )

    def _sync_tab_styles(self) -> None:
        theme = get_current_theme()
        for btn, active in (
            (self._btn_tab_friends, self._left_tab == "friends"),
            (self._btn_tab_requests, self._left_tab == "requests"),
            (self._btn_tab_squads, self._left_tab == "squads"),
        ):
            btn.setChecked(active)
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {theme['card_hover']}; color: {theme['accent']}; "
                f"border: 1px solid {theme['accent']}; border-radius: 7px; font-size: 10px; font-weight: 700; padding: 0px 2px; }}"
                if active
                else f"QPushButton {{ background-color: transparent; color: {theme['text_muted']}; "
                f"border: 1px solid {theme['border']}; border-radius: 7px; font-size: 10px; font-weight: 600; padding: 0px 2px; }}"
            )

    def _switch_left_tab(self, tab: str) -> None:
        self._left_tab = tab
        self._sync_tab_styles()
        if tab == "squads" and load_session_from_db(self.db) is not None and not self._squads:
            self._spawn("squad_list")
        self._render_left_list()

    def _copy_own_code(self) -> None:
        fc = str(self.db.get_setting("account_friend_code", "") or "").strip()
        if not fc:
            self.toast_requested.emit("Chưa có mã bạn bè — hãy mở Tài khoản & Đồng bộ trước.", "info")
            return
        QApplication.clipboard().setText(fc)
        self.toast_requested.emit(f"Đã sao chép mã bạn bè: {fc}", "success")

    def _on_pick_status(self, mode: str) -> None:
        self._sync_status_buttons(mode)
        self.presence_change_requested.emit(mode)

    def refresh_snapshot(self) -> None:
        if load_session_from_db(self.db) is None:
            return
        self._spawn("snapshot")
        if self._left_tab == "squads":
            self._spawn("squad_list")

    def apply_snapshot(self, snap: SocialSnapshot) -> None:
        self._snapshot = snap
        req_cnt = len(snap.incoming_requests) + len(snap.outgoing_requests)
        self._btn_tab_friends.setText(f"Bạn bè ({len(snap.friends)})")
        self._btn_tab_requests.setText(f"Lời mời ({req_cnt})")
        self._btn_tab_squads.setText(f"Nhóm ({len(self._squads)})")
        self._render_left_list()
        if self._selected_peer_id:
            peer = self._find_friend(self._selected_peer_id)
            if peer is not None:
                self._update_chat_header(peer)
            else:
                self._selected_peer_id = ""
                self._messages = []
                self._update_chat_header(None)
                self._render_messages()
        self.badge_updated.emit(snap.total_badge)

    def poll_active_chat(self) -> None:
        if load_session_from_db(self.db) is None:
            return
        if self._selected_squad_id > 0:
            self._spawn("squad_msgs", squad_id=self._selected_squad_id)
            return
        if not self._selected_peer_id:
            return
        last_id = self._messages[-1].id if self._messages else None
        if last_id:
            self._spawn("load_chat", peer_id=self._selected_peer_id, after_id=last_id)
        else:
            self._spawn("load_chat", peer_id=self._selected_peer_id)

    def _find_friend(self, peer_id: str) -> Optional[FriendProfile]:
        for f in self._snapshot.friends:
            if f.user_id == peer_id:
                return f
        return None

    def _find_squad(self, squad_id: int) -> Optional[SquadInfo]:
        for sq in self._squads:
            if sq.id == squad_id:
                return sq
        return None

    def _clear_vbox(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _render_left_list(self) -> None:
        self._clear_vbox(self._left_list_lay)
        if self._left_tab == "friends":
            online = [f for f in self._snapshot.friends if f.effective_status != "offline"]
            offline = [f for f in self._snapshot.friends if f.effective_status == "offline"]
            if not online and not offline:
                empty = QLabel("Chưa có bạn bè nào.\nHãy nhập mã bạn bè phía trên để kết bạn!")
                empty.setWordWrap(True)
                empty.setAlignment(Qt.AlignCenter)
                empty.setStyleSheet("color: #64748B; font-size: 12px; padding: 24px 10px;")
                self._left_list_lay.addWidget(empty)
            if online:
                lbl_on = QLabel(f"TRỰC TUYẾN — {len(online)}")
                lbl_on.setStyleSheet("font-size: 10px; font-weight: 700; color: #34D399; padding: 4px 4px 2px;")
                self._left_list_lay.addWidget(lbl_on)
                for f in online:
                    row = _FriendRow(f, selected=(f.user_id == self._selected_peer_id))
                    row.clicked.connect(lambda checked=False, pid=f.user_id: self._select_peer(pid))
                    row.context_requested.connect(self._show_friend_menu)
                    self._left_list_lay.addWidget(row)
            if offline:
                lbl_off = QLabel(f"NGOẠI TUYẾN — {len(offline)}")
                lbl_off.setStyleSheet("font-size: 10px; font-weight: 700; color: #64748B; padding: 8px 4px 2px;")
                self._left_list_lay.addWidget(lbl_off)
                for f in offline:
                    row = _FriendRow(f, selected=(f.user_id == self._selected_peer_id))
                    row.clicked.connect(lambda checked=False, pid=f.user_id: self._select_peer(pid))
                    row.context_requested.connect(self._show_friend_menu)
                    self._left_list_lay.addWidget(row)
        elif self._left_tab == "squads":
            act_row = QWidget()
            ar = QHBoxLayout(act_row)
            ar.setContentsMargins(0, 2, 0, 6)
            ar.setSpacing(6)
            b_new = QPushButton("+ Tạo nhóm")
            b_new.setObjectName("AccentButton")
            b_new.setFixedHeight(28)
            b_new.setStyleSheet("padding: 0px 8px; font-size: 11px; font-weight: 700;")
            b_new.setCursor(Qt.PointingHandCursor)
            b_new.clicked.connect(self._on_create_squad)
            b_join = QPushButton("Vào bằng mã")
            b_join.setObjectName("SecondaryButton")
            b_join.setFixedHeight(28)
            b_join.setStyleSheet("padding: 0px 8px; font-size: 11px;")
            b_join.setCursor(Qt.PointingHandCursor)
            b_join.clicked.connect(self._on_join_squad)
            ar.addWidget(b_new, 1)
            ar.addWidget(b_join, 1)
            self._left_list_lay.addWidget(act_row)
            if not self._squads:
                empty = QLabel("Chưa tham gia nhóm (Squad) nào.\nTạo nhóm mới hoặc nhập mã SQ-XXXXXX (tối đa 15 người)!")
                empty.setWordWrap(True)
                empty.setAlignment(Qt.AlignCenter)
                empty.setStyleSheet("color: #64748B; font-size: 12px; padding: 20px 8px;")
                self._left_list_lay.addWidget(empty)
            else:
                theme = get_current_theme()
                for sq in self._squads:
                    selected = sq.id == self._selected_squad_id
                    bg = theme["nav_active_bg"] if selected else "transparent"
                    bd = sq.accent_color if selected else theme["border"]
                    btn = QPushButton()
                    btn.setFixedHeight(52)
                    btn.setCursor(Qt.PointingHandCursor)
                    btn.setContextMenuPolicy(Qt.CustomContextMenu)
                    btn.setStyleSheet(
                        f"QPushButton {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 10px; text-align: left; }}"
                        f"QPushButton:hover {{ background-color: {theme['card_hover']}; }}"
                    )
                    rl = QVBoxLayout(btn)
                    rl.setContentsMargins(10, 6, 10, 6)
                    rl.setSpacing(2)
                    nl = QLabel(sq.name)
                    nl.setAttribute(Qt.WA_TransparentForMouseEvents)
                    nl.setStyleSheet(f"color: {theme['text_primary']}; font-size: 12px; font-weight: 700; background: transparent; border: none;")
                    cl = QLabel(f"Mã mời: {sq.invite_code}")
                    cl.setAttribute(Qt.WA_TransparentForMouseEvents)
                    cl.setStyleSheet(f"color: {sq.accent_color or '#38BDF8'}; font-size: 10px; font-weight: 600; background: transparent; border: none;")
                    rl.addWidget(nl)
                    rl.addWidget(cl)
                    btn.clicked.connect(lambda checked=False, sid=sq.id: self._select_squad(sid))
                    btn.customContextMenuRequested.connect(
                        lambda pos, s=sq, b=btn: self._show_squad_menu(s, b.mapToGlobal(pos))
                    )
                    self._left_list_lay.addWidget(btn)
        else:
            inc = self._snapshot.incoming_requests
            out = self._snapshot.outgoing_requests
            if not inc and not out:
                empty = QLabel("Không có lời mời kết bạn nào.")
                empty.setAlignment(Qt.AlignCenter)
                empty.setStyleSheet("color: #64748B; font-size: 12px; padding: 24px 10px;")
                self._left_list_lay.addWidget(empty)
            for req in inc:
                self._left_list_lay.addWidget(self._make_request_card(req))
            for req in out:
                self._left_list_lay.addWidget(self._make_request_card(req))
        self._left_list_lay.addStretch()

    def _make_request_card(self, req: FriendRequest) -> QFrame:
        card = QFrame()
        card.setStyleSheet("QFrame { background-color: #162033; border: 1px solid #2A3752; border-radius: 9px; }")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        hdr = QLabel(f"{req.display_name}  ({req.friend_code or 'Nexus'})")
        hdr.setStyleSheet("font-size: 12px; font-weight: 700; color: #F8FAFC; border: none;")
        sub = QLabel("Lời mời kết bạn đến" if req.direction == "incoming" else "Đã gửi lời mời — đang chờ")
        sub.setStyleSheet("font-size: 10px; color: #94A3B8; border: none;")
        lay.addWidget(hdr)
        lay.addWidget(sub)
        brow = QHBoxLayout()
        brow.setSpacing(6)
        if req.direction == "incoming":
            b_ok = QPushButton("Chấp nhận")
            b_ok.setObjectName("PlayButton")
            b_ok.setFixedHeight(26)
            b_ok.clicked.connect(lambda: self._spawn("respond", friendship_id=req.friendship_id, accept=True))
            b_no = QPushButton("Từ chối")
            b_no.setObjectName("DangerButton")
            b_no.setFixedHeight(26)
            b_no.clicked.connect(lambda: self._spawn("respond", friendship_id=req.friendship_id, accept=False))
            brow.addWidget(b_ok, 1)
            brow.addWidget(b_no, 1)
        else:
            b_cancel = QPushButton("Hủy lời mời")
            b_cancel.setObjectName("SecondaryButton")
            b_cancel.setFixedHeight(26)
            b_cancel.clicked.connect(lambda: self._spawn("respond", friendship_id=req.friendship_id, accept=False))
            brow.addWidget(b_cancel)
        lay.addLayout(brow)
        return card

    def _show_friend_menu(self, friend: FriendProfile, global_pos) -> None:
        menu = QMenu(self)
        a_chat = QAction("Nhắn tin", menu)
        a_chat.triggered.connect(lambda: self._select_peer(friend.user_id))
        menu.addAction(a_chat)
        a_inv = QAction("Mời chơi game...", menu)
        a_inv.triggered.connect(lambda: (self._select_peer(friend.user_id), self._on_invite_game_clicked()))
        menu.addAction(a_inv)
        menu.addSeparator()
        a_rem = QAction("Hủy kết bạn", menu)
        a_rem.triggered.connect(lambda: self._confirm_remove_friend(friend))
        menu.addAction(a_rem)
        a_blk = QAction("Chặn người dùng", menu)
        a_blk.triggered.connect(lambda: self._confirm_block_friend(friend))
        menu.addAction(a_blk)
        menu.exec_(global_pos)

    def _confirm_remove_friend(self, friend: FriendProfile) -> None:
        ans = QMessageBox.question(
            self,
            "Hủy kết bạn",
            f"Hủy kết bạn với {friend.display_name}?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            self._spawn("remove", friendship_id=friend.friendship_id)

    def _confirm_block_friend(self, friend: FriendProfile) -> None:
        ans = QMessageBox.question(
            self,
            "Chặn người dùng",
            f"Chặn {friend.display_name}? Hai bạn sẽ không thể nhắn tin cho nhau.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            self._spawn("block", friendship_id=friend.friendship_id)

    def _on_add_friend(self) -> None:
        code = self._add_code_edit.text().strip()
        if not code:
            return
        self._spawn("add_friend", friend_code=code)

    def _select_peer(self, peer_id: str) -> None:
        self._selected_squad_id = 0
        self._squad_messages = []
        self._selected_peer_id = peer_id
        peer = self._find_friend(peer_id)
        self._update_chat_header(peer)
        self._render_left_list()
        self._messages = []
        self._has_more_older = False
        self._render_messages()
        if peer is not None:
            peer.unread_count = 0
            self._spawn("load_chat", peer_id=peer_id)

    def _select_squad(self, squad_id: int) -> None:
        self._selected_peer_id = ""
        self._messages = []
        self._has_more_older = False
        self._selected_squad_id = squad_id
        sq = self._find_squad(squad_id)
        self._update_squad_header(sq)
        self._render_left_list()
        self._squad_messages = []
        self._render_squad_messages()
        if sq is not None:
            self._spawn("squad_msgs", squad_id=squad_id)

    def _update_squad_header(self, sq: Optional[SquadInfo]) -> None:
        self._chat_avatar_lbl.hide()
        self._btn_peer_profile.hide()
        self._btn_invite_game.hide()
        self._btn_load_older.hide()
        self._btn_send_img.setEnabled(False)
        if sq is None:
            self._btn_copy_squad_code.hide()
            self._msg_edit.setEnabled(False)
            self._btn_send.setEnabled(False)
            self._chat_title_lbl.setText("Chọn một nhóm để trò chuyện")
            self._chat_sub_lbl.setText("Tạo nhóm hoặc nhập mã SQ-XXXXXX (tối đa 15 thành viên).")
            return
        self._btn_copy_squad_code.show()
        self._msg_edit.setEnabled(True)
        self._btn_send.setEnabled(True)
        self._chat_title_lbl.setText(f"Nhóm: {sq.name}")
        sub = f"Mã mời: {sq.invite_code}"
        if sq.pinned_note:
            sub += f" • {sq.pinned_note}"
        self._chat_sub_lbl.setText(sub)

    def _update_chat_header(self, peer: Optional[FriendProfile]) -> None:
        theme = get_current_theme()
        self._btn_copy_squad_code.hide()
        if peer is None:
            self._chat_avatar_lbl.hide()
            self._btn_peer_profile.hide()
            self._btn_invite_game.hide()
            self._btn_load_older.hide()
            self._msg_edit.setEnabled(False)
            self._btn_send.setEnabled(False)
            self._btn_send_img.setEnabled(False)
            self._chat_title_lbl.setText("Chọn một người bạn hoặc nhóm để trò chuyện")
            self._chat_sub_lbl.setText("Nhắn văn bản nhẹ (≤ 500 ký tự), gửi ảnh nén hoặc thẻ mời chơi game.")
            return
        self._chat_avatar_lbl.setPixmap(
            render_avatar_pixmap(
                38,
                display_name=peer.display_name,
                avatar_color=peer.avatar_color,
                photo_path=peer.avatar_local_path,
                avatar_frame=peer.avatar_frame,
                avatar_preset=peer.avatar_preset,
                presence_dot=peer.effective_status,
                dot_border_color=theme["card"],
            )
        )
        self._chat_avatar_lbl.show()
        self._btn_peer_profile.show()
        self._btn_invite_game.show()
        self._msg_edit.setEnabled(True)
        self._btn_send.setEnabled(True)
        self._btn_send_img.setEnabled(True)
        self._chat_title_lbl.setText(f"{peer.display_name}  •  {peer.friend_code}")
        st_lbl = PRESENCE_MODES.get(peer.effective_status, {"label": "Ngoại tuyến"})["label"]
        if peer.effective_status == "offline":
            st_lbl = "Ngoại tuyến"
        extras = [st_lbl]
        if peer.current_game:
            extras.append(f"Đang chơi {peer.current_game}")
        elif peer.custom_status:
            extras.append(peer.custom_status)
        self._chat_sub_lbl.setText(" • ".join(extras))

    def _open_peer_profile(self) -> None:
        if not self._selected_peer_id:
            return
        peer = self._find_friend(self._selected_peer_id)
        if peer is None:
            return
        from ..dialogs.friend_profile_dialog import FriendProfileDialog

        dlg = FriendProfileDialog(peer, list(self._games_provider() or []), self)
        dlg.invite_requested.connect(lambda _uid: self._on_invite_game_clicked())
        dlg.exec_()

    def _copy_active_squad_code(self) -> None:
        sq = self._find_squad(self._selected_squad_id)
        if sq and sq.invite_code:
            QApplication.clipboard().setText(sq.invite_code)
            self.toast_requested.emit(f"Đã sao chép mã nhóm: {sq.invite_code}", "success")

    def _on_create_squad(self) -> None:
        name, ok = QInputDialog.getText(self, "Tạo nhóm (Squad)", "Nhập tên nhóm (tối đa 40 ký tự):")
        if ok and name.strip():
            self._spawn("squad_create", name=name.strip(), accent_color=get_current_theme()["accent"])

    def _on_join_squad(self) -> None:
        code, ok = QInputDialog.getText(self, "Tham gia nhóm", "Nhập mã mời nhóm (VD: SQ-A1B2C3):")
        if ok and code.strip():
            self._spawn("squad_join", invite_code=code.strip().upper())

    def _show_squad_menu(self, sq: SquadInfo, global_pos) -> None:
        menu = QMenu(self)
        a_copy = QAction(f"Sao chép mã mời ({sq.invite_code})", menu)
        a_copy.triggered.connect(
            lambda: (
                QApplication.clipboard().setText(sq.invite_code),
                self.toast_requested.emit(f"Đã sao chép mã nhóm: {sq.invite_code}", "success"),
            )
        )
        menu.addAction(a_copy)
        menu.addSeparator()
        a_leave = QAction("Rời nhóm", menu)
        a_leave.triggered.connect(lambda: self._confirm_leave_squad(sq))
        menu.addAction(a_leave)
        menu.exec_(global_pos)

    def _confirm_leave_squad(self, sq: SquadInfo) -> None:
        if QMessageBox.question(
            self, "Rời nhóm", f"Rời khỏi nhóm '{sq.name}'?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        ) == QMessageBox.Yes:
            self._spawn("squad_leave", squad_id=sq.id)

    def _render_squad_messages(self, scroll_bottom: bool = True) -> None:
        self._clear_vbox(self._msg_lay)
        self._btn_load_older.hide()
        sess = load_session_from_db(self.db)
        my_id = sess.user_id if sess else ""
        theme = get_current_theme()

        if not self._squad_messages:
            lbl = QLabel("Chưa có tin nhắn nhóm nào. Gửi lời chào đến anh em!" if self._selected_squad_id else "")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet("color: #64748B; font-size: 12px; padding: 30px;")
            self._msg_lay.addWidget(lbl)
            self._msg_lay.addStretch()
            return

        for msg in self._squad_messages:
            mine = msg.sender_id == my_id
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            if mine:
                row.addStretch(1)
            bubble = QFrame()
            bubble.setMaximumWidth(420)
            bg = theme["accent"] if mine else "#1E293B"
            fg = "#08101A" if mine else "#F1F5F9"
            bubble.setStyleSheet(f"QFrame {{ background-color: {bg}; border-radius: 12px; border: none; }}")
            bl = QVBoxLayout(bubble)
            bl.setContentsMargins(12, 7, 12, 7)
            bl.setSpacing(2)
            if not mine:
                nl = QLabel(msg.sender_name or "Thành viên")
                nl.setStyleSheet("color: #38BDF8; font-size: 10px; font-weight: 800; background: transparent; border: none;")
                bl.addWidget(nl)
            txt = QLabel(msg.body)
            txt.setWordWrap(True)
            txt.setTextInteractionFlags(Qt.TextSelectableByMouse)
            txt.setStyleSheet(f"color: {fg}; font-size: 13px; background: transparent; border: none;")
            bl.addWidget(txt)
            ts = (msg.created_at or "")[11:16]
            if ts:
                ml = QLabel(ts)
                ml.setStyleSheet(
                    f"color: {'rgba(8,16,26,0.68)' if mine else '#94A3B8'}; font-size: 9px; background: transparent; border: none;"
                )
                bl.addWidget(ml, 0, Qt.AlignRight if mine else Qt.AlignLeft)
            row.addWidget(bubble)
            if not mine:
                row.addStretch(1)
            wrap_w = QWidget()
            wrap_w.setLayout(row)
            self._msg_lay.addWidget(wrap_w)

        self._msg_lay.addStretch()
        if scroll_bottom:
            QTimer.singleShot(
                20,
                lambda: self._msg_scroll.verticalScrollBar().setValue(
                    self._msg_scroll.verticalScrollBar().maximum()
                ),
            )

    def _render_messages(self, scroll_bottom: bool = True) -> None:
        self._clear_vbox(self._msg_lay)
        sess = load_session_from_db(self.db)
        my_id = sess.user_id if sess else ""
        theme = get_current_theme()
        self._btn_load_older.setVisible(self._has_more_older)

        if not self._messages:
            lbl = QLabel("Chưa có tin nhắn nào. Gửi lời chào đầu tiên!" if self._selected_peer_id else "")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet("color: #64748B; font-size: 12px; padding: 30px;")
            self._msg_lay.addWidget(lbl)
            self._msg_lay.addStretch()
            return

        for msg in self._messages:
            mine = msg.sender_id == my_id
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            if mine:
                row.addStretch(1)

            bubble = QFrame()
            bubble.setMaximumWidth(420)
            if msg.msg_type == "game_invite":
                gtitle = str(msg.meta.get("game_title") or msg.body)
                bubble.setStyleSheet(
                    "QFrame { background-color: rgba(16,185,129,0.14); border: 1px solid #10B981; border-radius: 12px; }"
                )
                bl = QVBoxLayout(bubble)
                bl.setContentsMargins(12, 9, 12, 9)
                bl.setSpacing(6)
                t_lbl = QLabel("Lời mời chơi cùng")
                t_lbl.setStyleSheet("font-size: 10px; font-weight: 800; color: #34D399; border: none;")
                g_lbl = QLabel(gtitle)
                g_lbl.setWordWrap(True)
                g_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #F8FAFC; border: none;")
                b_open = QPushButton("Mở game này")
                b_open.setObjectName("PlayButton")
                b_open.setFixedHeight(26)
                b_open.setCursor(Qt.PointingHandCursor)
                b_open.clicked.connect(lambda checked=False, gt=gtitle: self.launch_game_by_title.emit(gt))
                bl.addWidget(t_lbl)
                bl.addWidget(g_lbl)
                bl.addWidget(b_open)
            elif msg.msg_type == "image":
                bg = "#162033"
                bubble.setStyleSheet(f"QFrame {{ background-color: {bg}; border: 1px solid #2A3752; border-radius: 12px; }}")
                bl = QVBoxLayout(bubble)
                bl.setContentsMargins(6, 6, 6, 6)
                bl.setSpacing(4)
                rpath = str((msg.meta or {}).get("image_path") or "")
                lpath = self._image_cache_paths.get(rpath, "")
                img_lbl = QLabel()
                img_lbl.setAlignment(Qt.AlignCenter)
                if lpath and Path(lpath).is_file():
                    pm = QPixmap(lpath)
                    if not pm.isNull():
                        img_lbl.setPixmap(pm.scaled(260, 180, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                    else:
                        img_lbl.setText("[Ảnh không đọc được]")
                        img_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; padding: 12px; border: none;")
                else:
                    img_lbl.setText("Đang tải ảnh...")
                    img_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; padding: 16px; border: none;")
                    if rpath and rpath not in self._image_pending:
                        self._image_pending.add(rpath)
                        self._spawn("dl_image", remote_path=rpath)
                bl.addWidget(img_lbl)
                ts = (msg.created_at or "")[11:16]
                if ts:
                    ml = QLabel(ts)
                    ml.setStyleSheet("color: #94A3B8; font-size: 9px; background: transparent; border: none;")
                    bl.addWidget(ml, 0, Qt.AlignRight if mine else Qt.AlignLeft)
            else:
                bg = theme["accent"] if mine else "#1E293B"
                fg = "#08101A" if mine else "#F1F5F9"
                bubble.setStyleSheet(f"QFrame {{ background-color: {bg}; border-radius: 12px; border: none; }}")
                bl = QVBoxLayout(bubble)
                bl.setContentsMargins(12, 7, 12, 7)
                bl.setSpacing(3)
                txt = QLabel(msg.body)
                txt.setWordWrap(True)
                txt.setTextInteractionFlags(Qt.TextSelectableByMouse)
                txt.setStyleSheet(f"color: {fg}; font-size: 13px; background: transparent; border: none;")
                bl.addWidget(txt)

                ts = (msg.created_at or "")[11:16]
                meta_txt = ts
                if mine and msg.read_at:
                    meta_txt = f"{ts} • Đã xem" if ts else "Đã xem"
                if meta_txt:
                    ml = QLabel(meta_txt)
                    ml.setStyleSheet(
                        f"color: {'rgba(8,16,26,0.68)' if mine else '#94A3B8'}; font-size: 9px; background: transparent; border: none;"
                    )
                    bl.addWidget(ml, 0, Qt.AlignRight if mine else Qt.AlignLeft)

            if mine and msg.id > 0:
                bubble.setContextMenuPolicy(Qt.CustomContextMenu)
                bubble.customContextMenuRequested.connect(
                    lambda pos, b=bubble, mid=msg.id: self._show_msg_menu(mid, b.mapToGlobal(pos))
                )

            row.addWidget(bubble)
            if not mine:
                row.addStretch(1)
            wrap_w = QWidget()
            wrap_w.setLayout(row)
            self._msg_lay.addWidget(wrap_w)

        self._msg_lay.addStretch()
        if scroll_bottom:
            QTimer.singleShot(
                20,
                lambda: self._msg_scroll.verticalScrollBar().setValue(
                    self._msg_scroll.verticalScrollBar().maximum()
                ),
            )

    def _show_msg_menu(self, message_id: int, global_pos) -> None:
        menu = QMenu(self)
        a_del = QAction("Thu hồi tin nhắn", menu)
        a_del.triggered.connect(lambda: self._spawn("recall", message_id=message_id))
        menu.addAction(a_del)
        menu.exec_(global_pos)

    def _on_load_older(self) -> None:
        if not self._selected_peer_id or not self._messages:
            return
        self._spawn("load_chat", peer_id=self._selected_peer_id, before_id=self._messages[0].id)

    def _on_send_message(self) -> None:
        text = self._msg_edit.text().strip()
        if not text:
            return
        if self._selected_squad_id > 0:
            self._msg_edit.clear()
            self._spawn("squad_send", squad_id=self._selected_squad_id, body=text)
            return
        if not self._selected_peer_id:
            return
        self._msg_edit.clear()
        self._spawn("send_msg", peer_id=self._selected_peer_id, body=text)

    def _on_send_image_clicked(self) -> None:
        if not self._selected_peer_id:
            return
        fp, _ = QFileDialog.getOpenFileName(
            self, "Chọn ảnh gửi cho bạn bè (tự nén ≤ 95 KB)", "", "Ảnh (*.png *.jpg *.jpeg *.webp)"
        )
        if fp:
            self._spawn("send_image", peer_id=self._selected_peer_id, image_path=fp)

    def _on_invite_game_clicked(self) -> None:
        if not self._selected_peer_id:
            return
        menu = QMenu(self)
        running_t = str(self._running_title_provider() or "").strip()
        games: list[Game] = list(self._games_provider() or [])
        added = 0
        if running_t:
            safe_rt = running_t.replace("&", "&&")
            act = QAction(f"▶ Đang chơi: {safe_rt}", menu)
            act.triggered.connect(lambda checked=False, gt=running_t: self._send_game_invite(gt))
            menu.addAction(act)
            added += 1
            menu.addSeparator()
        for g in games[:8]:
            if g.is_hidden or g.title == running_t:
                continue
            safe_gt = g.title.replace("&", "&&")
            act = QAction(safe_gt, menu)
            act.triggered.connect(lambda checked=False, gt=g.title: self._send_game_invite(gt))
            menu.addAction(act)
            added += 1
        if added == 0:
            empty = QAction("(Chưa có game nào để mời)", menu)
            empty.setEnabled(False)
            menu.addAction(empty)
        menu.exec_(self._btn_invite_game.mapToGlobal(self._btn_invite_game.rect().bottomLeft()))

    def _send_game_invite(self, game_title: str) -> None:
        self._spawn(
            "send_msg",
            peer_id=self._selected_peer_id,
            body=f"Mời chơi cùng: {game_title}",
            msg_type="game_invite",
            meta={"game_title": game_title},
        )

    def _on_worker_done(self, action: str, ok: bool, msg: str, payload) -> None:
        if action == "snapshot":
            if ok and isinstance(payload, SocialSnapshot):
                self.apply_snapshot(payload)
            elif msg:
                self.toast_requested.emit(msg, "error")
        elif action == "add_friend":
            self.toast_requested.emit(msg, "success" if ok else "error")
            if ok:
                self._add_code_edit.clear()
                self.refresh_snapshot()
        elif action in ("respond", "remove", "block"):
            self.toast_requested.emit(msg, "success" if ok else "error")
            if ok:
                self.refresh_snapshot()
        elif action == "load_chat":
            if not ok or not isinstance(payload, dict):
                return
            if payload.get("peer_id") != self._selected_peer_id:
                return
            items: list[DirectMessage] = list(payload.get("messages") or [])
            mode = payload.get("mode")
            if mode == "initial":
                self._messages = items
                self._has_more_older = len(items) >= 50
                self._render_messages(scroll_bottom=True)
            elif mode == "older":
                self._has_more_older = len(items) >= 50
                existing_ids = {m.id for m in self._messages}
                prepend = [m for m in items if m.id not in existing_ids]
                if prepend:
                    self._messages = prepend + self._messages
                    self._render_messages(scroll_bottom=False)
                else:
                    self._btn_load_older.hide()
            elif mode == "newer" and items:
                existing_ids = {m.id for m in self._messages}
                appended = [m for m in items if m.id not in existing_ids]
                if appended:
                    self._messages.extend(appended)
                    self._render_messages(scroll_bottom=True)
        elif action in ("send_msg", "send_image"):
            if ok and isinstance(payload, DirectMessage):
                if payload.recipient_id == self._selected_peer_id and all(m.id != payload.id for m in self._messages):
                    self._messages.append(payload)
                    self._render_messages(scroll_bottom=True)
            elif not ok and msg:
                self.toast_requested.emit(msg, "error")
        elif action == "dl_image":
            if isinstance(payload, dict):
                rpath = str(payload.get("remote_path") or "")
                lpath = str(payload.get("local_path") or "")
                self._image_pending.discard(rpath)
                if ok and lpath:
                    self._image_cache_paths[rpath] = lpath
                    if self._selected_peer_id:
                        self._render_messages(scroll_bottom=False)
        elif action == "squad_list":
            if ok and isinstance(payload, list):
                self._squads = payload
                self._btn_tab_squads.setText(f"Nhóm ({len(self._squads)})")
                if self._left_tab == "squads":
                    self._render_left_list()
                if self._selected_squad_id > 0:
                    sq = self._find_squad(self._selected_squad_id)
                    if sq is None:
                        self._selected_squad_id = 0
                        self._squad_messages = []
                        self._update_squad_header(None)
            elif msg:
                self.toast_requested.emit(msg, "error")
        elif action in ("squad_create", "squad_join"):
            self.toast_requested.emit(msg, "success" if ok else "error")
            if ok and isinstance(payload, SquadInfo):
                if all(s.id != payload.id for s in self._squads):
                    self._squads.insert(0, payload)
                self._btn_tab_squads.setText(f"Nhóm ({len(self._squads)})")
                self._left_tab = "squads"
                self._sync_tab_styles()
                self._select_squad(payload.id)
        elif action == "squad_leave":
            self.toast_requested.emit(msg, "info" if ok else "error")
            if ok:
                self._squads = [s for s in self._squads if s.id != payload]
                self._btn_tab_squads.setText(f"Nhóm ({len(self._squads)})")
                if self._selected_squad_id == payload:
                    self._selected_squad_id = 0
                    self._squad_messages = []
                    self._update_squad_header(None)
                    self._render_squad_messages()
                self._render_left_list()
        elif action == "squad_msgs":
            if ok and isinstance(payload, dict) and payload.get("squad_id") == self._selected_squad_id:
                items = list(payload.get("messages") or [])
                if len(items) != len(self._squad_messages) or (
                    items and self._squad_messages and items[-1].id != self._squad_messages[-1].id
                ):
                    self._squad_messages = items
                    self._render_squad_messages(scroll_bottom=True)
        elif action == "squad_send":
            if ok and isinstance(payload, SquadMessage):
                if payload.squad_id == self._selected_squad_id and all(
                    m.id != payload.id for m in self._squad_messages
                ):
                    self._squad_messages.append(payload)
                    self._render_squad_messages(scroll_bottom=True)
            elif not ok and msg:
                self.toast_requested.emit(msg, "error")
        elif action == "recall":
            if ok:
                self._messages = [m for m in self._messages if m.id != payload]
                self._render_messages(scroll_bottom=False)
            elif msg:
                self.toast_requested.emit(msg, "error")

    def refresh_theme(self) -> None:
        self._sync_tab_styles()
        self._render_left_list()
        if self._selected_squad_id > 0:
            self._render_squad_messages(scroll_bottom=False)
        elif self._selected_peer_id:
            self._render_messages(scroll_bottom=False)

    def stop_workers(self) -> None:
        for w in list(self._workers):
            if w.isRunning():
                w.wait(1000)
        self._workers.clear()
