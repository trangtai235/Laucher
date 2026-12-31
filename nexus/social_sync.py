import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import requests

from .config import AVATARS_DIR
from .database import GameDatabase
from .models import now_iso
from .supabase_sync import (
    AVATAR_BUCKET,
    SupabaseSyncClient,
    _format_http_error,
    load_profile_from_db,
)

PRESENCE_TTL_SECONDS = 95
MAX_MESSAGE_LENGTH = 500
_PRUNE_INTERVAL_SECONDS = 24 * 3600
_FRIENDS_AVATAR_CACHE_DIR = AVATARS_DIR / "friends"


@dataclass
class FriendProfile:
    friendship_id: int = 0
    user_id: str = ""
    friend_code: str = ""
    display_name: str = ""
    avatar_color: str = "#38BDF8"
    avatar_frame: str = "none"
    avatar_preset: str = ""
    avatar_path: str = ""
    avatar_local_path: str = ""
    bio: str = ""
    gamer_level: int = 1
    visible_status: str = "offline"
    effective_status: str = "offline"
    custom_status: str = ""
    current_game: str = ""
    last_seen_at: str = ""
    unread_count: int = 0
    top_games: list[dict] = field(default_factory=list)
    badges: list[str] = field(default_factory=list)


@dataclass
class SquadInfo:
    id: int = 0
    name: str = ""
    invite_code: str = ""
    owner_id: str = ""
    pinned_note: str = ""
    accent_color: str = "#38BDF8"
    member_count: int = 0


@dataclass
class SquadMessage:
    id: int = 0
    squad_id: int = 0
    sender_id: str = ""
    sender_name: str = ""
    body: str = ""
    msg_type: str = "text"
    meta: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""


def prepare_chat_image_bytes(image_path: Path, max_dim: int = 720) -> bytes:
    """Compress a chat image into a tiny <= 90 KB JPEG for Free-tier Storage."""
    from PIL import Image

    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        for q in (78, 66, 54, 42):
            buf = BytesIO()
            rgb.save(buf, format="JPEG", quality=q, optimize=True)
            data = buf.getvalue()
            if len(data) <= 95 * 1024:
                return data
        return data


@dataclass
class FriendRequest:
    friendship_id: int = 0
    user_id: str = ""
    friend_code: str = ""
    display_name: str = ""
    avatar_color: str = "#38BDF8"
    avatar_frame: str = "none"
    avatar_preset: str = ""
    gamer_level: int = 1
    direction: str = "incoming"  # "incoming" | "outgoing"
    created_at: str = ""


@dataclass
class DirectMessage:
    id: int = 0
    sender_id: str = ""
    recipient_id: str = ""
    body: str = ""
    msg_type: str = "text"  # "text" | "game_invite"
    meta: dict[str, Any] = field(default_factory=dict)
    read_at: str = ""
    created_at: str = ""


@dataclass
class SocialSnapshot:
    friends: list[FriendProfile] = field(default_factory=list)
    incoming_requests: list[FriendRequest] = field(default_factory=list)
    outgoing_requests: list[FriendRequest] = field(default_factory=list)
    unread_by_sender: dict[str, int] = field(default_factory=dict)
    total_unread: int = 0
    total_badge: int = 0


def is_presence_heartbeat_allowed(presence_mode: str) -> bool:
    """Strictly forbid sending heartbeats while the user is in Invisible mode."""
    return (presence_mode or "online").strip().lower() != "invisible"


