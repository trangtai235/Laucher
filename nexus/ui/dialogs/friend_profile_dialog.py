from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ...achievements import ACHIEVEMENT_DEFS
from ...config import PRESENCE_MODES
from ...models import Game
from ...social_sync import FriendProfile
from ...utils import normalize_search_text
from ..avatar_utils import render_avatar_pixmap
from ..flow_layout import FlowLayout
from ..theme import get_current_theme

_BADGE_MAP = {a["key"]: a for a in ACHIEVEMENT_DEFS}


class FriendProfileDialog(QDialog):
    message_requested = pyqtSignal(str)
    invite_requested = pyqtSignal(str)

    def __init__(self, friend: FriendProfile, my_games: list[Game], parent=None):
        super().__init__(parent)
        self.friend = friend
        self.setWindowTitle(f"Hồ sơ — {friend.display_name}")
        self.resize(460, 480)
        theme = get_current_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Hero
        hero = QFrame()
        hero.setObjectName("MonitorCard")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(14, 14, 14, 14)
        hl.setSpacing(14)

        av = QLabel()
        av.setFixedSize(64, 64)
        av.setPixmap(
            render_avatar_pixmap(
                64,
                display_name=friend.display_name,
                avatar_color=friend.avatar_color,
                photo_path=friend.avatar_local_path,
                avatar_frame=friend.avatar_frame,
                avatar_preset=friend.avatar_preset,
                presence_dot=friend.effective_status,
                dot_border_color=theme["card"],
            )
        )
        hl.addWidget(av)

        col = QVBoxLayout()
        col.setSpacing(3)
        nm_row = QHBoxLayout()
        nm = QLabel(friend.display_name)
        nm.setStyleSheet("font-size: 18px; font-weight: 800; color: #F8FAFC;")
        lv = QLabel(f"Lv.{friend.gamer_level}")
        lv.setStyleSheet(
            "background-color: rgba(56,189,248,0.18); border: 1px solid #38BDF8; "
            "border-radius: 9px; color: #38BDF8; font-size: 10px; font-weight: 800; padding: 1px 7px;"
        )
        nm_row.addWidget(nm)
        nm_row.addWidget(lv)
        nm_row.addStretch()
        col.addLayout(nm_row)

        fc = QLabel(friend.friend_code or "Nexus Gamer")
        fc.setStyleSheet("font-size: 11px; color: #38BDF8; font-weight: 700;")
        col.addWidget(fc)

        pinfo = PRESENCE_MODES.get(friend.effective_status, {"label": "Ngoại tuyến", "color": "#64748B"})
        st_txt = pinfo["label"] if friend.effective_status != "offline" else "Ngoại tuyến"
        if friend.current_game:
            st_txt += f" • Đang chơi {friend.current_game}"
        elif friend.custom_status:
            st_txt += f" • {friend.custom_status}"
        st_lbl = QLabel(st_txt)
        st_lbl.setWordWrap(True)
        st_lbl.setStyleSheet(f"font-size: 11px; color: {pinfo['color']}; font-weight: 600;")
        col.addWidget(st_lbl)
        hl.addLayout(col, 1)
        root.addWidget(hero)

        if friend.bio:
            bio_lbl = QLabel(friend.bio)
            bio_lbl.setWordWrap(True)
            bio_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; padding: 0px 4px;")
            root.addWidget(bio_lbl)

        # Mutual games
        my_norm = {normalize_search_text(g.title): g.title for g in my_games if not g.is_hidden}
        peer_games = [str(g.get("title") or "") for g in (friend.top_games or []) if isinstance(g, dict)]
        mutual = [my_norm[normalize_search_text(t)] for t in peer_games if normalize_search_text(t) in my_norm]

        top_card = QFrame()
        top_card.setObjectName("MonitorCard")
        tl = QVBoxLayout(top_card)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(6)
        t_hdr = QLabel("TOP GAME CHƠI NHIỀU & GAME CHUNG")
        t_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.6px;")
        tl.addWidget(t_hdr)
        if mutual:
            m_lbl = QLabel("Chơi chung được: " + ", ".join(mutual[:4]))
            m_lbl.setWordWrap(True)
            m_lbl.setStyleSheet("font-size: 12px; color: #34D399; font-weight: 700;")
            tl.addWidget(m_lbl)
        if peer_games:
            for item in (friend.top_games or [])[:5]:
                if not isinstance(item, dict):
                    continue
                gname = str(item.get("title") or "")
                hrs = float(item.get("hours") or 0.0)
                row_lbl = QLabel(f"• {gname}  ({hrs:.1f} giờ)")
                row_lbl.setStyleSheet("font-size: 12px; color: #E2E8F0;")
                tl.addWidget(row_lbl)
        else:
            tl.addWidget(QLabel("Bạn này chưa chia sẻ danh sách top game."))
        root.addWidget(top_card)

        # Badges
        b_card = QFrame()
        b_card.setObjectName("MonitorCard")
        bl = QVBoxLayout(b_card)
        bl.setContentsMargins(14, 12, 14, 12)
        bl.setSpacing(7)
        bh = QLabel("HUY HIỆU NEXUS")
        bh.setStyleSheet("font-size: 10px; font-weight: 700; color: #7A88A8; letter-spacing: 0.6px;")
        bl.addWidget(bh)
        wrap = FlowLayout(None, margin=0, h_spacing=6, v_spacing=6)
        flow_host = QFrame()
        flow_host.setLayout(wrap)
        shown = 0
        for bkey in (friend.badges or []):
            spec = _BADGE_MAP.get(bkey)
            if not spec:
                continue
            pill = QLabel(spec["title"])
            pill.setStyleSheet(
                f"background-color: rgba(255,255,255,0.06); border: 1px solid {spec['color']}; "
                f"border-radius: 10px; color: {spec['color']}; font-size: 11px; font-weight: 700; padding: 3px 9px;"
            )
            wrap.addWidget(pill)
            shown += 1
        if shown == 0:
            bl.addWidget(QLabel("Chưa mở khóa huy hiệu nào."))
        else:
            bl.addWidget(flow_host)
        root.addWidget(b_card)

        root.addStretch()

        foot = QHBoxLayout()
        b_msg = QPushButton("Nhắn tin")
        b_msg.setObjectName("AccentButton")
        b_msg.setFixedHeight(36)
        b_msg.setCursor(Qt.PointingHandCursor)
        b_msg.clicked.connect(lambda: (self.message_requested.emit(friend.user_id), self.accept()))
        b_inv = QPushButton("Mời chơi")
        b_inv.setObjectName("PlayButton")
        b_inv.setFixedHeight(36)
        b_inv.setCursor(Qt.PointingHandCursor)
        b_inv.clicked.connect(lambda: (self.invite_requested.emit(friend.user_id), self.accept()))
        b_close = QPushButton("Đóng")
        b_close.setObjectName("SecondaryButton")
        b_close.setFixedHeight(36)
        b_close.clicked.connect(self.reject)
        foot.addWidget(b_msg)
        foot.addWidget(b_inv)
        foot.addStretch()
        foot.addWidget(b_close)
        root.addLayout(foot)
