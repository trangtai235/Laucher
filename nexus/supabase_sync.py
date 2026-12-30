import base64
import hashlib
import html as _html
import json
import platform
import re
import secrets
import threading
import time
import uuid
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, quote, urlencode, urlparse

import requests
from PIL import Image

from .config import (
    AVATARS_DIR,
    OAUTH_CALLBACK_PREFERRED_PORT,
    SUPABASE_DEFAULT_PUBLISHABLE_KEY,
    SUPABASE_DEFAULT_URL,
)
from .database import GameDatabase
from .models import Game, GameFolder, GameLauncherApp, now_iso
from .utils import normalize_search_text

SUPABASE_TABLES = (
    "profiles",
    "user_folders",
    "user_games",
    "user_play_sessions",
    "user_launchers",
    "user_devices",
    "game_artwork_catalog",
    "social_directory",
    "friendships",
    "user_presence",
    "direct_messages",
)

AVATAR_BUCKET = "nexus-media"
SAVES_BUCKET = "nexus-saves"
MAX_CLOUD_SAVE_BYTES = 5 * 1024 * 1024  # 5 MB Free-tier friendly cap

_TOMBSTONE_BUCKETS = ("games", "folders", "launchers")
_SAFE_CATALOG_KEY_RE = re.compile(r"^[a-z0-9:_.-]+$")
_PREF_SYNC_KEYS = (
    "show_continue_banner",
    "show_launcher_dock",
    "card_size",
    "view_mode",
    "sort_by",
    "play_reminder_minutes",
    "discord_rpc_enabled",
    "gamepad_enabled",
)


def normalize_supabase_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    if clean and not clean.startswith(("http://", "https://")):
        clean = "https://" + clean
    return clean


def compute_game_key_fields(platform_key: str, external_id: str, title: str) -> str:
    plat = (platform_key or "pc").strip().lower() or "pc"
    ext = (external_id or "").strip().lower()
    if ext:
        return f"{plat}:{ext}"
    slug = re.sub(r"[^a-z0-9]+", "-", normalize_search_text(title or "")).strip("-") or "untitled"
    return f"{plat}:{slug}"


def compute_game_key(game: Game) -> str:
    return compute_game_key_fields(game.platform, game.external_id, game.title)


def compute_launcher_key(app: GameLauncherApp) -> str:
    cat = (app.category or "store").strip().lower() or "store"
    slug = re.sub(r"[^a-z0-9]+", "-", normalize_search_text(app.name or "")).strip("-") or "launcher"
    return f"{cat}:{slug}"


def safe_storage_segment(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "_", (raw or "").strip().lower().replace(":", "_")).strip("_")
    return cleaned or "item"


def get_or_create_device_id(db: GameDatabase) -> str:
    cur = str(db.get_setting("device_id", "") or "").strip()
    if cur:
        return cur
    new_id = uuid.uuid4().hex[:16]
    db.set_setting("device_id", new_id)
    return new_id


def compute_gamer_level(total_playtime_seconds: int) -> tuple[int, int]:
    """Return (level, progress_pct_to_next_level) — 1 level per 5 hours played."""
    sec = max(0, int(total_playtime_seconds or 0))
    per_level = 5 * 3600
    level = 1 + (sec // per_level)
    progress_pct = int(((sec % per_level) / per_level) * 100)
    return level, max(0, min(100, progress_pct))


def prepare_avatar_jpeg_bytes(image_path: Path, size: int = 128) -> bytes:
    """Center-crop and compress an avatar image into a tiny ~8-15 KB JPEG."""
    return prepare_avatar_jpeg_bytes_ex(image_path, size=size, zoom=1.0, offset_x=0.0, offset_y=0.0, rotation=0)


def prepare_avatar_jpeg_bytes_ex(
    image_path: Path,
    size: int = 160,
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    rotation: int = 0,
) -> bytes:
    """Crop, zoom, pan, rotate, and compress an avatar image into a tiny ~10-18 KB JPEG."""
    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        return _render_cropped_avatar_jpeg(
            rgb, size=size, zoom=zoom, offset_x=offset_x, offset_y=offset_y, rotation=rotation
        )


def prepare_avatar_jpeg_bytes_from_raw(
    raw_bytes: bytes,
    size: int = 160,
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    rotation: int = 0,
) -> bytes:
    with Image.open(BytesIO(raw_bytes)) as im:
        rgb = im.convert("RGB")
        return _render_cropped_avatar_jpeg(
            rgb, size=size, zoom=zoom, offset_x=offset_x, offset_y=offset_y, rotation=rotation
        )


def _render_cropped_avatar_jpeg(
    rgb: Image.Image,
    size: int = 160,
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    rotation: int = 0,
) -> bytes:
    rot = int(rotation or 0) % 360
    if rot:
        # PIL rotate is counter-clockwise; negate for intuitive clockwise rotation
        rgb = rgb.rotate(-rot, expand=True)
    w, h = rgb.size
    z = max(1.0, min(3.0, float(zoom or 1.0)))
    base_side = float(min(w, h))
    crop_side = max(16.0, base_side / z)
    max_dx = max(0.0, (w - crop_side) / 2.0)
    max_dy = max(0.0, (h - crop_side) / 2.0)
    cx = (w / 2.0) + max(-1.0, min(1.0, float(offset_x or 0.0))) * max_dx
    cy = (h / 2.0) + max(-1.0, min(1.0, float(offset_y or 0.0))) * max_dy
    left = max(0, min(w - int(round(crop_side)), int(round(cx - crop_side / 2.0))))
    top = max(0, min(h - int(round(crop_side)), int(round(cy - crop_side / 2.0))))
    right = min(w, left + max(1, int(round(crop_side))))
    bottom = min(h, top + max(1, int(round(crop_side))))
    cropped = rgb.crop((left, top, right, bottom))
    if cropped.width != size or cropped.height != size:
        cropped = cropped.resize((size, size), Image.Resampling.LANCZOS)
    buf = BytesIO()
    cropped.save(buf, format="JPEG", quality=84, optimize=True)
    return buf.getvalue()


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge) pair."""
    verifier = secrets.token_urlsafe(48)[:64]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_google_oauth_url(supabase_url: str, redirect_to: str, code_challenge: str) -> str:
    base = normalize_supabase_url(supabase_url)
    params = urlencode(
        {
            "provider": "google",
            "redirect_to": redirect_to,
            "code_challenge": code_challenge,
            "code_challenge_method": "s256",
            "prompt": "select_account",
        }
    )
    return f"{base}/auth/v1/authorize?{params}"


def _oauth_html_page(title: str, subtitle: str, ok: bool = True) -> bytes:
    accent = "#10B981" if ok else "#EF4444"
    safe_title = _html.escape(title)
    safe_sub = _html.escape(subtitle)
    body = f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><title>{safe_title}</title>
<style>
  body {{ margin:0; font-family:'Segoe UI',system-ui,sans-serif; background:#0B0F17; color:#F8FAFC;
         display:flex; align-items:center; justify-content:center; height:100vh; }}
  .card {{ background:#131B2B; border:1px solid #263248; border-radius:16px; padding:32px 38px;
           max-width:420px; text-align:center; box-shadow:0 20px 60px rgba(0,0,0,0.45); }}
  .dot {{ width:52px; height:52px; border-radius:26px; background:{accent}22; border:2px solid {accent};
          color:{accent}; font-size:26px; line-height:48px; margin:0 auto 16px; font-weight:800; }}
  h1 {{ margin:0 0 10px; font-size:20px; }}
  p {{ margin:0; color:#94A3B8; font-size:14px; line-height:1.5; }}
</style></head>
<body><div class="card">
  <div class="dot">{'✓' if ok else '!'}</div>
  <h1>{safe_title}</h1>
  <p>{safe_sub}</p>
</div></body></html>"""
    return body.encode("utf-8")