def compute_effective_status(
    visible_status: str,
    last_seen_at: str,
    now_ts: Optional[float] = None,
    ttl_seconds: int = PRESENCE_TTL_SECONDS,
) -> str:
    vis = (visible_status or "offline").strip().lower()
    if vis not in ("online", "away", "busy"):
        return "offline"
    clean_ts = str(last_seen_at or "").strip()
    if not clean_ts:
        return "offline"
    try:
        dt = datetime.fromisoformat(clean_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ref = float(now_ts) if now_ts is not None else time.time()
        age = ref - dt.timestamp()
        if age > max(15, int(ttl_seconds)):
            return "offline"
        return vis
    except Exception:
        return "offline"


def compute_adaptive_poll_interval_ms(
    chat_active: bool = False,
    window_visible: bool = True,
    game_running: bool = False,
    low_ram_mode: bool = False,
) -> int:
    """Adaptive Free-tier-friendly polling cadence (0 = paused)."""
    if low_ram_mode and not window_visible:
        return 0
    if chat_active and window_visible:
        return 3000
    if not window_visible or game_running:
        return 60000
    return 25000


def _escape_like(raw: str) -> str:
    return (raw or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class SocialSyncClient:
    """Friends, strict-privacy Presence, and 1-on-1 Chat client over Supabase REST."""

    def __init__(self, supabase_client: Optional[SupabaseSyncClient] = None):
        self._owns_client = supabase_client is None
        self.sb = supabase_client or SupabaseSyncClient()
        self._last_prune_ts = 0.0

    def close(self) -> None:
        if self._owns_client:
            self.sb.close()

    def _download_friend_avatar(
        self, access_token: str, peer_id: str, remote_path: str
    ) -> str:
        rpath = (remote_path or "").strip()
        if not rpath:
            return ""
        _FRIENDS_AVATAR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        local_file = _FRIENDS_AVATAR_CACHE_DIR / f"{peer_id}.jpg"
        if local_file.is_file() and local_file.stat().st_size > 100:
            return str(local_file)
        try:
            r = self.sb._http_call(
                "get",
                f"{self.sb.url}/storage/v1/object/authenticated/{AVATAR_BUCKET}/{rpath}",
                headers={
                    "apikey": self.sb.publishable_key,
                    "Authorization": f"Bearer {access_token}",
                },
                timeout=min(self.sb.timeout, 8.0),
            )
            if r.status_code == 200 and r.content:
                local_file.write_bytes(r.content)
                return str(local_file)
        except requests.RequestException:
            pass
        return ""

    # ---------- Presence & Privacy ----------
    def set_presence_status(
        self,
        db: GameDatabase,
        presence_mode: str,
        custom_status: Optional[str] = None,
        show_playing_game: Optional[bool] = None,
        current_game: str = "",
    ) -> tuple[bool, str]:
        mode = (presence_mode or "online").strip().lower()
        if mode not in ("online", "away", "busy", "invisible"):
            return False, "Chế độ trạng thái không hợp lệ."
        local_prof = load_profile_from_db(db)
        new_custom = local_prof.custom_status if custom_status is None else str(custom_status).strip()[:80]
        new_show = local_prof.show_playing_game if show_playing_game is None else bool(show_playing_game)

        # Save locally first so offline state & invisible privacy take effect immediately
        db.set_setting("account_presence_mode", mode)
        db.set_setting("account_custom_status", new_custom)
        db.set_setting("account_show_playing_game", new_show)

        ok_up, msg_up, _ = self.sb.update_profile(
            db,
            display_name=local_prof.display_name,
            avatar_color=local_prof.avatar_color,
            bio=local_prof.bio,
            presence_mode=mode,
            custom_status=new_custom,
            show_playing_game=new_show,
        )
        if not ok_up:
            return False, msg_up
        if mode != "invisible" and current_game and new_show:
            self.send_heartbeat(db, current_game=current_game)
        return True, "Đã cập nhật trạng thái!"

    def send_heartbeat(
        self,
        db: GameDatabase,
        current_game: str = "",
        gamer_level: int = 1,
        top_games: Optional[list[dict]] = None,
        badges: Optional[list[str]] = None,
    ) -> bool:
        """Update visible presence heartbeat. Performs ZERO HTTP calls in Invisible mode."""
        mode = str(db.get_setting("account_presence_mode", "online") or "online").strip().lower()
        if not is_presence_heartbeat_allowed(mode):
            return True
        if mode not in ("online", "away", "busy"):
            mode = "online"
        ok, _, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False
        show_game = bool(db.get_setting("account_show_playing_game", True))
        game_title = (current_game or "").strip()[:120] if show_game else ""
        c_status = str(db.get_setting("account_custom_status", "") or "").strip()[:80]
        body: dict[str, Any] = {
            "visible_status": mode,
            "custom_status": c_status,
            "current_game": game_title,
            "last_seen_at": now_iso(),
        }
        if top_games is not None:
            body["top_games"] = list(top_games)[:5]
        if badges is not None:
            body["badges"] = [str(b) for b in badges[:10]]
        try:
            r = self.sb._http_call(
                "patch",
                f"{self.sb.url}/rest/v1/user_presence?user_id=eq.{sess.user_id}",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=minimal"},
                ),
                json=body,
                timeout=min(self.sb.timeout, 8.0),
            )
            if gamer_level > 0:
                self.sb._http_call(
                    "patch",
                    f"{self.sb.url}/rest/v1/social_directory?user_id=eq.{sess.user_id}",
                    headers=self.sb._headers(
                        access_token=sess.access_token,
                        extra={"Prefer": "return=minimal"},
                    ),
                    json={"gamer_level": max(1, int(gamer_level))},
                    timeout=min(self.sb.timeout, 6.0),
                )
            return r.status_code in (200, 204)
        except requests.RequestException:
            return False

    def mark_offline(self, db: GameDatabase) -> bool:
        mode = str(db.get_setting("account_presence_mode", "online") or "online").strip().lower()
        if not is_presence_heartbeat_allowed(mode):
            # Already server-side offline without touching last_seen_at
            return True
        ok, _, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False
        try:
            r = self.sb._http_call(
                "patch",
                f"{self.sb.url}/rest/v1/user_presence?user_id=eq.{sess.user_id}",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=minimal"},
                ),
                json={"visible_status": "offline", "current_game": ""},
                timeout=4.0,
            )
            return r.status_code in (200, 204)
        except requests.RequestException:
            return False

    # ---------- Friendships ----------
    def lookup_by_friend_code(self, db: GameDatabase, friend_code: str) -> tuple[bool, str, Optional[dict]]:
        code = (friend_code or "").strip()
        if not code or "#" not in code:
            return False, "Mã bạn bè cần đúng định dạng Ten#1234.", None
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        escaped = quote(_escape_like(code), safe="")
        try:
            r = self.sb._http_call(
                "get",
                f"{self.sb.url}/rest/v1/social_directory?friend_code=ilike.{escaped}&limit=1",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if r.status_code != 200:
                return False, _format_http_error(r, "Tìm mã bạn bè thất bại"), None
            rows = r.json() if r.text else []
            if not rows or not isinstance(rows[0], dict):
                return False, f"Không tìm thấy game thủ nào có mã '{code}'.", None
            return True, "Đã tìm thấy game thủ!", rows[0]
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tìm bạn: {exc}", None

    def send_friend_request(self, db: GameDatabase, friend_code: str) -> tuple[bool, str]:
        ok_l, msg_l, target = self.lookup_by_friend_code(db, friend_code)
        if not ok_l or not target:
            return False, msg_l
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        target_id = str(target.get("user_id") or "").strip()
        if not target_id:
            return False, "Không xác định được tài khoản bạn bè."
        if target_id == sess.user_id:
            return False, "Bạn không thể tự gửi lời mời kết bạn cho chính mình."
        try:
            r = self.sb._http_call(
                "post",
                f"{self.sb.url}/rest/v1/friendships",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=minimal"},
                ),
                json={
                    "requester_id": sess.user_id,
                    "addressee_id": target_id,
                    "status": "pending",
                },
                timeout=self.sb.timeout,
            )
            if r.status_code in (200, 201, 204):
                tname = str(target.get("display_name") or friend_code)
                return True, f"Đã gửi lời mời kết bạn tới {tname}!"
            if r.status_code == 409 or "duplicate" in (r.text or "").lower():
                return False, "Hai bạn đã là bạn bè hoặc đang có lời mời chờ xác nhận."
            return False, _format_http_error(r, "Gửi lời mời kết bạn thất bại")
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi gửi lời mời: {exc}"

    def respond_friend_request(
        self, db: GameDatabase, friendship_id: int, accept: bool
    ) -> tuple[bool, str]:
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        try:
            if accept:
                r = self.sb._http_call(
                    "patch",
                    f"{self.sb.url}/rest/v1/friendships?id=eq.{int(friendship_id)}",
                    headers=self.sb._headers(
                        access_token=sess.access_token,
                        extra={"Prefer": "return=minimal"},
                    ),
                    json={"status": "accepted"},
                    timeout=self.sb.timeout,
                )
                if r.status_code in (200, 204):
                    return True, "Đã đồng ý kết bạn!"
                return False, _format_http_error(r, "Không chấp nhận được lời mời")
            r = self.sb._http_call(
                "delete",
                f"{self.sb.url}/rest/v1/friendships?id=eq.{int(friendship_id)}",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if r.status_code in (200, 204):
                return True, "Đã từ chối / hủy lời mời."
            return False, _format_http_error(r, "Không hủy được lời mời")
        except requests.RequestException as exc:
            return False, f"Lỗi mạng: {exc}"

    def remove_friendship(self, db: GameDatabase, friendship_id: int) -> tuple[bool, str]:
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        try:
            r = self.sb._http_call(
                "delete",
                f"{self.sb.url}/rest/v1/friendships?id=eq.{int(friendship_id)}",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if r.status_code in (200, 204):
                return True, "Đã hủy kết bạn."
            return False, _format_http_error(r, "Không hủy được kết bạn")
        except requests.RequestException as exc:
            return False, f"Lỗi mạng: {exc}"

    def block_user(self, db: GameDatabase, friendship_id: int) -> tuple[bool, str]:
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        try:
            r = self.sb._http_call(
                "patch",
                f"{self.sb.url}/rest/v1/friendships?id=eq.{int(friendship_id)}",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=minimal"},
                ),
                json={"status": "blocked"},
                timeout=self.sb.timeout,
            )
            if r.status_code in (200, 204):
                return True, "Đã chặn người dùng này."
            return False, _format_http_error(r, "Không chặn được người dùng")
        except requests.RequestException as exc:
            return False, f"Lỗi mạng: {exc}"

    def fetch_social_snapshot(self, db: GameDatabase) -> tuple[bool, str, SocialSnapshot]:
        snap = SocialSnapshot()
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, snap
        uid = sess.user_id
        tok = sess.access_token
        try:
            r_fr = self.sb._http_call(
                "get",
                f"{self.sb.url}/rest/v1/friendships?or=(requester_id.eq.{uid},addressee_id.eq.{uid})&select=id,requester_id,addressee_id,status,created_at",
                headers=self.sb._headers(access_token=tok),
                timeout=self.sb.timeout,
            )
            if r_fr.status_code != 200:
                return False, _format_http_error(r_fr, "Tải danh sách bạn bè thất bại"), snap
            raw_fr = r_fr.json() if r_fr.text else []
            rows = [x for x in raw_fr if isinstance(x, dict)] if isinstance(raw_fr, list) else []

            peer_ids: list[str] = []
            accepted_ids: list[str] = []
            for row in rows:
                st = str(row.get("status") or "")
                if st == "blocked":
                    continue
                req_id = str(row.get("requester_id") or "")
                add_id = str(row.get("addressee_id") or "")
                pid = add_id if req_id == uid else req_id
                if pid and pid not in peer_ids:
                    peer_ids.append(pid)
                if st == "accepted" and pid and pid not in accepted_ids:
                    accepted_ids.append(pid)

            dir_map: dict[str, dict] = {}
            pres_map: dict[str, dict] = {}
            if peer_ids:
                in_expr = ",".join(f'"{pid}"' for pid in peer_ids[:150])
                r_dir = self.sb._http_call(
                    "get",
                    f"{self.sb.url}/rest/v1/social_directory?user_id=in.({in_expr})",
                    headers=self.sb._headers(access_token=tok),
                    timeout=self.sb.timeout,
                )
                if r_dir.status_code == 200 and r_dir.text:
                    for d in r_dir.json() if isinstance(r_dir.json(), list) else []:
                        if isinstance(d, dict) and d.get("user_id"):
                            dir_map[str(d["user_id"])] = d

            if accepted_ids:
                in_acc = ",".join(f'"{pid}"' for pid in accepted_ids[:150])
                r_pres = self.sb._http_call(
                    "get",
                    f"{self.sb.url}/rest/v1/user_presence?user_id=in.({in_acc})",
                    headers=self.sb._headers(access_token=tok),
                    timeout=self.sb.timeout,
                )
                if r_pres.status_code == 200 and r_pres.text:
                    for p in r_pres.json() if isinstance(r_pres.json(), list) else []:
                        if isinstance(p, dict) and p.get("user_id"):
                            pres_map[str(p["user_id"])] = p

            # Unread counts (partial index on recipient_id WHERE read_at IS NULL)
            r_unr = self.sb._http_call(
                "get",
                f"{self.sb.url}/rest/v1/direct_messages?recipient_id=eq.{uid}&read_at=is.null&select=sender_id&limit=300",
                headers=self.sb._headers(access_token=tok),
                timeout=self.sb.timeout,
            )
            if r_unr.status_code == 200 and r_unr.text:
                unr_rows = r_unr.json()
                if isinstance(unr_rows, list):
                    for ur in unr_rows:
                        if isinstance(ur, dict) and ur.get("sender_id"):
                            sid = str(ur["sender_id"])
                            snap.unread_by_sender[sid] = snap.unread_by_sender.get(sid, 0) + 1

            now_ts = time.time()
            for row in rows:
                st = str(row.get("status") or "")
                fid = int(row.get("id") or 0)
                req_id = str(row.get("requester_id") or "")
                add_id = str(row.get("addressee_id") or "")
                pid = add_id if req_id == uid else req_id
                dinfo = dir_map.get(pid, {})
                disp = str(dinfo.get("display_name") or dinfo.get("friend_code") or "Game thủ").strip()
                fcode = str(dinfo.get("friend_code") or "").strip()
                acol = str(dinfo.get("avatar_color") or "#38BDF8").strip()
                aframe = str(dinfo.get("avatar_frame") or "none").strip()
                apreset = str(dinfo.get("avatar_preset") or "").strip()
                lvl = max(1, int(dinfo.get("gamer_level") or 1))

                if st == "accepted":
                    pinfo = pres_map.get(pid, {})
                    vis = str(pinfo.get("visible_status") or "offline")
                    lseen = str(pinfo.get("last_seen_at") or "")
                    eff = compute_effective_status(vis, lseen, now_ts=now_ts)
                    av_remote = str(pinfo.get("avatar_path") or "").strip()
                    av_local = self._download_friend_avatar(tok, pid, av_remote) if av_remote else ""
                    snap.friends.append(
                        FriendProfile(
                            friendship_id=fid,
                            user_id=pid,
                            friend_code=fcode,
                            display_name=disp,
                            avatar_color=acol,
                            avatar_frame=str(pinfo.get("avatar_frame") or aframe or "none"),
                            avatar_preset=str(pinfo.get("avatar_preset") or apreset or ""),
                            avatar_path=av_remote,
                            avatar_local_path=av_local,
                            bio=str(pinfo.get("bio") or ""),
                            gamer_level=lvl,
                            visible_status=vis,
                            effective_status=eff,
                            custom_status=str(pinfo.get("custom_status") or "") if eff != "offline" else "",
                            current_game=str(pinfo.get("current_game") or "") if eff != "offline" else "",
                            last_seen_at=lseen,
                            unread_count=snap.unread_by_sender.get(pid, 0),
                            top_games=list(pinfo.get("top_games") or []) if isinstance(pinfo.get("top_games"), list) else [],
                            badges=list(pinfo.get("badges") or []) if isinstance(pinfo.get("badges"), list) else [],
                        )
                    )
                elif st == "pending":
                    direction = "outgoing" if req_id == uid else "incoming"
                    req_obj = FriendRequest(
                        friendship_id=fid,
                        user_id=pid,
                        friend_code=fcode,
                        display_name=disp,
                        avatar_color=acol,
                        avatar_frame=aframe,
                        avatar_preset=apreset,
                        gamer_level=lvl,
                        direction=direction,
                        created_at=str(row.get("created_at") or ""),
                    )
                    if direction == "incoming":
                        snap.incoming_requests.append(req_obj)
                    else:
                        snap.outgoing_requests.append(req_obj)

            order_rank = {"online": 0, "busy": 1, "away": 2, "offline": 3}
            snap.friends.sort(
                key=lambda f: (order_rank.get(f.effective_status, 3), -f.unread_count, f.display_name.lower())
            )
            snap.total_unread = sum(snap.unread_by_sender.values())
            snap.total_badge = snap.total_unread + len(snap.incoming_requests)
            return True, "", snap
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải danh sách bạn bè: {exc}", snap

    # ---------- Direct Messages (Keyset Pagination) ----------
    def fetch_conversation(
        self,
        db: GameDatabase,
        peer_id: str,
        limit: int = 50,
        before_id: Optional[int] = None,
        after_id: Optional[int] = None,
    ) -> tuple[bool, str, list[DirectMessage]]:
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, []
        uid = sess.user_id
        pid = (peer_id or "").strip()
        if not pid:
            return False, "Thiếu ID bạn bè.", []
        pair_filter = f"or=(and(sender_id.eq.{uid},recipient_id.eq.{pid}),and(sender_id.eq.{pid},recipient_id.eq.{uid}))"
        lim = max(1, min(100, int(limit or 50)))
        if after_id is not None and int(after_id) > 0:
            url = (
                f"{self.sb.url}/rest/v1/direct_messages?{pair_filter}"
                f"&id=gt.{int(after_id)}&order=id.asc&limit={lim}"
            )
        else:
            extra = f"&id=lt.{int(before_id)}" if (before_id is not None and int(before_id) > 0) else ""
            url = (
                f"{self.sb.url}/rest/v1/direct_messages?{pair_filter}"
                f"{extra}&order=id.desc&limit={lim}"
            )
        try:
            r = self.sb._http_call(
                "get",
                url,
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if r.status_code != 200:
                return False, _format_http_error(r, "Tải tin nhắn thất bại"), []
            raw = r.json() if r.text else []
            out: list[DirectMessage] = []
            for row in raw if isinstance(raw, list) else []:
                if not isinstance(row, dict):
                    continue
                out.append(
                    DirectMessage(
                        id=int(row.get("id") or 0),
                        sender_id=str(row.get("sender_id") or ""),
                        recipient_id=str(row.get("recipient_id") or ""),
                        body=str(row.get("body") or ""),
                        msg_type=str(row.get("msg_type") or "text"),
                        meta=dict(row.get("meta")) if isinstance(row.get("meta"), dict) else {},
                        read_at=str(row.get("read_at") or ""),
                        created_at=str(row.get("created_at") or ""),
                    )
                )
            if after_id is None:
                out.reverse()
            return True, "", out
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải tin nhắn: {exc}", []

    def send_message(
        self,
        db: GameDatabase,
        peer_id: str,
        body: str,
        msg_type: str = "text",
        meta: Optional[dict[str, Any]] = None,
    ) -> tuple[bool, str, Optional[DirectMessage]]:
        clean = (body or "").strip()
        if not clean:
            return False, "Tin nhắn không được để trống.", None
        if len(clean) > MAX_MESSAGE_LENGTH:
            return False, f"Tin nhắn tối đa {MAX_MESSAGE_LENGTH} ký tự (gói Free).", None
        mtype = msg_type if msg_type in ("text", "game_invite", "image") else "text"
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        try:
            r = self.sb._http_call(
                "post",
                f"{self.sb.url}/rest/v1/direct_messages",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=representation"},
                ),
                json={
                    "sender_id": sess.user_id,
                    "recipient_id": (peer_id or "").strip(),
                    "body": clean,
                    "msg_type": mtype,
                    "meta": meta if isinstance(meta, dict) else {},
                },
                timeout=self.sb.timeout,
            )
            if r.status_code not in (200, 201):
                if r.status_code == 403 or "row-level security" in (r.text or "").lower():
                    return False, "Chỉ có thể nhắn tin sau khi hai bạn đã kết bạn.", None
                return False, _format_http_error(r, "Gửi tin nhắn thất bại"), None
            rows = r.json() if r.text else []
            dm = None
            if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                row = rows[0]
                dm = DirectMessage(
                    id=int(row.get("id") or 0),
                    sender_id=str(row.get("sender_id") or sess.user_id),
                    recipient_id=str(row.get("recipient_id") or peer_id),
                    body=str(row.get("body") or clean),
                    msg_type=str(row.get("msg_type") or mtype),
                    meta=dict(row.get("meta")) if isinstance(row.get("meta"), dict) else {},
                    read_at=str(row.get("read_at") or ""),
                    created_at=str(row.get("created_at") or now_iso()),
                )
            return True, "", dm
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi gửi tin: {exc}", None

    def mark_conversation_read(self, db: GameDatabase, peer_id: str) -> bool:
        ok, _, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False
        try:
            r = self.sb._http_call(
                "patch",
                f"{self.sb.url}/rest/v1/direct_messages?sender_id=eq.{peer_id}&recipient_id=eq.{sess.user_id}&read_at=is.null",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=minimal"},
                ),
                json={"read_at": now_iso()},
                timeout=min(self.sb.timeout, 8.0),
            )
            return r.status_code in (200, 204)
        except requests.RequestException:
            return False

    def recall_message(self, db: GameDatabase, message_id: int) -> tuple[bool, str]:
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        try:
            r = self.sb._http_call(
                "delete",
                f"{self.sb.url}/rest/v1/direct_messages?id=eq.{int(message_id)}&sender_id=eq.{sess.user_id}",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if r.status_code in (200, 204):
                return True, "Đã thu hồi tin nhắn."
            return False, _format_http_error(r, "Không thu hồi được tin nhắn")
        except requests.RequestException as exc:
            return False, f"Lỗi mạng: {exc}"

    def prune_old_own_messages(self, db: GameDatabase, days: int = 90) -> bool:
        """Delete own sent messages older than `days` (at most once per 24h) to preserve 500 MB DB."""
        now_t = time.time()
        if (now_t - self._last_prune_ts) < _PRUNE_INTERVAL_SECONDS:
            return False
        ok, _, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(7, int(days)))).isoformat()
        try:
            r = self.sb._http_call(
                "delete",
                f"{self.sb.url}/rest/v1/direct_messages?sender_id=eq.{sess.user_id}&created_at=lt.{quote(cutoff, safe='')}",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=min(self.sb.timeout, 8.0),
            )
            self._last_prune_ts = now_t
            return r.status_code in (200, 204)
        except requests.RequestException:
            return False

    # ---------- Chat Image Messages (<= 95 KB JPEG in private nexus-media) ----------
    def send_image_message(
        self, db: GameDatabase, peer_id: str, image_path: Path
    ) -> tuple[bool, str, Optional[DirectMessage]]:
        src = Path(image_path)
        if not src.is_file():
            return False, "Không tìm thấy tệp ảnh đã chọn.", None
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        try:
            jpg = prepare_chat_image_bytes(src, max_dim=720)
        except Exception as exc:
            return False, f"Không nén được ảnh chat: {exc}", None
        remote_path = f"{sess.user_id}/chat/{int(time.time() * 1000)}.jpg"
        try:
            ru = self.sb._http_call(
                "post",
                f"{self.sb.url}/storage/v1/object/{AVATAR_BUCKET}/{remote_path}",
                headers={
                    "apikey": self.sb.publishable_key,
                    "Authorization": f"Bearer {sess.access_token}",
                    "Content-Type": "image/jpeg",
                    "x-upsert": "true",
                },
                data=jpg,
                timeout=max(self.sb.timeout, 15.0),
            )
            if ru.status_code not in (200, 201):
                return False, _format_http_error(ru, "Tải ảnh chat thất bại"), None
            return self.send_message(
                db,
                peer_id,
                "[Ảnh chụp]",
                msg_type="image",
                meta={"image_path": remote_path, "size_kb": round(len(jpg) / 1024, 1)},
            )
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi gửi ảnh: {exc}", None

    def download_chat_image(self, db: GameDatabase, remote_path: str) -> str:
        rpath = (remote_path or "").strip()
        if not rpath:
            return ""
        cache_dir = AVATARS_DIR / "chat_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        local_name = rpath.replace("/", "_")
        local_file = cache_dir / local_name
        if local_file.is_file() and local_file.stat().st_size > 100:
            return str(local_file)
        ok, _, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return ""
        try:
            r = self.sb._http_call(
                "get",
                f"{self.sb.url}/storage/v1/object/authenticated/{AVATAR_BUCKET}/{rpath}",
                headers={
                    "apikey": self.sb.publishable_key,
                    "Authorization": f"Bearer {sess.access_token}",
                },
                timeout=min(self.sb.timeout, 10.0),
            )
            if r.status_code == 200 and r.content:
                local_file.write_bytes(r.content)
                return str(local_file)
        except requests.RequestException:
            pass
        return ""

    # ---------- Squads (Group Chat, max 15 members) ----------
    def create_squad(
        self, db: GameDatabase, name: str, accent_color: str = "#38BDF8"
    ) -> tuple[bool, str, Optional[SquadInfo]]:
        clean = (name or "").strip()[:40]
        if not clean:
            return False, "Tên nhóm không được để trống.", None
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        code = "SQ-" + secrets.token_hex(3).upper()
        try:
            r = self.sb._http_call(
                "post",
                f"{self.sb.url}/rest/v1/squads",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=representation"},
                ),
                json={
                    "name": clean,
                    "invite_code": code,
                    "owner_id": sess.user_id,
                    "accent_color": accent_color or "#38BDF8",
                },
                timeout=self.sb.timeout,
            )
            if r.status_code not in (200, 201):
                return False, _format_http_error(r, "Tạo nhóm thất bại"), None
            rows = r.json() if r.text else []
            if not (isinstance(rows, list) and rows and isinstance(rows[0], dict)):
                return False, "Không nhận được thông tin nhóm.", None
            sq_id = int(rows[0]["id"])
            self.sb._http_call(
                "post",
                f"{self.sb.url}/rest/v1/squad_members",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=minimal"},
                ),
                json={"squad_id": sq_id, "user_id": sess.user_id, "role": "owner"},
                timeout=self.sb.timeout,
            )
            info = SquadInfo(
                id=sq_id,
                name=clean,
                invite_code=str(rows[0].get("invite_code") or code),
                owner_id=sess.user_id,
                accent_color=accent_color or "#38BDF8",
                member_count=1,
            )
            return True, f"Đã tạo nhóm '{clean}' (Mã mời: {info.invite_code})!", info
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tạo nhóm: {exc}", None

    def join_squad_by_code(self, db: GameDatabase, invite_code: str) -> tuple[bool, str, Optional[SquadInfo]]:
        code = (invite_code or "").strip().upper()
        if not code:
            return False, "Vui lòng nhập mã mời nhóm (VD: SQ-A1B2C3).", None
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        try:
            rs = self.sb._http_call(
                "get",
                f"{self.sb.url}/rest/v1/squads?invite_code=eq.{quote(code, safe='')}&limit=1",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if rs.status_code != 200:
                return False, _format_http_error(rs, "Tìm nhóm thất bại"), None
            rows = rs.json() if rs.text else []
            if not (isinstance(rows, list) and rows and isinstance(rows[0], dict)):
                return False, f"Không tìm thấy nhóm nào với mã '{code}'.", None
            row = rows[0]
            sq_id = int(row["id"])
            rj = self.sb._http_call(
                "post",
                f"{self.sb.url}/rest/v1/squad_members",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=minimal"},
                ),
                json={"squad_id": sq_id, "user_id": sess.user_id, "role": "member"},
                timeout=self.sb.timeout,
            )
            if rj.status_code not in (200, 201, 204):
                low = (rj.text or "").lower()
                if "max 15" in low:
                    return False, "Nhóm đã đủ tối đa 15 thành viên.", None
                if rj.status_code == 409 or "duplicate" in low:
                    return True, f"Bạn đã ở trong nhóm '{row.get('name', '')}'.", SquadInfo(id=sq_id, name=str(row.get("name") or ""), invite_code=code)
                return False, _format_http_error(rj, "Vào nhóm thất bại"), None
            return True, f"Đã tham gia nhóm '{row.get('name', '')}'!", SquadInfo(
                id=sq_id,
                name=str(row.get("name") or ""),
                invite_code=code,
                owner_id=str(row.get("owner_id") or ""),
                pinned_note=str(row.get("pinned_note") or ""),
                accent_color=str(row.get("accent_color") or "#38BDF8"),
            )
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tham gia nhóm: {exc}", None

    def list_my_squads(self, db: GameDatabase) -> tuple[bool, str, list[SquadInfo]]:
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, []
        try:
            rm = self.sb._http_call(
                "get",
                f"{self.sb.url}/rest/v1/squad_members?user_id=eq.{sess.user_id}&select=squad_id",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if rm.status_code != 200:
                return False, _format_http_error(rm, "Tải danh sách nhóm thất bại"), []
            mrows = rm.json() if rm.text else []
            sids = [int(r["squad_id"]) for r in mrows if isinstance(r, dict) and r.get("squad_id")]
            if not sids:
                return True, "", []
            in_expr = ",".join(str(i) for i in sids[:40])
            rs = self.sb._http_call(
                "get",
                f"{self.sb.url}/rest/v1/squads?id=in.({in_expr})&order=updated_at.desc",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if rs.status_code != 200:
                return False, _format_http_error(rs, "Tải thông tin nhóm thất bại"), []
            rows = rs.json() if rs.text else []
            out = [
                SquadInfo(
                    id=int(r["id"]),
                    name=str(r.get("name") or ""),
                    invite_code=str(r.get("invite_code") or ""),
                    owner_id=str(r.get("owner_id") or ""),
                    pinned_note=str(r.get("pinned_note") or ""),
                    accent_color=str(r.get("accent_color") or "#38BDF8"),
                )
                for r in (rows if isinstance(rows, list) else [])
                if isinstance(r, dict)
            ]
            return True, "", out
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải nhóm: {exc}", []

    def leave_squad(self, db: GameDatabase, squad_id: int) -> tuple[bool, str]:
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        try:
            r = self.sb._http_call(
                "delete",
                f"{self.sb.url}/rest/v1/squad_members?squad_id=eq.{int(squad_id)}&user_id=eq.{sess.user_id}",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if r.status_code in (200, 204):
                return True, "Đã rời nhóm."
            return False, _format_http_error(r, "Không rời được nhóm")
        except requests.RequestException as exc:
            return False, f"Lỗi mạng: {exc}"

    def fetch_squad_messages(
        self, db: GameDatabase, squad_id: int, limit: int = 50
    ) -> tuple[bool, str, list[SquadMessage]]:
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, []
        try:
            r = self.sb._http_call(
                "get",
                f"{self.sb.url}/rest/v1/squad_messages?squad_id=eq.{int(squad_id)}&order=id.desc&limit={max(1, min(80, int(limit)))}",
                headers=self.sb._headers(access_token=sess.access_token),
                timeout=self.sb.timeout,
            )
            if r.status_code != 200:
                return False, _format_http_error(r, "Tải tin nhóm thất bại"), []
            raw = r.json() if r.text else []
            rows = [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []
            sender_ids = list({str(x.get("sender_id") or "") for x in rows if x.get("sender_id")})
            names: dict[str, str] = {}
            if sender_ids:
                in_expr = ",".join(f'"{s}"' for s in sender_ids[:50])
                rd = self.sb._http_call(
                    "get",
                    f"{self.sb.url}/rest/v1/social_directory?user_id=in.({in_expr})&select=user_id,display_name",
                    headers=self.sb._headers(access_token=sess.access_token),
                    timeout=min(self.sb.timeout, 8.0),
                )
                if rd.status_code == 200 and rd.text:
                    for d in rd.json() if isinstance(rd.json(), list) else []:
                        if isinstance(d, dict) and d.get("user_id"):
                            names[str(d["user_id"])] = str(d.get("display_name") or "Thành viên")
            out = [
                SquadMessage(
                    id=int(x.get("id") or 0),
                    squad_id=int(x.get("squad_id") or squad_id),
                    sender_id=str(x.get("sender_id") or ""),
                    sender_name=names.get(str(x.get("sender_id") or ""), "Thành viên"),
                    body=str(x.get("body") or ""),
                    msg_type=str(x.get("msg_type") or "text"),
                    meta=dict(x.get("meta")) if isinstance(x.get("meta"), dict) else {},
                    created_at=str(x.get("created_at") or ""),
                )
                for x in rows
            ]
            out.reverse()
            return True, "", out
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải tin nhóm: {exc}", []

    def send_squad_message(
        self, db: GameDatabase, squad_id: int, body: str
    ) -> tuple[bool, str, Optional[SquadMessage]]:
        clean = (body or "").strip()
        if not clean:
            return False, "Tin nhắn trống.", None
        if len(clean) > MAX_MESSAGE_LENGTH:
            return False, f"Tin nhắn tối đa {MAX_MESSAGE_LENGTH} ký tự.", None
        ok, msg, sess = self.sb.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        try:
            r = self.sb._http_call(
                "post",
                f"{self.sb.url}/rest/v1/squad_messages",
                headers=self.sb._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "return=representation"},
                ),
                json={"squad_id": int(squad_id), "sender_id": sess.user_id, "body": clean, "msg_type": "text"},
                timeout=self.sb.timeout,
            )
            if r.status_code not in (200, 201):
                return False, _format_http_error(r, "Gửi tin nhóm thất bại"), None
            rows = r.json() if r.text else []
            sm = None
            if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                row = rows[0]
                sm = SquadMessage(
                    id=int(row.get("id") or 0),
                    squad_id=int(squad_id),
                    sender_id=sess.user_id,
                    sender_name=str(db.get_setting("account_display_name", "") or "Bạn"),
                    body=clean,
                    created_at=str(row.get("created_at") or now_iso()),
                )
            return True, "", sm
        except requests.RequestException as exc:
            return False, f"Lỗi mạng: {exc}", None