class _OAuthCallbackServer:
    """Ephemeral localhost HTTP server capturing one Supabase OAuth PKCE callback."""

    def __init__(self, preferred_port: int = OAUTH_CALLBACK_PREFERRED_PORT):
        self.code: str = ""
        self.error: str = ""
        self.error_description: str = ""
        self._done = threading.Event()
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/auth/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = parse_qs(parsed.query)
                code = (qs.get("code") or [""])[0].strip()
                err = (qs.get("error") or [""])[0].strip()
                err_desc = (qs.get("error_description") or [""])[0].strip()
                if code:
                    parent.code = code
                    page = _oauth_html_page(
                        "Đăng nhập Nexus thành công!",
                        "Bạn có thể đóng tab trình duyệt này và quay lại Nexus Game Launcher.",
                        ok=True,
                    )
                else:
                    parent.error = err or "missing_code"
                    parent.error_description = err_desc
                    page = _oauth_html_page(
                        "Đăng nhập chưa hoàn tất",
                        err_desc or "Không nhận được mã xác thực từ Google. Hãy quay lại ứng dụng và thử lại.",
                        ok=False,
                    )
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                parent._done.set()

            def log_message(self, format, *args):  # noqa: A002
                return

        try:
            self._server = HTTPServer(("127.0.0.1", int(preferred_port)), _Handler)
        except OSError:
            self._server = HTTPServer(("127.0.0.1", 0), _Handler)
        self._server.timeout = 0.25
        self.port: int = int(self._server.server_address[1])
        self.redirect_uri: str = f"http://127.0.0.1:{self.port}/auth/callback"

    def wait_for_callback(
        self,
        timeout_sec: float = 180.0,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> tuple[bool, str, str]:
        deadline = time.monotonic() + max(1.0, float(timeout_sec))
        try:
            while not self._done.is_set() and time.monotonic() < deadline:
                if cancel_check is not None and cancel_check():
                    return False, "", "Đã hủy đăng nhập Google."
                self._server.handle_request()
        finally:
            self.close()
        if self.code:
            return True, self.code, ""
        if self.error or self.error_description:
            return False, "", self.error_description or self.error
        return False, "", "Hết thời gian chờ đăng nhập Google. Vui lòng thử lại."

    def close(self) -> None:
        try:
            self._server.server_close()
        except Exception:
            pass


def _load_tombstones(db: GameDatabase) -> dict[str, list[str]]:
    raw = db.get_setting("cloud_tombstones", {})
    out: dict[str, list[str]] = {b: [] for b in _TOMBSTONE_BUCKETS}
    if isinstance(raw, dict):
        for b in _TOMBSTONE_BUCKETS:
            vals = raw.get(b)
            if isinstance(vals, list):
                out[b] = [str(v).strip() for v in vals if str(v).strip()]
    return out


def record_cloud_tombstone(db: GameDatabase, bucket: str, key: str) -> None:
    if bucket not in _TOMBSTONE_BUCKETS:
        return
    clean_key = str(key or "").strip()
    if not clean_key or load_session_from_db(db) is None:
        return
    cur = _load_tombstones(db)
    if clean_key not in cur[bucket]:
        cur[bucket].append(clean_key)
        db.set_setting("cloud_tombstones", cur)


def clear_cloud_tombstones(db: GameDatabase) -> None:
    db.set_setting("cloud_tombstones", {b: [] for b in _TOMBSTONE_BUCKETS})


def estimate_cloud_footprint_kb(db: GameDatabase) -> float:
    """Estimate lightweight Supabase Free-tier usage (Postgres rows + compressed avatar)."""
    games_n = len(db.list_games(include_hidden=True))
    folders_n = len(db.list_folders())
    launchers_n = len(db.list_launchers(pinned_only=False))
    sessions_n = len(db.list_all_play_sessions(limit=500))
    total_bytes = 1200 + games_n * 720 + folders_n * 180 + launchers_n * 240 + sessions_n * 160
    if str(db.get_setting("account_avatar_path", "") or "").strip():
        local_av = str(db.get_setting("account_avatar_local", "") or "").strip()
        if local_av and Path(local_av).is_file():
            try:
                total_bytes += Path(local_av).stat().st_size
            except OSError:
                total_bytes += 12 * 1024
        else:
            total_bytes += 12 * 1024
    return round(total_bytes / 1024.0, 1)


def compute_library_fingerprint(db: GameDatabase) -> str:
    """Fast SHA-256 fingerprint of syncable local library + profile + tombstones state."""
    games = sorted(
        [
            (
                compute_game_key(g),
                g.title,
                int(g.play_count or 0),
                int(g.total_playtime_seconds or 0),
                _normalize_iso_sec(g.last_played_at),
                bool(g.is_favorite),
                bool(g.is_pinned),
                bool(g.is_hidden),
                int(g.rating or 0),
                g.completion_status or "none",
                g.notes or "",
                tuple(sorted(g.tags or [], key=str.lower)),
                int(g.install_size_bytes or 0),
                json.dumps(g.companion_apps or [], ensure_ascii=False, sort_keys=True),
            )
            for g in db.list_games(include_hidden=True)
        ],
        key=lambda x: x[0],
    )
    folders = sorted(
        [(f.name, f.color, f.description, int(f.sort_order or 0)) for f in db.list_folders()],
        key=lambda x: x[0].lower(),
    )
    launchers = sorted(
        [
            (compute_launcher_key(l), l.name, bool(l.is_pinned), int(l.launch_count or 0), l.accent_color or "")
            for l in db.list_launchers(pinned_only=False)
        ],
        key=lambda x: x[0],
    )
    sessions = db.list_all_play_sessions(limit=500)
    sess_sig = (len(sessions), sessions[0]["started_at"] if sessions else "")
    profile_sig = (
        str(db.get_setting("account_display_name", "") or ""),
        str(db.get_setting("account_avatar_color", "#38BDF8") or ""),
        str(db.get_setting("account_avatar_path", "") or ""),
        str(db.get_setting("account_avatar_frame", "none") or "none"),
        str(db.get_setting("account_avatar_preset", "") or ""),
        str(db.get_setting("account_bio", "") or ""),
        str(db.get_setting("account_presence_mode", "online") or "online"),
        str(db.get_setting("account_custom_status", "") or ""),
        bool(db.get_setting("account_show_playing_game", True)),
        str(db.get_setting("theme_name", "cyber_nebula") or ""),
        db.get_setting("custom_theme_colors", {}) or {},
        {k: db.get_setting(k) for k in _PREF_SYNC_KEYS},
    )
    tombstones = _load_tombstones(db)
    blob = json.dumps(
        {"g": games, "f": folders, "l": launchers, "s": sess_sig, "p": profile_sig, "t": tombstones},
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _to_pg_timestamptz(val: Optional[str]) -> Optional[str]:
    clean = str(val or "").strip()
    return clean if clean else None


def _normalize_iso_sec(val: Optional[str]) -> str:
    clean = str(val or "").strip()
    if not clean:
        return ""
    return clean[:19]


def translate_auth_error(raw: str) -> str:
    msg = (raw or "").strip()
    low = msg.lower()
    if "invalid login credentials" in low or "invalid_credentials" in low:
        return "Email hoặc mật khẩu không chính xác."
    if "email not confirmed" in low:
        return "Email chưa được xác nhận. Hãy mở hộp thư bấm link xác nhận rồi thử đăng nhập lại."
    if "user already registered" in low or "already been registered" in low:
        return "Email này đã có tài khoản. Hãy chuyển sang tab Đăng nhập."
    if "password should be at least" in low or "weak_password" in low:
        return "Mật khẩu phải có ít nhất 6 ký tự."
    if "unable to validate email" in low or "invalid email" in low:
        return "Địa chỉ email không hợp lệ."
    if "rate limit" in low or "too many requests" in low or "over_email_send_rate_limit" in low:
        return "Bạn thao tác quá nhanh. Vui lòng đợi 1 phút rồi thử lại."
    if "same password" in low or "different from the old password" in low:
        return "Mật khẩu mới phải khác mật khẩu hiện tại."
    if "project is paused" in low or "540" in low or "paused" in low:
        return (
            "Máy chủ Supabase Free đang tạm ngủ do 7 ngày không hoạt động. "
            "Hãy bấm Restore trong Supabase Dashboard — chế độ Offline vẫn dùng bình thường!"
        )
    if "provider is not enabled" in low or "unsupported provider" in low:
        return (
            "Đăng nhập Google chưa được bật trên máy chủ Supabase. "
            "Hãy vào Supabase Dashboard → Authentication → Providers → Google để bật."
        )
    if "access_denied" in low:
        return "Bạn đã từ chối cấp quyền đăng nhập Google."
    if "invalid_grant" in low or "code verifier" in low or "auth code" in low:
        return "Mã xác thực Google không hợp lệ hoặc đã hết hạn. Vui lòng thử lại."
    return msg or "Đã xảy ra lỗi không xác định. Vui lòng thử lại."


def _format_http_error(resp: requests.Response, prefix: str) -> str:
    if resp.status_code == 540:
        return translate_auth_error("project is paused")
    raw = _extract_error(resp)
    if "paused" in raw.lower():
        return translate_auth_error(raw)
    return f"{prefix} (HTTP {resp.status_code}): {raw}"


def _extract_error(resp: requests.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            return str(
                data.get("msg")
                or data.get("message")
                or data.get("error_description")
                or data.get("error")
                or resp.text
            )
    except Exception:
        pass
    return (resp.text or f"HTTP {resp.status_code}").strip()[:240]


@dataclass
class SupabaseSession:
    access_token: str = ""
    refresh_token: str = ""
    expires_at: int = 0
    user_id: str = ""
    email: str = ""
    auth_provider: str = "email"
    google_name: str = ""
    google_avatar_url: str = ""


@dataclass
class UserProfile:
    user_id: str = ""
    email: str = ""
    display_name: str = ""
    friend_code: str = ""
    avatar_color: str = "#38BDF8"
    avatar_path: str = ""
    avatar_frame: str = "none"
    avatar_preset: str = ""
    bio: str = ""
    presence_mode: str = "online"
    custom_status: str = ""
    show_playing_game: bool = True
    profile_updated_at: str = ""
    theme_name: str = "cyber_nebula"
    custom_theme_colors: dict[str, Any] = field(default_factory=dict)
    preferences: dict[str, Any] = field(default_factory=dict)
    last_synced_at: str = ""


def _fallback_display_name(email: str) -> str:
    clean = (email or "").strip()
    if "@" in clean:
        return clean.split("@", 1)[0].strip() or "Game thủ"
    return clean or "Game thủ"


def save_session_to_db(db: GameDatabase, session: Optional[SupabaseSession]) -> None:
    if session is None:
        db.set_setting("supabase_access_token", "")
        db.set_setting("supabase_refresh_token", "")
        db.set_setting("supabase_expires_at", 0)
        db.set_setting("supabase_user_id", "")
        db.set_setting("supabase_email", "")
        db.set_setting("supabase_auth_provider", "email")
        db.set_setting("account_display_name", "")
        db.set_setting("account_friend_code", "")
        db.set_setting("account_avatar_path", "")
        db.set_setting("account_avatar_local", "")
        db.set_setting("account_avatar_frame", "none")
        db.set_setting("account_avatar_preset", "")
        db.set_setting("account_google_avatar_url", "")
        db.set_setting("account_bio", "")
        db.set_setting("account_presence_mode", "online")
        db.set_setting("account_custom_status", "")
        db.set_setting("account_show_playing_game", True)
        db.set_setting("account_profile_updated_at", "")
        db.set_setting("supabase_last_sync", "")
        db.set_setting("supabase_sync_hash", "")
        clear_cloud_tombstones(db)
        return
    db.set_setting("supabase_access_token", session.access_token or "")
    db.set_setting("supabase_refresh_token", session.refresh_token or "")
    db.set_setting("supabase_expires_at", int(session.expires_at or 0))
    db.set_setting("supabase_user_id", session.user_id or "")
    db.set_setting("supabase_email", session.email or "")
    if session.auth_provider:
        db.set_setting("supabase_auth_provider", session.auth_provider)
    if session.google_avatar_url and session.google_avatar_url.startswith("https://"):
        db.set_setting("account_google_avatar_url", session.google_avatar_url)


def load_session_from_db(db: GameDatabase) -> Optional[SupabaseSession]:
    access = str(db.get_setting("supabase_access_token", "") or "").strip()
    refresh = str(db.get_setting("supabase_refresh_token", "") or "").strip()
    uid = str(db.get_setting("supabase_user_id", "") or "").strip()
    email = str(db.get_setting("supabase_email", "") or "").strip()
    expires = int(db.get_setting("supabase_expires_at", 0) or 0)
    provider = str(db.get_setting("supabase_auth_provider", "email") or "email").strip()
    g_av = str(db.get_setting("account_google_avatar_url", "") or "").strip()
    if not (access or refresh) or not uid:
        return None
    return SupabaseSession(
        access_token=access,
        refresh_token=refresh,
        expires_at=expires,
        user_id=uid,
        email=email,
        auth_provider=provider or "email",
        google_avatar_url=g_av,
    )


def save_profile_to_db(db: GameDatabase, profile: UserProfile) -> None:
    if profile.display_name is not None:
        db.set_setting("account_display_name", str(profile.display_name).strip())
    if profile.friend_code:
        db.set_setting("account_friend_code", str(profile.friend_code).strip())
    if profile.avatar_color:
        db.set_setting("account_avatar_color", str(profile.avatar_color).strip())
    if profile.avatar_path is not None:
        db.set_setting("account_avatar_path", str(profile.avatar_path).strip())
    if profile.avatar_frame:
        db.set_setting("account_avatar_frame", str(profile.avatar_frame).strip())
    if profile.avatar_preset is not None:
        db.set_setting("account_avatar_preset", str(profile.avatar_preset).strip())
    if profile.bio is not None:
        db.set_setting("account_bio", str(profile.bio).strip())
    if profile.presence_mode in ("online", "away", "busy", "invisible"):
        db.set_setting("account_presence_mode", profile.presence_mode)
    if profile.custom_status is not None:
        db.set_setting("account_custom_status", str(profile.custom_status).strip()[:80])
    db.set_setting("account_show_playing_game", bool(profile.show_playing_game))
    if profile.profile_updated_at:
        db.set_setting("account_profile_updated_at", str(profile.profile_updated_at).strip())
    if profile.last_synced_at:
        db.set_setting("supabase_last_sync", str(profile.last_synced_at).strip())


def load_profile_from_db(db: GameDatabase) -> UserProfile:
    sess = load_session_from_db(db)
    email = sess.email if sess else str(db.get_setting("supabase_email", "") or "").strip()
    uid = sess.user_id if sess else ""
    disp = str(db.get_setting("account_display_name", "") or "").strip()
    if not disp and email:
        disp = _fallback_display_name(email)
    friend_code = str(db.get_setting("account_friend_code", "") or "").strip()
    color = str(db.get_setting("account_avatar_color", "#38BDF8") or "#38BDF8").strip()
    avatar_path = str(db.get_setting("account_avatar_path", "") or "").strip()
    avatar_frame = str(db.get_setting("account_avatar_frame", "none") or "none").strip()
    avatar_preset = str(db.get_setting("account_avatar_preset", "") or "").strip()
    bio = str(db.get_setting("account_bio", "") or "").strip()
    presence_mode = str(db.get_setting("account_presence_mode", "online") or "online").strip()
    if presence_mode not in ("online", "away", "busy", "invisible"):
        presence_mode = "online"
    custom_status = str(db.get_setting("account_custom_status", "") or "").strip()[:80]
    show_playing = bool(db.get_setting("account_show_playing_game", True))
    prof_updated = str(db.get_setting("account_profile_updated_at", "") or "").strip()
    theme_name = str(db.get_setting("theme_name", "cyber_nebula") or "cyber_nebula").strip()
    raw_custom = db.get_setting("custom_theme_colors", {})
    custom_cols = dict(raw_custom) if isinstance(raw_custom, dict) else {}
    prefs = {k: db.get_setting(k) for k in _PREF_SYNC_KEYS}
    last_sync = str(db.get_setting("supabase_last_sync", "") or "").strip()
    return UserProfile(
        user_id=uid,
        email=email,
        display_name=disp,
        friend_code=friend_code,
        avatar_color=color or "#38BDF8",
        avatar_path=avatar_path,
        avatar_frame=avatar_frame or "none",
        avatar_preset=avatar_preset,
        bio=bio,
        presence_mode=presence_mode,
        custom_status=custom_status,
        show_playing_game=show_playing,
        profile_updated_at=prof_updated,
        theme_name=theme_name,
        custom_theme_colors=custom_cols,
        preferences=prefs,
        last_synced_at=last_sync,
    )


class SupabaseSyncClient:
    """Managed Nexus Account, Storage & 2-Way Sync client with Keep-Alive connection pooling."""

    def __init__(
        self,
        url: Optional[str] = None,
        publishable_key: Optional[str] = None,
        timeout: float = 12.0,
    ):
        resolved_url = url if (url is not None and str(url).strip()) else SUPABASE_DEFAULT_URL
        resolved_key = (
            publishable_key
            if (publishable_key is not None and str(publishable_key).strip())
            else SUPABASE_DEFAULT_PUBLISHABLE_KEY
        )
        self.url = normalize_supabase_url(resolved_url)
        self.publishable_key = str(resolved_key or "").strip()
        self.timeout = float(timeout)
        self._http = requests.Session()

    def close(self) -> None:
        try:
            self._http.close()
        except Exception:
            pass

    def _http_call(self, method: str, url: str, **kwargs) -> requests.Response:
        # Use Keep-Alive Session in production while honoring unittest.mock.patch("...requests.<method>")
        mod_fn = getattr(requests, method)
        if type(mod_fn).__module__.startswith("unittest.mock"):
            return mod_fn(url, **kwargs)
        return getattr(self._http, method)(url, **kwargs)

    def _headers(self, access_token: str = "", extra: Optional[dict] = None) -> dict[str, str]:
        headers = {
            "apikey": self.publishable_key,
            "Content-Type": "application/json",
        }
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        if extra:
            headers.update(extra)
        return headers

    def _validate_config(self) -> Optional[str]:
        if not self.url:
            return "Chưa cấu hình máy chủ tài khoản Nexus."
        if not self.publishable_key:
            return "Thiếu khóa công khai (Publishable Key) cho máy chủ tài khoản."
        if self.publishable_key.startswith("sb_secret_"):
            return "Không dùng Secret Key trên app desktop! Chỉ sử dụng Publishable Key."
        return None

    def _parse_session(self, data: dict) -> Optional[SupabaseSession]:
        access = str(data.get("access_token") or "")
        refresh = str(data.get("refresh_token") or "")
        user = data.get("user") if isinstance(data.get("user"), dict) else {}
        uid = str(user.get("id") or "")
        email = str(user.get("email") or "")
        if not access or not uid:
            return None
        expires_at = int(data.get("expires_at") or 0)
        if expires_at <= 0:
            expires_in = int(data.get("expires_in") or 3600)
            expires_at = int(time.time()) + expires_in
        app_meta = user.get("app_metadata") if isinstance(user.get("app_metadata"), dict) else {}
        user_meta = user.get("user_metadata") if isinstance(user.get("user_metadata"), dict) else {}
        provider = str(app_meta.get("provider") or "email").strip().lower() or "email"
        g_name = str(
            user_meta.get("full_name") or user_meta.get("name") or user_meta.get("display_name") or ""
        ).strip()
        g_av = str(user_meta.get("avatar_url") or user_meta.get("picture") or "").strip()
        if g_av and not g_av.startswith("https://"):
            g_av = ""
        return SupabaseSession(
            access_token=access,
            refresh_token=refresh,
            expires_at=expires_at,
            user_id=uid,
            email=email,
            auth_provider=provider,
            google_name=g_name,
            google_avatar_url=g_av,
        )

    def _upsert_profile_row(
        self,
        access_token: str,
        user_id: str,
        display_name: str,
        avatar_color: str = "#38BDF8",
        avatar_path: str = "",
        bio: str = "",
        theme_name: str = "cyber_nebula",
        custom_theme_colors: Optional[dict[str, Any]] = None,
        preferences: Optional[dict[str, Any]] = None,
        last_synced_at: Optional[str] = None,
        avatar_frame: str = "none",
        avatar_preset: str = "",
        presence_mode: str = "online",
        custom_status: str = "",
        show_playing_game: bool = True,
        profile_updated_at: Optional[str] = None,
        friend_code: Optional[str] = None,
    ) -> requests.Response:
        pmode = presence_mode if presence_mode in ("online", "away", "busy", "invisible") else "online"
        body: dict[str, Any] = {
            "id": user_id,
            "display_name": (display_name or "").strip(),
            "avatar_color": (avatar_color or "#38BDF8").strip(),
            "avatar_path": (avatar_path or "").strip(),
            "avatar_frame": (avatar_frame or "none").strip() or "none",
            "avatar_preset": (avatar_preset or "").strip(),
            "bio": (bio or "").strip(),
            "presence_mode": pmode,
            "custom_status": (custom_status or "").strip()[:80],
            "show_playing_game": bool(show_playing_game),
            "theme_name": (theme_name or "cyber_nebula").strip(),
            "custom_theme_colors": custom_theme_colors if isinstance(custom_theme_colors, dict) else {},
            "preferences": preferences if isinstance(preferences, dict) else {},
        }
        if friend_code is not None and friend_code.strip():
            body["friend_code"] = friend_code.strip()
        if profile_updated_at is not None:
            body["profile_updated_at"] = _to_pg_timestamptz(profile_updated_at)
        if last_synced_at is not None:
            body["last_synced_at"] = _to_pg_timestamptz(last_synced_at)
        return self._http_call(
            "post",
            f"{self.url}/rest/v1/profiles?on_conflict=id",
            headers=self._headers(
                access_token=access_token,
                extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
            ),
            json=body,
            timeout=self.timeout,
        )

    def test_connection(self, access_token: str = "") -> tuple[bool, str, dict]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, {"tables_ready": False}
        try:
            r_auth = self._http_call(
                "get",
                f"{self.url}/auth/v1/settings",
                headers=self._headers(),
                timeout=self.timeout,
            )
            if r_auth.status_code != 200:
                return False, f"Không kết nối được máy chủ xác thực (HTTP {r_auth.status_code}).", {"tables_ready": False}

            r_rest = self._http_call(
                "get",
                f"{self.url}/rest/v1/profiles?select=id&limit=1",
                headers=self._headers(access_token=access_token),
                timeout=self.timeout,
            )
            body_low = (r_rest.text or "").lower()
            if r_rest.status_code == 404 or "pgrst205" in body_low or "could not find the table" in body_low:
                return False, "Máy chủ chưa sẵn sàng bảng dữ liệu tài khoản (profiles).", {"tables_ready": False}
            if r_rest.status_code in (200, 401, 403):
                return True, "Máy chủ tài khoản Nexus đã sẵn sàng (Auth + RLS đang hoạt động).", {"tables_ready": True}
            return True, f"Kết nối Auth thành công nhưng REST trả về HTTP {r_rest.status_code}.", {"tables_ready": False}
        except requests.RequestException as exc:
            return False, f"Không thể kết nối tới máy chủ Nexus: {exc}", {"tables_ready": False}

    def sign_up(
        self, email: str, password: str, display_name: str = ""
    ) -> tuple[bool, str, Optional[SupabaseSession]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        email_clean = (email or "").strip()
        disp_clean = (display_name or "").strip()
        if not email_clean or not password:
            return False, "Vui lòng nhập đầy đủ Email và Mật khẩu.", None
        if len(password) < 6:
            return False, "Mật khẩu phải có ít nhất 6 ký tự.", None
        payload: dict[str, Any] = {"email": email_clean, "password": password}
        if disp_clean:
            payload["data"] = {"display_name": disp_clean}
        try:
            r = self._http_call(
                "post",
                f"{self.url}/auth/v1/signup",
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            )
            if r.status_code not in (200, 201):
                return False, translate_auth_error(_extract_error(r)), None
            data = r.json() if r.text else {}
            sess = self._parse_session(data)
            if sess is not None:
                try:
                    self._upsert_profile_row(
                        access_token=sess.access_token,
                        user_id=sess.user_id,
                        display_name=disp_clean or _fallback_display_name(sess.email),
                    )
                except requests.RequestException:
                    pass
                return True, f"Chào mừng {disp_clean or sess.email}! Tài khoản đã sẵn sàng.", sess
            return (
                True,
                "Đã gửi email xác nhận tài khoản! Hãy mở hộp thư bấm link xác nhận rồi quay lại Đăng nhập.",
                None,
            )
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đăng ký: {exc}", None

    def sign_in(self, email: str, password: str) -> tuple[bool, str, Optional[SupabaseSession]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        email_clean = (email or "").strip()
        if not email_clean or not password:
            return False, "Vui lòng nhập đầy đủ Email và Mật khẩu.", None
        try:
            r = self._http_call(
                "post",
                f"{self.url}/auth/v1/token?grant_type=password",
                headers=self._headers(),
                json={"email": email_clean, "password": password},
                timeout=self.timeout,
            )
            if r.status_code != 200:
                return False, translate_auth_error(_extract_error(r)), None
            sess = self._parse_session(r.json())
            if sess is None:
                return False, "Phản hồi đăng nhập thiếu token.", None
            return True, f"Đã đăng nhập: {sess.email}", sess
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đăng nhập: {exc}", None

    def exchange_pkce_code(
        self, auth_code: str, code_verifier: str
    ) -> tuple[bool, str, Optional[SupabaseSession]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        code = (auth_code or "").strip()
        verifier = (code_verifier or "").strip()
        if not code or not verifier:
            return False, "Thiếu mã xác thực hoặc PKCE verifier.", None
        try:
            r = self._http_call(
                "post",
                f"{self.url}/auth/v1/token?grant_type=pkce",
                headers=self._headers(),
                json={"auth_code": code, "code_verifier": verifier},
                timeout=self.timeout,
            )
            if r.status_code != 200:
                return False, translate_auth_error(_extract_error(r)), None
            sess = self._parse_session(r.json())
            if sess is None:
                return False, "Phản hồi đăng nhập Google thiếu token.", None
            return True, f"Đã đăng nhập Google: {sess.email}", sess
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi xác thực Google: {exc}", None

    def sign_in_with_google(
        self,
        open_browser_cb: Optional[Callable[[str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        timeout_sec: float = 180.0,
    ) -> tuple[bool, str, Optional[SupabaseSession], str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None, ""
        verifier, challenge = generate_pkce_pair()
        try:
            server = _OAuthCallbackServer()
        except OSError as exc:
            return False, f"Không mở được cổng nhận đăng nhập nội bộ: {exc}", None, ""
        auth_url = build_google_oauth_url(self.url, server.redirect_uri, challenge)
        try:
            if open_browser_cb is not None:
                open_browser_cb(auth_url)
            else:
                webbrowser.open(auth_url)
        except Exception:
            pass
        ok_cb, code, err_cb = server.wait_for_callback(timeout_sec=timeout_sec, cancel_check=cancel_check)
        if not ok_cb:
            return False, translate_auth_error(err_cb), None, auth_url
        ok_ex, msg_ex, sess = self.exchange_pkce_code(code, verifier)
        return ok_ex, msg_ex, sess, auth_url

    def send_password_reset(self, email: str) -> tuple[bool, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err
        email_clean = (email or "").strip()
        if not email_clean:
            return False, "Vui lòng nhập địa chỉ Email để đặt lại mật khẩu."
        try:
            r = self._http_call(
                "post",
                f"{self.url}/auth/v1/recover",
                headers=self._headers(),
                json={"email": email_clean},
                timeout=self.timeout,
            )
            if r.status_code not in (200, 204):
                return False, translate_auth_error(_extract_error(r))
            return True, "Đã gửi hướng dẫn đặt lại mật khẩu tới email của bạn!"
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi gửi email đặt lại mật khẩu: {exc}"

    def change_password(self, db: GameDatabase, new_password: str) -> tuple[bool, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err
        if not new_password or len(new_password) < 6:
            return False, "Mật khẩu mới phải có ít nhất 6 ký tự."
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        try:
            r = self._http_call(
                "put",
                f"{self.url}/auth/v1/user",
                headers=self._headers(access_token=sess.access_token),
                json={"password": new_password},
                timeout=self.timeout,
            )
            if r.status_code != 200:
                return False, translate_auth_error(_extract_error(r))
            return True, "Đã cập nhật mật khẩu mới thành công!"
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đổi mật khẩu: {exc}"

    def refresh_session(self, refresh_token: str) -> tuple[bool, str, Optional[SupabaseSession]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        if not refresh_token:
            return False, "Phiên đăng nhập đã hết hạn — vui lòng đăng nhập lại.", None
        try:
            r = self._http_call(
                "post",
                f"{self.url}/auth/v1/token?grant_type=refresh_token",
                headers=self._headers(),
                json={"refresh_token": refresh_token},
                timeout=self.timeout,
            )
            if r.status_code != 200:
                return False, "Phiên đăng nhập đã hết hạn — vui lòng đăng nhập lại.", None
            sess = self._parse_session(r.json())
            if sess is None:
                return False, "Không làm mới được phiên đăng nhập.", None
            return True, "Đã làm mới phiên đăng nhập.", sess
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi làm mới phiên: {exc}", None

    def sign_out(self, access_token: str) -> bool:
        if not self.url or not self.publishable_key or not access_token:
            return False
        try:
            r = self._http_call(
                "post",
                f"{self.url}/auth/v1/logout",
                headers=self._headers(access_token=access_token),
                timeout=self.timeout,
            )
            return r.status_code in (200, 204)
        except requests.RequestException:
            return False

    def ensure_valid_session(self, db: GameDatabase) -> tuple[bool, str, Optional[SupabaseSession]]:
        sess = load_session_from_db(db)
        if sess is None:
            return False, "Bạn chưa đăng nhập tài khoản Nexus.", None
        if sess.access_token and sess.expires_at > int(time.time()) + 60:
            return True, "", sess
        if not sess.refresh_token:
            return False, "Phiên đăng nhập đã hết hạn — vui lòng đăng nhập lại.", None
        ok, msg, refreshed = self.refresh_session(sess.refresh_token)
        if not ok or refreshed is None:
            return False, msg, None
        save_session_to_db(db, refreshed)
        return True, "", refreshed

    def _apply_cloud_profile_row(
        self, db: GameDatabase, local_prof: UserProfile, pr: dict[str, Any]
    ) -> tuple[bool, bool]:
        """Merge a remote profiles row into local_prof using LWW when profile_updated_at exists.
        Returns (theme_synced, avatar_removed).
        """
        theme_synced = False
        avatar_removed = False
        c_fc = str(pr.get("friend_code") or "").strip()
        if c_fc:
            local_prof.friend_code = c_fc

        c_upd = _normalize_iso_sec(pr.get("profile_updated_at"))
        l_upd = _normalize_iso_sec(local_prof.profile_updated_at)
        cloud_newer = bool(c_upd and (not l_upd or c_upd > l_upd))

        c_name = str(pr.get("display_name") or "").strip()
        c_color = str(pr.get("avatar_color") or "").strip()
        c_avatar = str(pr.get("avatar_path") or "").strip()
        c_frame = str(pr.get("avatar_frame") or "").strip()
        c_preset = str(pr.get("avatar_preset") or "").strip()
        c_bio = str(pr.get("bio") or "").strip()
        c_pmode = str(pr.get("presence_mode") or "").strip()
        c_cstatus = str(pr.get("custom_status") or "").strip()[:80]
        c_show_game = pr.get("show_playing_game")
        c_theme = str(pr.get("theme_name") or "").strip()
        c_custom = pr.get("custom_theme_colors")
        c_prefs = pr.get("preferences")

        if cloud_newer:
            if c_name:
                local_prof.display_name = c_name
            if c_color:
                local_prof.avatar_color = c_color
            if c_avatar != local_prof.avatar_path:
                local_prof.avatar_path = c_avatar
                if not c_avatar:
                    avatar_removed = True
            if c_frame:
                local_prof.avatar_frame = c_frame
            local_prof.avatar_preset = c_preset
            local_prof.bio = c_bio
            if c_pmode in ("online", "away", "busy", "invisible"):
                local_prof.presence_mode = c_pmode
            local_prof.custom_status = c_cstatus
            if isinstance(c_show_game, bool):
                local_prof.show_playing_game = c_show_game
            if c_theme and c_theme != local_prof.theme_name:
                local_prof.theme_name = c_theme
                db.set_setting("theme_name", c_theme)
                theme_synced = True
            if isinstance(c_custom, dict):
                local_prof.custom_theme_colors = dict(c_custom)
                db.set_setting("custom_theme_colors", dict(c_custom))
                theme_synced = True
            if isinstance(c_prefs, dict):
                for pk in _PREF_SYNC_KEYS:
                    if pk in c_prefs and c_prefs[pk] is not None:
                        local_prof.preferences[pk] = c_prefs[pk]
                        db.set_setting(pk, c_prefs[pk])
            local_prof.profile_updated_at = c_upd
        else:
            # Backward-compatible fill-empty merge (legacy rows or equal/older cloud timestamp)
            if c_name and (not c_upd or not local_prof.display_name):
                local_prof.display_name = c_name
            if c_color and not c_upd:
                local_prof.avatar_color = c_color
            if c_avatar and not local_prof.avatar_path:
                local_prof.avatar_path = c_avatar
            if c_frame and local_prof.avatar_frame in ("", "none") and c_frame != "none":
                local_prof.avatar_frame = c_frame
            if c_preset and not local_prof.avatar_preset:
                local_prof.avatar_preset = c_preset
            if c_bio and not local_prof.bio:
                local_prof.bio = c_bio
            if c_pmode in ("online", "away", "busy", "invisible") and not l_upd:
                local_prof.presence_mode = c_pmode
            if c_cstatus and not local_prof.custom_status and not l_upd:
                local_prof.custom_status = c_cstatus
            if isinstance(c_show_game, bool) and not l_upd:
                local_prof.show_playing_game = c_show_game
            if c_theme and local_prof.theme_name == "cyber_nebula" and c_theme != "cyber_nebula":
                local_prof.theme_name = c_theme
                db.set_setting("theme_name", c_theme)
                theme_synced = True
            if isinstance(c_custom, dict) and c_custom and not local_prof.custom_theme_colors:
                local_prof.custom_theme_colors = dict(c_custom)
                db.set_setting("custom_theme_colors", dict(c_custom))
                theme_synced = True
            if isinstance(c_prefs, dict):
                for pk in _PREF_SYNC_KEYS:
                    if pk in c_prefs and c_prefs[pk] is not None:
                        if not local_prof.preferences.get(pk) and c_prefs[pk]:
                            local_prof.preferences[pk] = c_prefs[pk]
                            db.set_setting(pk, c_prefs[pk])
            if c_upd and not l_upd:
                local_prof.profile_updated_at = c_upd

        if avatar_removed:
            local_av = str(db.get_setting("account_avatar_local", "") or "").strip()
            if local_av and Path(local_av).is_file():
                try:
                    Path(local_av).unlink()
                except OSError:
                    pass
            db.set_setting("account_avatar_local", "")

        save_profile_to_db(db, local_prof)
        return theme_synced, avatar_removed

    def fetch_profile(self, db: GameDatabase) -> tuple[bool, str, Optional[UserProfile]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        local_prof = load_profile_from_db(db)
        try:
            r = self._http_call(
                "get",
                f"{self.url}/rest/v1/profiles?id=eq.{sess.user_id}&limit=1",
                headers=self._headers(access_token=sess.access_token),
                timeout=self.timeout,
            )
            if r.status_code != 200:
                return False, f"Không tải được hồ sơ (HTTP {r.status_code}): {_extract_error(r)}", None
            rows = r.json() if r.text else []
            if rows and isinstance(rows[0], dict):
                self._apply_cloud_profile_row(db, local_prof, rows[0])
                last_sync = str(rows[0].get("last_synced_at") or "").strip()
                if last_sync:
                    local_prof.last_synced_at = last_sync
                    db.set_setting("supabase_last_sync", last_sync)
                prof = local_prof
            else:
                prof = UserProfile(
                    user_id=sess.user_id,
                    email=sess.email,
                    display_name=local_prof.display_name or sess.google_name or _fallback_display_name(sess.email),
                    friend_code=local_prof.friend_code,
                    avatar_color=local_prof.avatar_color or "#38BDF8",
                    avatar_path=local_prof.avatar_path,
                    avatar_frame=local_prof.avatar_frame,
                    avatar_preset=local_prof.avatar_preset,
                    bio=local_prof.bio,
                    presence_mode=local_prof.presence_mode,
                    custom_status=local_prof.custom_status,
                    show_playing_game=local_prof.show_playing_game,
                    profile_updated_at=now_iso(),
                    theme_name=local_prof.theme_name,
                    custom_theme_colors=local_prof.custom_theme_colors,
                    preferences=local_prof.preferences,
                    last_synced_at=local_prof.last_synced_at,
                )
                self._upsert_profile_row(
                    access_token=sess.access_token,
                    user_id=sess.user_id,
                    display_name=prof.display_name,
                    avatar_color=prof.avatar_color,
                    avatar_path=prof.avatar_path,
                    bio=prof.bio,
                    theme_name=prof.theme_name,
                    custom_theme_colors=prof.custom_theme_colors,
                    preferences=prof.preferences,
                    avatar_frame=prof.avatar_frame,
                    avatar_preset=prof.avatar_preset,
                    presence_mode=prof.presence_mode,
                    custom_status=prof.custom_status,
                    show_playing_game=prof.show_playing_game,
                    profile_updated_at=prof.profile_updated_at,
                )
                save_profile_to_db(db, prof)
            if prof.avatar_path:
                local_av = str(db.get_setting("account_avatar_local", "") or "").strip()
                if not local_av or not Path(local_av).is_file():
                    self.download_avatar(db, prof.avatar_path)
            return True, "Đã tải hồ sơ tài khoản.", prof
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải hồ sơ: {exc}", None

    def update_profile(
        self,
        db: GameDatabase,
        display_name: str,
        avatar_color: str,
        bio: str,
        avatar_frame: Optional[str] = None,
        avatar_preset: Optional[str] = None,
        presence_mode: Optional[str] = None,
        custom_status: Optional[str] = None,
        show_playing_game: Optional[bool] = None,
    ) -> tuple[bool, str, Optional[UserProfile]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        local_prof = load_profile_from_db(db)
        disp = (display_name or "").strip() or _fallback_display_name(sess.email)
        color = (avatar_color or "#38BDF8").strip()
        bio_clean = (bio or "").strip()
        frame = (avatar_frame if avatar_frame is not None else local_prof.avatar_frame) or "none"
        preset = (avatar_preset if avatar_preset is not None else local_prof.avatar_preset) or ""
        pmode = presence_mode if presence_mode in ("online", "away", "busy", "invisible") else local_prof.presence_mode
        cstatus = (custom_status if custom_status is not None else local_prof.custom_status).strip()[:80]
        show_game = local_prof.show_playing_game if show_playing_game is None else bool(show_playing_game)
        upd_ts = now_iso()
        try:
            r = self._upsert_profile_row(
                access_token=sess.access_token,
                user_id=sess.user_id,
                display_name=disp,
                avatar_color=color,
                avatar_path=local_prof.avatar_path,
                bio=bio_clean,
                theme_name=local_prof.theme_name,
                custom_theme_colors=local_prof.custom_theme_colors,
                preferences=local_prof.preferences,
                avatar_frame=frame,
                avatar_preset=preset,
                presence_mode=pmode,
                custom_status=cstatus,
                show_playing_game=show_game,
                profile_updated_at=upd_ts,
                friend_code=local_prof.friend_code or None,
            )
            if r.status_code not in (200, 201, 204):
                return False, f"Lưu hồ sơ thất bại (HTTP {r.status_code}): {_extract_error(r)}", None
            prof = UserProfile(
                user_id=sess.user_id,
                email=sess.email,
                display_name=disp,
                friend_code=local_prof.friend_code,
                avatar_color=color,
                avatar_path=local_prof.avatar_path,
                avatar_frame=frame,
                avatar_preset=preset,
                bio=bio_clean,
                presence_mode=pmode,
                custom_status=cstatus,
                show_playing_game=show_game,
                profile_updated_at=upd_ts,
                theme_name=local_prof.theme_name,
                custom_theme_colors=local_prof.custom_theme_colors,
                preferences=local_prof.preferences,
                last_synced_at=local_prof.last_synced_at,
            )
            save_profile_to_db(db, prof)
            return True, "Đã lưu hồ sơ game thủ!", prof
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi lưu hồ sơ: {exc}", None

    # ---------- Supabase Storage: Avatars & Cloud Saves ----------
    def upload_avatar_bytes(
        self,
        db: GameDatabase,
        jpeg_bytes: bytes,
        avatar_frame: Optional[str] = None,
        avatar_preset: Optional[str] = "",
        avatar_color: Optional[str] = None,
    ) -> tuple[bool, str, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, ""
        if not jpeg_bytes:
            return False, "Dữ liệu ảnh đại diện trống.", ""
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, ""
        remote_path = f"{sess.user_id}/avatar.jpg"
        try:
            r = self._http_call(
                "post",
                f"{self.url}/storage/v1/object/{AVATAR_BUCKET}/{remote_path}",
                headers={
                    "apikey": self.publishable_key,
                    "Authorization": f"Bearer {sess.access_token}",
                    "Content-Type": "image/jpeg",
                    "x-upsert": "true",
                },
                data=jpeg_bytes,
                timeout=max(self.timeout, 15.0),
            )
            if r.status_code not in (200, 201):
                return False, f"Tải ảnh đại diện thất bại (HTTP {r.status_code}): {_extract_error(r)}", ""
            AVATARS_DIR.mkdir(parents=True, exist_ok=True)
            local_file = AVATARS_DIR / f"{sess.user_id}.jpg"
            local_file.write_bytes(jpeg_bytes)
            local_prof = load_profile_from_db(db)
            local_prof.avatar_path = remote_path
            if avatar_frame is not None:
                local_prof.avatar_frame = avatar_frame
            if avatar_preset is not None:
                local_prof.avatar_preset = avatar_preset
            if avatar_color:
                local_prof.avatar_color = avatar_color
            local_prof.profile_updated_at = now_iso()
            db.set_setting("account_avatar_local", str(local_file))
            save_profile_to_db(db, local_prof)
            try:
                self._upsert_profile_row(
                    access_token=sess.access_token,
                    user_id=sess.user_id,
                    display_name=local_prof.display_name,
                    avatar_color=local_prof.avatar_color,
                    avatar_path=remote_path,
                    bio=local_prof.bio,
                    theme_name=local_prof.theme_name,
                    custom_theme_colors=local_prof.custom_theme_colors,
                    preferences=local_prof.preferences,
                    avatar_frame=local_prof.avatar_frame,
                    avatar_preset=local_prof.avatar_preset,
                    presence_mode=local_prof.presence_mode,
                    custom_status=local_prof.custom_status,
                    show_playing_game=local_prof.show_playing_game,
                    profile_updated_at=local_prof.profile_updated_at,
                    friend_code=local_prof.friend_code or None,
                )
            except requests.RequestException:
                pass
            return True, f"Đã cập nhật ảnh đại diện ({len(jpeg_bytes) / 1024:.1f} KB)!", str(local_file)
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải ảnh đại diện: {exc}", ""

    def upload_avatar(self, db: GameDatabase, image_path: Path) -> tuple[bool, str, str]:
        src = Path(image_path)
        if not src.is_file():
            return False, "Không tìm thấy tệp ảnh đã chọn.", ""
        try:
            jpeg_bytes = prepare_avatar_jpeg_bytes(src, size=128)
        except Exception as exc:
            return False, f"Không thể xử lý ảnh đại diện: {exc}", ""
        return self.upload_avatar_bytes(db, jpeg_bytes, avatar_preset="")

    def import_avatar_from_url(self, db: GameDatabase, avatar_url: str) -> tuple[bool, str, str]:
        url = (avatar_url or "").strip()
        if not url.startswith("https://"):
            return False, "URL ảnh đại diện không hợp lệ.", ""
        try:
            r = self._http_call("get", url, timeout=min(self.timeout, 10.0))
            if r.status_code != 200 or not r.content:
                return False, "Không tải được ảnh đại diện từ Google.", ""
            jpeg_bytes = prepare_avatar_jpeg_bytes_from_raw(r.content, size=160)
        except Exception as exc:
            return False, f"Không xử lý được ảnh đại diện Google: {exc}", ""
        return self.upload_avatar_bytes(db, jpeg_bytes, avatar_preset="")

    def download_avatar(self, db: GameDatabase, avatar_path: str = "") -> Optional[str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return None
        ok, _, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return None
        rpath = (avatar_path or str(db.get_setting("account_avatar_path", "") or "")).strip()
        if not rpath:
            return None
        try:
            r = self._http_call(
                "get",
                f"{self.url}/storage/v1/object/authenticated/{AVATAR_BUCKET}/{rpath}",
                headers={
                    "apikey": self.publishable_key,
                    "Authorization": f"Bearer {sess.access_token}",
                },
                timeout=self.timeout,
            )
            if r.status_code != 200 or not r.content:
                return None
            AVATARS_DIR.mkdir(parents=True, exist_ok=True)
            local_file = AVATARS_DIR / f"{sess.user_id}.jpg"
            local_file.write_bytes(r.content)
            db.set_setting("account_avatar_local", str(local_file))
            return str(local_file)
        except requests.RequestException:
            return None

    def upload_game_save_zip(self, db: GameDatabase, game: Game, zip_path: Path) -> tuple[bool, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err
        zp = Path(zip_path)
        if not zp.is_file():
            return False, "Không tìm thấy tệp sao lưu Save (.zip)."
        size = zp.stat().st_size
        if size > MAX_CLOUD_SAVE_BYTES:
            return False, "Bản sao lưu Save vượt quá giới hạn gói Free (5 MB)."
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        safe_key = safe_storage_segment(compute_game_key(game))
        remote_path = f"{sess.user_id}/{safe_key}/latest.zip"
        try:
            data = zp.read_bytes()
            r = self._http_call(
                "post",
                f"{self.url}/storage/v1/object/{SAVES_BUCKET}/{remote_path}",
                headers={
                    "apikey": self.publishable_key,
                    "Authorization": f"Bearer {sess.access_token}",
                    "Content-Type": "application/zip",
                    "x-upsert": "true",
                },
                data=data,
                timeout=max(self.timeout, 30.0),
            )
            if r.status_code not in (200, 201):
                return False, f"Tải Save lên Cloud thất bại (HTTP {r.status_code}): {_extract_error(r)}"
            return True, f"Đã đẩy Save lên Cloud thành công ({size / 1024:.1f} KB)!"
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đẩy Save lên Cloud: {exc}"

    def download_game_save_zip(
        self, db: GameDatabase, game: Game, dest_dir: Path
    ) -> tuple[bool, str, Optional[Path]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        safe_key = safe_storage_segment(compute_game_key(game))
        remote_path = f"{sess.user_id}/{safe_key}/latest.zip"
        try:
            r = self._http_call(
                "get",
                f"{self.url}/storage/v1/object/authenticated/{SAVES_BUCKET}/{remote_path}",
                headers={
                    "apikey": self.publishable_key,
                    "Authorization": f"Bearer {sess.access_token}",
                },
                timeout=max(self.timeout, 30.0),
            )
            if r.status_code in (400, 404):
                return False, "Chưa có bản Save nào trên Cloud cho game này.", None
            if r.status_code != 200 or not r.content:
                return False, f"Tải Save từ Cloud thất bại (HTTP {r.status_code}).", None
            out_dir = Path(dest_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / "cloud_latest.zip"
            out_path.write_bytes(r.content)
            return True, f"Đã tải Save từ Cloud ({len(r.content) / 1024:.1f} KB)!", out_path
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải Save từ Cloud: {exc}", None

    def delete_avatar(self, db: GameDatabase) -> tuple[bool, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        remote_path = str(db.get_setting("account_avatar_path", "") or "").strip()
        try:
            if remote_path:
                self._http_call(
                    "delete",
                    f"{self.url}/storage/v1/object/{AVATAR_BUCKET}/{remote_path}",
                    headers={
                        "apikey": self.publishable_key,
                        "Authorization": f"Bearer {sess.access_token}",
                    },
                    timeout=self.timeout,
                )
            local_av = str(db.get_setting("account_avatar_local", "") or "").strip()
            if local_av and Path(local_av).is_file():
                try:
                    Path(local_av).unlink()
                except OSError:
                    pass
            db.set_setting("account_avatar_path", "")
            db.set_setting("account_avatar_local", "")
            local_prof = load_profile_from_db(db)
            local_prof.avatar_path = ""
            self._upsert_profile_row(
                access_token=sess.access_token,
                user_id=sess.user_id,
                display_name=local_prof.display_name,
                avatar_color=local_prof.avatar_color,
                avatar_path="",
                bio=local_prof.bio,
                theme_name=local_prof.theme_name,
                custom_theme_colors=local_prof.custom_theme_colors,
                preferences=local_prof.preferences,
                avatar_frame=local_prof.avatar_frame,
                avatar_preset=local_prof.avatar_preset,
                presence_mode=local_prof.presence_mode,
                custom_status=local_prof.custom_status,
                show_playing_game=local_prof.show_playing_game,
                profile_updated_at=now_iso(),
                friend_code=local_prof.friend_code or None,
            )
            return True, "Đã xóa ảnh đại diện khỏi Cloud."
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi xóa ảnh đại diện: {exc}"

    def delete_game_save_zip(self, db: GameDatabase, game: Game) -> tuple[bool, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        safe_key = safe_storage_segment(compute_game_key(game))
        remote_path = f"{sess.user_id}/{safe_key}/latest.zip"
        try:
            r = self._http_call(
                "delete",
                f"{self.url}/storage/v1/object/{SAVES_BUCKET}/{remote_path}",
                headers={
                    "apikey": self.publishable_key,
                    "Authorization": f"Bearer {sess.access_token}",
                },
                timeout=self.timeout,
            )
            if r.status_code in (200, 204, 404):
                return True, "Đã xóa bản Save trên Cloud để giải phóng dung lượng!"
            return False, _format_http_error(r, "Xóa Save Cloud thất bại")
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi xóa Save Cloud: {exc}"

    def prune_old_devices(self, db: GameDatabase, max_keep: int = 5) -> int:
        devices = self.list_user_devices(db)
        if len(devices) <= max(1, int(max_keep)):
            return 0
        ok, _, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return 0
        pruned = 0
        for old in devices[max(1, int(max_keep)) :]:
            old_id = str(old.get("device_id") or "").strip()
            if not old_id:
                continue
            try:
                r = self._http_call(
                    "delete",
                    f"{self.url}/rest/v1/user_devices?user_id=eq.{sess.user_id}&device_id=eq.{quote(old_id, safe='')}",
                    headers=self._headers(access_token=sess.access_token),
                    timeout=min(self.timeout, 6.0),
                )
                if r.status_code in (200, 204):
                    pruned += 1
            except requests.RequestException:
                continue
        return pruned

    # ---------- Shared Devices & Artwork Catalog ----------
    def list_user_devices(self, db: GameDatabase) -> list[dict]:
        cfg_err = self._validate_config()
        if cfg_err:
            return []
        ok, _, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return []
        try:
            r = self._http_call(
                "get",
                f"{self.url}/rest/v1/user_devices?user_id=eq.{sess.user_id}&order=last_seen_at.desc&limit=6",
                headers=self._headers(access_token=sess.access_token),
                timeout=self.timeout,
            )
            if r.status_code != 200 or not r.text:
                return []
            rows = r.json()
            return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
        except requests.RequestException:
            return []

    def lookup_artwork_catalog(self, game_keys: list[str]) -> dict[str, dict]:
        cfg_err = self._validate_config()
        if cfg_err:
            return {}
        clean_keys = []
        seen: set[str] = set()
        for k in game_keys or []:
            ck = str(k or "").strip().lower()
            if ck and ck not in seen and _SAFE_CATALOG_KEY_RE.match(ck):
                clean_keys.append(ck)
                seen.add(ck)
        if not clean_keys:
            return {}
        result: dict[str, dict] = {}
        try:
            for i in range(0, len(clean_keys), 50):
                batch = clean_keys[i : i + 50]
                in_expr = ",".join(f'"{k}"' for k in batch)
                r = self._http_call(
                    "get",
                    f"{self.url}/rest/v1/game_artwork_catalog?game_key=in.({in_expr})&select=game_key,cover_url,hero_url,source",
                    headers=self._headers(),
                    timeout=min(self.timeout, 6.0),
                )
                if r.status_code != 200 or not r.text:
                    continue
                rows = r.json()
                for row in rows if isinstance(rows, list) else []:
                    if not isinstance(row, dict):
                        continue
                    gk = str(row.get("game_key") or "").strip().lower()
                    cov = str(row.get("cover_url") or "").strip()
                    hero = str(row.get("hero_url") or "").strip()
                    if gk and (cov.startswith("https://") or hero.startswith("https://")):
                        result[gk] = {
                            "cover_url": cov if cov.startswith("https://") else "",
                            "hero_url": hero if hero.startswith("https://") else "",
                            "source": str(row.get("source") or ""),
                        }
        except requests.RequestException:
            return result
        return result

    def contribute_artwork_catalog(
        self,
        db: GameDatabase,
        game: Game,
        cover_url: str,
        hero_url: str = "",
        source: str = "nexus",
    ) -> bool:
        cfg_err = self._validate_config()
        if cfg_err:
            return False
        cov = (cover_url or "").strip()
        hero = (hero_url or "").strip()
        if not (cov.startswith("https://") or hero.startswith("https://")):
            return False
        ok, _, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False
        body = {
            "game_key": compute_game_key(game),
            "title": (game.title or "")[:140],
            "platform": (game.platform or "pc").lower(),
            "cover_url": cov if cov.startswith("https://") else "",
            "hero_url": hero if hero.startswith("https://") else "",
            "source": (source or "nexus")[:40],
            "contributed_by": sess.user_id,
        }
        try:
            r = self._http_call(
                "post",
                f"{self.url}/rest/v1/game_artwork_catalog?on_conflict=game_key",
                headers=self._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "resolution=ignore-duplicates,return=minimal"},
                ),
                json=body,
                timeout=min(self.timeout, 6.0),
            )
            return r.status_code in (200, 201, 204)
        except requests.RequestException:
            return False

    # ---------- Full 2-Way Normalized Sync ----------
    def sync_library(self, db: GameDatabase, app_version: str = "", force: bool = True) -> tuple[bool, str, dict]:
        """Smart 2-way sync across profiles, folders, games, sessions, launchers, and devices."""
        stats: dict[str, Any] = {
            "pulled_folders": 0,
            "pulled_games": 0,
            "merged_games": 0,
            "pulled_sessions": 0,
            "pulled_launchers": 0,
            "pushed_folders": 0,
            "pushed_games": 0,
            "pushed_sessions": 0,
            "pushed_launchers": 0,
            "deleted_cloud": 0,
            "theme_synced": False,
            "skipped": False,
        }
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, stats
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, stats

        cur_hash = compute_library_fingerprint(db)
        prev_hash = str(db.get_setting("supabase_sync_hash", "") or "")
        if not force and prev_hash and cur_hash == prev_hash:
            stats["skipped"] = True
            return True, "Thư viện không có thay đổi mới.", stats

        uid = sess.user_id
        tok = sess.access_token
        req_timeout = max(self.timeout, 15.0)
        local_prof = load_profile_from_db(db)

        try:
            # --- 0. FLUSH pending deletions (tombstones) before pulling ---
            tombstones = _load_tombstones(db)
            tomb_changed = False
            delete_specs = (
                ("games", "user_games", "game_key"),
                ("folders", "user_folders", "name"),
                ("launchers", "user_launchers", "launcher_key"),
            )
            for bucket, tbl, col in delete_specs:
                remaining: list[str] = []
                for key_val in tombstones.get(bucket, []):
                    rd = self._http_call(
                        "delete",
                        f"{self.url}/rest/v1/{tbl}?user_id=eq.{uid}&{col}=eq.{quote(key_val, safe='')}",
                        headers=self._headers(access_token=tok),
                        timeout=req_timeout,
                    )
                    if rd.status_code in (200, 204):
                        stats["deleted_cloud"] += 1
                        tomb_changed = True
                    else:
                        remaining.append(key_val)
                tombstones[bucket] = remaining
            if tomb_changed:
                db.set_setting("cloud_tombstones", tombstones)

            # --- 1. PULL profile ---
            r_prof = self._http_call(
                "get",
                f"{self.url}/rest/v1/profiles?id=eq.{uid}&limit=1",
                headers=self._headers(access_token=tok),
                timeout=req_timeout,
            )
            if r_prof.status_code != 200:
                return False, _format_http_error(r_prof, "Tải hồ sơ thất bại"), stats
            prof_rows = r_prof.json() if r_prof.text else []
            if prof_rows and isinstance(prof_rows[0], dict):
                t_synced, _ = self._apply_cloud_profile_row(db, local_prof, prof_rows[0])
                if t_synced:
                    stats["theme_synced"] = True

            # --- 2. PULL & merge folders ---
            r_folders = self._http_call(
                "get",
                f"{self.url}/rest/v1/user_folders?user_id=eq.{uid}&order=sort_order.asc",
                headers=self._headers(access_token=tok),
                timeout=req_timeout,
            )
            if r_folders.status_code != 200:
                return False, f"Tải thư mục thất bại (HTTP {r_folders.status_code}): {_extract_error(r_folders)}", stats
            cloud_folders = r_folders.json() if r_folders.text else []
            for rf in cloud_folders if isinstance(cloud_folders, list) else []:
                if not isinstance(rf, dict):
                    continue
                fname = str(rf.get("name") or "").strip()
                if not fname or db.get_folder_by_name(fname):
                    continue
                db.add_folder(
                    GameFolder(
                        name=fname,
                        color=str(rf.get("color") or "#38BDF8"),
                        description=str(rf.get("description") or ""),
                        sort_order=int(rf.get("sort_order") or 0),
                    )
                )
                stats["pulled_folders"] += 1

            folder_id_by_name = {f.name.lower(): f.id for f in db.list_folders() if f.id is not None}

            def _ensure_folder_id(folder_name: str) -> Optional[int]:
                fn = (folder_name or "").strip()
                if not fn:
                    return None
                existing_id = folder_id_by_name.get(fn.lower())
                if existing_id is not None:
                    return existing_id
                created = db.add_folder(GameFolder(name=fn))
                if created.id is not None:
                    folder_id_by_name[fn.lower()] = created.id
                    stats["pulled_folders"] += 1
                return created.id

            # --- 3. PULL & merge games ---
            r_games = self._http_call(
                "get",
                f"{self.url}/rest/v1/user_games?user_id=eq.{uid}",
                headers=self._headers(access_token=tok),
                timeout=req_timeout,
            )
            if r_games.status_code != 200:
                return False, f"Tải danh sách game thất bại (HTTP {r_games.status_code}): {_extract_error(r_games)}", stats
            cloud_games = r_games.json() if r_games.text else []
            local_by_key: dict[str, Game] = {}
            for lg in db.list_games(include_hidden=True):
                gk = compute_game_key(lg)
                prev = local_by_key.get(gk)
                if prev is None or (lg.total_playtime_seconds, lg.play_count) > (
                    prev.total_playtime_seconds,
                    prev.play_count,
                ):
                    local_by_key[gk] = lg

            for rg in cloud_games if isinstance(cloud_games, list) else []:
                if not isinstance(rg, dict):
                    continue
                gkey = str(rg.get("game_key") or "").strip().lower()
                if not gkey:
                    gkey = compute_game_key_fields(
                        str(rg.get("platform") or "pc"),
                        str(rg.get("external_id") or ""),
                        str(rg.get("title") or ""),
                    )
                c_tags = [str(t).strip() for t in (rg.get("tags") or []) if str(t).strip()]
                c_folders = [str(fn).strip() for fn in (rg.get("folders") or []) if str(fn).strip()]
                c_playtime = max(0, int(rg.get("total_playtime_seconds") or 0))
                c_count = max(0, int(rg.get("play_count") or 0))
                c_last = _normalize_iso_sec(rg.get("last_played_at"))
                c_size = max(0, int(rg.get("install_size_bytes") or 0))
                c_rating = max(0, min(5, int(rg.get("rating") or 0)))
                c_fav = bool(rg.get("is_favorite", False))
                c_pin = bool(rg.get("is_pinned", False))
                c_notes = str(rg.get("notes") or "")
                c_status = str(rg.get("completion_status") or "none")
                raw_comp = rg.get("companion_apps")
                c_comp = [c for c in raw_comp if isinstance(c, dict) and c.get("path")] if isinstance(raw_comp, list) else []

                local_g = local_by_key.get(gkey)
                if local_g is not None and local_g.id is not None:
                    changed = False
                    if c_playtime > local_g.total_playtime_seconds:
                        local_g.total_playtime_seconds = c_playtime
                        changed = True
                    if c_count > local_g.play_count:
                        local_g.play_count = c_count
                        changed = True
                    l_last = _normalize_iso_sec(local_g.last_played_at)
                    if c_last and c_last > l_last:
                        local_g.last_played_at = c_last
                        changed = True
                    if c_size > local_g.install_size_bytes:
                        local_g.install_size_bytes = c_size
                        changed = True
                    if c_fav and not local_g.is_favorite:
                        local_g.is_favorite = True
                        changed = True
                    if c_pin and not local_g.is_pinned:
                        local_g.is_pinned = True
                        changed = True
                    if c_notes and not (local_g.notes or "").strip():
                        local_g.notes = c_notes
                        changed = True
                    if c_rating > 0 and local_g.rating == 0:
                        local_g.rating = c_rating
                        changed = True
                    if c_status not in ("", "none") and (local_g.completion_status or "none") in ("", "none"):
                        local_g.completion_status = c_status
                        changed = True
                    if c_comp and not local_g.companion_apps:
                        local_g.companion_apps = c_comp
                        changed = True
                    existing_tags_low = {t.lower() for t in local_g.tags}
                    for t in c_tags:
                        if t.lower() not in existing_tags_low:
                            local_g.tags.append(t)
                            existing_tags_low.add(t.lower())
                            changed = True
                    if changed:
                        db.update_game(local_g)
                        stats["merged_games"] += 1
                    for fn in c_folders:
                        fid = _ensure_folder_id(fn)
                        if fid is not None:
                            db.add_game_to_folder(local_g.id, fid)
                else:
                    new_game = Game(
                        title=str(rg.get("title") or "Game"),
                        platform=str(rg.get("platform") or "pc"),
                        external_id=str(rg.get("external_id") or ""),
                        launch_type=str(rg.get("launch_type") or "exe"),
                        executable_path=str(rg.get("executable_path") or ""),
                        launch_args=str(rg.get("launch_args") or ""),
                        install_dir=str(rg.get("install_dir") or ""),
                        tags=c_tags,
                        notes=c_notes,
                        rating=c_rating,
                        is_favorite=c_fav,
                        is_pinned=c_pin,
                        is_hidden=bool(rg.get("is_hidden", False)),
                        completion_status=c_status or "none",
                        cpu_priority=str(rg.get("cpu_priority") or "normal"),
                        companion_apps=c_comp,
                        play_count=c_count,
                        total_playtime_seconds=c_playtime,
                        last_played_at=c_last or None,
                        install_size_bytes=c_size,
                    )
                    saved = db.add_game(new_game)
                    local_by_key[gkey] = saved
                    stats["pulled_games"] += 1
                    if saved.id is not None:
                        for fn in c_folders:
                            fid = _ensure_folder_id(fn)
                            if fid is not None:
                                db.add_game_to_folder(saved.id, fid)

            # --- 4. PULL & merge play sessions ---
            r_sess = self._http_call(
                "get",
                f"{self.url}/rest/v1/user_play_sessions?user_id=eq.{uid}&order=started_at.desc&limit=500",
                headers=self._headers(access_token=tok),
                timeout=req_timeout,
            )
            if r_sess.status_code != 200:
                return False, f"Tải lịch sử chơi thất bại (HTTP {r_sess.status_code}): {_extract_error(r_sess)}", stats
            cloud_sessions = r_sess.json() if r_sess.text else []
            for rs in cloud_sessions if isinstance(cloud_sessions, list) else []:
                if not isinstance(rs, dict):
                    continue
                gkey = str(rs.get("game_key") or "").strip().lower()
                target_g = local_by_key.get(gkey)
                if target_g is None or target_g.id is None:
                    continue
                s_start = _normalize_iso_sec(rs.get("started_at"))
                s_end = _normalize_iso_sec(rs.get("ended_at")) or s_start
                s_dur = max(0, int(rs.get("duration_seconds") or 0))
                if s_start and db.import_play_session_if_missing(target_g.id, s_start, s_end, s_dur):
                    stats["pulled_sessions"] += 1

            # --- 5. PULL & merge launchers ---
            r_launchers = self._http_call(
                "get",
                f"{self.url}/rest/v1/user_launchers?user_id=eq.{uid}",
                headers=self._headers(access_token=tok),
                timeout=req_timeout,
            )
            if r_launchers.status_code != 200:
                return False, f"Tải danh sách launcher thất bại (HTTP {r_launchers.status_code}): {_extract_error(r_launchers)}", stats
            cloud_launchers = r_launchers.json() if r_launchers.text else []
            local_launchers_by_key: dict[str, GameLauncherApp] = {
                compute_launcher_key(l): l for l in db.list_launchers(pinned_only=False)
            }
            for rl in cloud_launchers if isinstance(cloud_launchers, list) else []:
                if not isinstance(rl, dict):
                    continue
                lkey = str(rl.get("launcher_key") or "").strip().lower()
                c_lcount = max(0, int(rl.get("launch_count") or 0))
                c_llast = _normalize_iso_sec(rl.get("last_launched_at"))
                local_l = local_launchers_by_key.get(lkey)
                if local_l is not None and local_l.id is not None:
                    changed_l = False
                    if c_lcount > local_l.launch_count:
                        local_l.launch_count = c_lcount
                        changed_l = True
                    if c_llast and c_llast > _normalize_iso_sec(local_l.last_launched_at):
                        local_l.last_launched_at = c_llast
                        changed_l = True
                    if changed_l:
                        db.update_launcher(local_l)
                else:
                    new_l = GameLauncherApp(
                        name=str(rl.get("name") or "Launcher"),
                        category=str(rl.get("category") or "store"),
                        launch_type=str(rl.get("launch_type") or "exe"),
                        executable_path=str(rl.get("executable_path") or ""),
                        launch_args=str(rl.get("launch_args") or ""),
                        accent_color=str(rl.get("accent_color") or "#38BDF8"),
                        is_pinned=bool(rl.get("is_pinned", True)),
                        launch_count=c_lcount,
                        last_launched_at=c_llast or None,
                    )
                    saved_l = db.add_launcher(new_l)
                    local_launchers_by_key[compute_launcher_key(saved_l)] = saved_l
                    stats["pulled_launchers"] += 1

            # --- 6. PUSH folders ---
            all_folders = db.list_folders()
            if all_folders:
                folder_payload = [
                    {
                        "user_id": uid,
                        "name": f.name,
                        "color": f.color or "#38BDF8",
                        "description": f.description or "",
                        "sort_order": int(f.sort_order or 0),
                    }
                    for f in all_folders
                ]
                rp_f = self._http_call(
                    "post",
                    f"{self.url}/rest/v1/user_folders?on_conflict=user_id,name",
                    headers=self._headers(
                        access_token=tok,
                        extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
                    ),
                    json=folder_payload,
                    timeout=req_timeout,
                )
                if rp_f.status_code not in (200, 201, 204):
                    return False, f"Đồng bộ thư mục thất bại (HTTP {rp_f.status_code}): {_extract_error(rp_f)}", stats
                stats["pushed_folders"] = len(folder_payload)

            # --- 7. PUSH games (deduplicated by game_key) ---
            folder_name_by_id = {f.id: f.name for f in all_folders if f.id is not None}
            folder_map = db.get_all_game_folder_map()
            game_folders_by_id: dict[int, list[str]] = {}
            for fid, gids in folder_map.items():
                fname = folder_name_by_id.get(fid)
                if not fname:
                    continue
                for gid in gids:
                    game_folders_by_id.setdefault(gid, []).append(fname)

            best_games_by_key: dict[str, Game] = {}
            for g in db.list_games(include_hidden=True):
                gk = compute_game_key(g)
                prev = best_games_by_key.get(gk)
                if prev is None or (g.total_playtime_seconds, g.play_count) > (
                    prev.total_playtime_seconds,
                    prev.play_count,
                ):
                    best_games_by_key[gk] = g

            total_playtime_all = 0
            if best_games_by_key:
                total_playtime_all = sum(max(0, int(g.total_playtime_seconds or 0)) for g in best_games_by_key.values())
                game_payload = [
                    {
                        "user_id": uid,
                        "game_key": gk,
                        "title": g.title,
                        "platform": g.platform or "pc",
                        "external_id": g.external_id or "",
                        "launch_type": g.launch_type or "exe",
                        "executable_path": g.executable_path or "",
                        "launch_args": g.launch_args or "",
                        "install_dir": g.install_dir or "",
                        "tags": list(g.tags or []),
                        "folders": sorted(game_folders_by_id.get(g.id, []), key=str.lower) if g.id is not None else [],
                        "notes": g.notes or "",
                        "rating": max(0, min(5, int(g.rating or 0))),
                        "is_favorite": bool(g.is_favorite),
                        "is_pinned": bool(g.is_pinned),
                        "is_hidden": bool(g.is_hidden),
                        "completion_status": g.completion_status or "none",
                        "cpu_priority": g.cpu_priority or "normal",
                        "play_count": max(0, int(g.play_count or 0)),
                        "total_playtime_seconds": max(0, int(g.total_playtime_seconds or 0)),
                        "last_played_at": _to_pg_timestamptz(g.last_played_at),
                        "install_size_bytes": max(0, int(g.install_size_bytes or 0)),
                        "companion_apps": list(g.companion_apps or []),
                    }
                    for gk, g in best_games_by_key.items()
                ]
                rp_g = self._http_call(
                    "post",
                    f"{self.url}/rest/v1/user_games?on_conflict=user_id,game_key",
                    headers=self._headers(
                        access_token=tok,
                        extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
                    ),
                    json=game_payload,
                    timeout=req_timeout,
                )
                if rp_g.status_code not in (200, 201, 204):
                    return False, f"Đồng bộ game thất bại (HTTP {rp_g.status_code}): {_extract_error(rp_g)}", stats
                stats["pushed_games"] = len(game_payload)

            # --- 8. PUSH play sessions ---
            device_name = platform.node() or "Windows PC"
            dedup_sessions: dict[tuple[str, str], dict[str, Any]] = {}
            for ps in db.list_all_play_sessions(limit=500):
                s_start = _to_pg_timestamptz(ps.get("started_at"))
                s_end = _to_pg_timestamptz(ps.get("ended_at")) or s_start
                if not s_start or not s_end:
                    continue
                gk = compute_game_key_fields(
                    str(ps.get("platform") or "pc"),
                    str(ps.get("external_id") or ""),
                    str(ps.get("title") or ""),
                )
                dedup_sessions[(gk, s_start)] = {
                    "user_id": uid,
                    "game_key": gk,
                    "game_title": str(ps.get("title") or ""),
                    "started_at": s_start,
                    "ended_at": s_end,
                    "duration_seconds": max(0, int(ps.get("duration_seconds") or 0)),
                    "device_name": device_name,
                }
            if dedup_sessions:
                sess_payload = list(dedup_sessions.values())
                rp_s = self._http_call(
                    "post",
                    f"{self.url}/rest/v1/user_play_sessions?on_conflict=user_id,game_key,started_at",
                    headers=self._headers(
                        access_token=tok,
                        extra={"Prefer": "resolution=ignore-duplicates,return=minimal"},
                    ),
                    json=sess_payload,
                    timeout=req_timeout,
                )
                if rp_s.status_code not in (200, 201, 204):
                    return False, f"Đồng bộ phiên chơi thất bại (HTTP {rp_s.status_code}): {_extract_error(rp_s)}", stats
                stats["pushed_sessions"] = len(sess_payload)

            # --- 9. PUSH launchers ---
            best_launchers: dict[str, GameLauncherApp] = {}
            for lapp in db.list_launchers(pinned_only=False):
                lk = compute_launcher_key(lapp)
                prev_l = best_launchers.get(lk)
                if prev_l is None or lapp.launch_count > prev_l.launch_count:
                    best_launchers[lk] = lapp
            if best_launchers:
                launcher_payload = [
                    {
                        "user_id": uid,
                        "launcher_key": lk,
                        "name": lapp.name,
                        "category": lapp.category or "store",
                        "launch_type": lapp.launch_type or "exe",
                        "executable_path": lapp.executable_path or "",
                        "launch_args": lapp.launch_args or "",
                        "accent_color": lapp.accent_color or "#38BDF8",
                        "is_pinned": bool(lapp.is_pinned),
                        "launch_count": max(0, int(lapp.launch_count or 0)),
                        "last_launched_at": _to_pg_timestamptz(lapp.last_launched_at),
                    }
                    for lk, lapp in best_launchers.items()
                ]
                rp_l = self._http_call(
                    "post",
                    f"{self.url}/rest/v1/user_launchers?on_conflict=user_id,launcher_key",
                    headers=self._headers(
                        access_token=tok,
                        extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
                    ),
                    json=launcher_payload,
                    timeout=req_timeout,
                )
                if rp_l.status_code not in (200, 201, 204):
                    return False, f"Đồng bộ launcher thất bại (HTTP {rp_l.status_code}): {_extract_error(rp_l)}", stats
                stats["pushed_launchers"] = len(launcher_payload)

            # --- 10. PUSH device registry heartbeat ---
            sync_ts = now_iso()
            device_payload = {
                "user_id": uid,
                "device_id": get_or_create_device_id(db),
                "device_name": device_name,
                "os_info": f"{platform.system()} {platform.release()}".strip(),
                "app_version": app_version or "",
                "games_count": len(best_games_by_key),
                "total_playtime_seconds": total_playtime_all,
                "last_seen_at": sync_ts,
            }
            self._http_call(
                "post",
                f"{self.url}/rest/v1/user_devices?on_conflict=user_id,device_id",
                headers=self._headers(
                    access_token=tok,
                    extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
                ),
                json=device_payload,
                timeout=req_timeout,
            )
            self.prune_old_devices(db, max_keep=5)

            # --- 11. PUSH profile ---
            rp_p = self._upsert_profile_row(
                access_token=tok,
                user_id=uid,
                display_name=local_prof.display_name or _fallback_display_name(sess.email),
                avatar_color=local_prof.avatar_color or "#38BDF8",
                avatar_path=local_prof.avatar_path,
                bio=local_prof.bio,
                theme_name=local_prof.theme_name,
                custom_theme_colors=local_prof.custom_theme_colors,
                preferences=local_prof.preferences,
                last_synced_at=sync_ts,
                avatar_frame=local_prof.avatar_frame,
                avatar_preset=local_prof.avatar_preset,
                presence_mode=local_prof.presence_mode,
                custom_status=local_prof.custom_status,
                show_playing_game=local_prof.show_playing_game,
                profile_updated_at=local_prof.profile_updated_at or sync_ts,
                friend_code=local_prof.friend_code or None,
            )
            if rp_p.status_code not in (200, 201, 204):
                return False, f"Cập nhật trạng thái hồ sơ thất bại (HTTP {rp_p.status_code}): {_extract_error(rp_p)}", stats

            # Auto-download remote avatar if missing locally
            local_av = str(db.get_setting("account_avatar_local", "") or "").strip()
            if local_prof.avatar_path and (not local_av or not Path(local_av).is_file()):
                self.download_avatar(db, local_prof.avatar_path)

            db.set_setting("supabase_last_sync", sync_ts)
            db.set_setting("supabase_sync_hash", compute_library_fingerprint(db))
            parts = [f"Đã đồng bộ {stats['pushed_games']} game"]
            if stats["pulled_games"] > 0:
                parts.append(f"nhận {stats['pulled_games']} game mới")
            if stats["pulled_folders"] > 0:
                parts.append(f"nhận {stats['pulled_folders']} thư mục mới")
            if stats["pulled_launchers"] > 0:
                parts.append(f"nhận {stats['pulled_launchers']} launcher mới")
            if stats["pulled_sessions"] > 0:
                parts.append(f"nhận {stats['pulled_sessions']} phiên chơi")
            if stats["deleted_cloud"] > 0:
                parts.append(f"dọn {stats['deleted_cloud']} mục đã xóa")
            return True, " • ".join(parts) + "!", stats
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đồng bộ tài khoản: {exc}", stats
