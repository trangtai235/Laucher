import platform
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import requests

from .config import SUPABASE_DEFAULT_PUBLISHABLE_KEY, SUPABASE_DEFAULT_URL
from .database import GameDatabase
from .models import Game, GameFolder, now_iso
from .utils import normalize_search_text

SUPABASE_TABLES = ("profiles", "user_folders", "user_games", "user_play_sessions")

SUPABASE_SCHEMA_SQL = """-- Nexus Game Launcher v0.2.0 — Normalized Backend Schema
-- Tables: profiles, user_folders, user_games, user_play_sessions

create or replace function public.set_nexus_updated_at()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  new.updated_at = pg_catalog.now();
  return new;
end;
$$;

create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  display_name text not null default '',
  avatar_color text not null default '#38BDF8',
  bio text not null default '',
  theme_name text not null default 'cyber_nebula',
  custom_theme_colors jsonb not null default '{}'::jsonb,
  preferences jsonb not null default '{}'::jsonb,
  last_synced_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.user_folders (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null,
  color text not null default '#38BDF8',
  description text not null default '',
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, name)
);

create table if not exists public.user_games (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  game_key text not null,
  title text not null,
  platform text not null default 'pc',
  external_id text not null default '',
  launch_type text not null default 'exe',
  executable_path text not null default '',
  launch_args text not null default '',
  install_dir text not null default '',
  tags text[] not null default '{}'::text[],
  folders text[] not null default '{}'::text[],
  notes text not null default '',
  rating smallint not null default 0 check (rating >= 0 and rating <= 5),
  is_favorite boolean not null default false,
  is_pinned boolean not null default false,
  is_hidden boolean not null default false,
  completion_status text not null default 'none',
  cpu_priority text not null default 'normal',
  play_count integer not null default 0 check (play_count >= 0),
  total_playtime_seconds bigint not null default 0 check (total_playtime_seconds >= 0),
  last_played_at timestamptz,
  install_size_bytes bigint not null default 0 check (install_size_bytes >= 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, game_key)
);

create table if not exists public.user_play_sessions (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  game_key text not null,
  game_title text not null default '',
  started_at timestamptz not null,
  ended_at timestamptz not null,
  duration_seconds integer not null default 0 check (duration_seconds >= 0),
  device_name text not null default '',
  created_at timestamptz not null default now(),
  unique (user_id, game_key, started_at)
);

-- Updated-at triggers
drop trigger if exists trg_profiles_updated_at on public.profiles;
create trigger trg_profiles_updated_at
before update on public.profiles
for each row execute function public.set_nexus_updated_at();

drop trigger if exists trg_user_folders_updated_at on public.user_folders;
create trigger trg_user_folders_updated_at
before update on public.user_folders
for each row execute function public.set_nexus_updated_at();

drop trigger if exists trg_user_games_updated_at on public.user_games;
create trigger trg_user_games_updated_at
before update on public.user_games
for each row execute function public.set_nexus_updated_at();

-- Indexes for RLS and query performance
create index if not exists idx_user_folders_user_id on public.user_folders (user_id);
create index if not exists idx_user_games_user_id on public.user_games (user_id);
create index if not exists idx_user_play_sessions_user_started on public.user_play_sessions (user_id, started_at desc);

-- Explicit least-privilege Data API grants
revoke all on table public.profiles, public.user_folders, public.user_games, public.user_play_sessions from anon, public;
grant usage on schema public to authenticated;
grant select, insert, update, delete on table public.profiles, public.user_folders, public.user_games, public.user_play_sessions to authenticated;
grant usage, select on all sequences in schema public to authenticated;

-- Strict Row Level Security (cached auth.uid() via SELECT)
alter table public.profiles enable row level security;
alter table public.profiles force row level security;

alter table public.user_folders enable row level security;
alter table public.user_folders force row level security;

alter table public.user_games enable row level security;
alter table public.user_games force row level security;

alter table public.user_play_sessions enable row level security;
alter table public.user_play_sessions force row level security;

-- Policies: public.profiles
drop policy if exists "profiles_select_own" on public.profiles;
create policy "profiles_select_own"
on public.profiles
for select
to authenticated
using ((select auth.uid()) = id);

drop policy if exists "profiles_insert_own" on public.profiles;
create policy "profiles_insert_own"
on public.profiles
for insert
to authenticated
with check ((select auth.uid()) = id);

drop policy if exists "profiles_update_own" on public.profiles;
create policy "profiles_update_own"
on public.profiles
for update
to authenticated
using ((select auth.uid()) = id)
with check ((select auth.uid()) = id);

drop policy if exists "profiles_delete_own" on public.profiles;
create policy "profiles_delete_own"
on public.profiles
for delete
to authenticated
using ((select auth.uid()) = id);

-- Policies: public.user_folders
drop policy if exists "user_folders_select_own" on public.user_folders;
create policy "user_folders_select_own"
on public.user_folders
for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "user_folders_insert_own" on public.user_folders;
create policy "user_folders_insert_own"
on public.user_folders
for insert
to authenticated
with check ((select auth.uid()) = user_id);

drop policy if exists "user_folders_update_own" on public.user_folders;
create policy "user_folders_update_own"
on public.user_folders
for update
to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

drop policy if exists "user_folders_delete_own" on public.user_folders;
create policy "user_folders_delete_own"
on public.user_folders
for delete
to authenticated
using ((select auth.uid()) = user_id);

-- Policies: public.user_games
drop policy if exists "user_games_select_own" on public.user_games;
create policy "user_games_select_own"
on public.user_games
for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "user_games_insert_own" on public.user_games;
create policy "user_games_insert_own"
on public.user_games
for insert
to authenticated
with check ((select auth.uid()) = user_id);

drop policy if exists "user_games_update_own" on public.user_games;
create policy "user_games_update_own"
on public.user_games
for update
to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

drop policy if exists "user_games_delete_own" on public.user_games;
create policy "user_games_delete_own"
on public.user_games
for delete
to authenticated
using ((select auth.uid()) = user_id);

-- Policies: public.user_play_sessions
drop policy if exists "user_play_sessions_select_own" on public.user_play_sessions;
create policy "user_play_sessions_select_own"
on public.user_play_sessions
for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "user_play_sessions_insert_own" on public.user_play_sessions;
create policy "user_play_sessions_insert_own"
on public.user_play_sessions
for insert
to authenticated
with check ((select auth.uid()) = user_id);

drop policy if exists "user_play_sessions_update_own" on public.user_play_sessions;
create policy "user_play_sessions_update_own"
on public.user_play_sessions
for update
to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

drop policy if exists "user_play_sessions_delete_own" on public.user_play_sessions;
create policy "user_play_sessions_delete_own"
on public.user_play_sessions
for delete
to authenticated
using ((select auth.uid()) = user_id);
"""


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
    return msg or "Đã xảy ra lỗi không xác định. Vui lòng thử lại."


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


@dataclass
class UserProfile:
    user_id: str = ""
    email: str = ""
    display_name: str = ""
    avatar_color: str = "#38BDF8"
    bio: str = ""
    theme_name: str = "cyber_nebula"
    custom_theme_colors: dict[str, Any] = field(default_factory=dict)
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
        db.set_setting("account_display_name", "")
        db.set_setting("account_bio", "")
        db.set_setting("supabase_last_sync", "")
        return
    db.set_setting("supabase_access_token", session.access_token or "")
    db.set_setting("supabase_refresh_token", session.refresh_token or "")
    db.set_setting("supabase_expires_at", int(session.expires_at or 0))
    db.set_setting("supabase_user_id", session.user_id or "")
    db.set_setting("supabase_email", session.email or "")


def load_session_from_db(db: GameDatabase) -> Optional[SupabaseSession]:
    access = str(db.get_setting("supabase_access_token", "") or "").strip()
    refresh = str(db.get_setting("supabase_refresh_token", "") or "").strip()
    uid = str(db.get_setting("supabase_user_id", "") or "").strip()
    email = str(db.get_setting("supabase_email", "") or "").strip()
    expires = int(db.get_setting("supabase_expires_at", 0) or 0)
    if not (access or refresh) or not uid:
        return None
    return SupabaseSession(
        access_token=access,
        refresh_token=refresh,
        expires_at=expires,
        user_id=uid,
        email=email,
    )


def save_profile_to_db(db: GameDatabase, profile: UserProfile) -> None:
    if profile.display_name is not None:
        db.set_setting("account_display_name", str(profile.display_name).strip())
    if profile.avatar_color:
        db.set_setting("account_avatar_color", str(profile.avatar_color).strip())
    if profile.bio is not None:
        db.set_setting("account_bio", str(profile.bio).strip())
    if profile.last_synced_at:
        db.set_setting("supabase_last_sync", str(profile.last_synced_at).strip())


def load_profile_from_db(db: GameDatabase) -> UserProfile:
    sess = load_session_from_db(db)
    email = sess.email if sess else str(db.get_setting("supabase_email", "") or "").strip()
    uid = sess.user_id if sess else ""
    disp = str(db.get_setting("account_display_name", "") or "").strip()
    if not disp and email:
        disp = _fallback_display_name(email)
    color = str(db.get_setting("account_avatar_color", "#38BDF8") or "#38BDF8").strip()
    bio = str(db.get_setting("account_bio", "") or "").strip()
    theme_name = str(db.get_setting("theme_name", "cyber_nebula") or "cyber_nebula").strip()
    raw_custom = db.get_setting("custom_theme_colors", {})
    custom_cols = dict(raw_custom) if isinstance(raw_custom, dict) else {}
    last_sync = str(db.get_setting("supabase_last_sync", "") or "").strip()
    return UserProfile(
        user_id=uid,
        email=email,
        display_name=disp,
        avatar_color=color or "#38BDF8",
        bio=bio,
        theme_name=theme_name,
        custom_theme_colors=custom_cols,
        last_synced_at=last_sync,
    )


class SupabaseSyncClient:
    """Managed Nexus Account & Normalized 2-Way Sync client (publishable key + user JWT + RLS)."""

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
        return SupabaseSession(
            access_token=access,
            refresh_token=refresh,
            expires_at=expires_at,
            user_id=uid,
            email=email,
        )

    def _upsert_profile_row(
        self,
        access_token: str,
        user_id: str,
        display_name: str,
        avatar_color: str = "#38BDF8",
        bio: str = "",
        theme_name: str = "cyber_nebula",
        custom_theme_colors: Optional[dict[str, Any]] = None,
        last_synced_at: Optional[str] = None,
    ) -> requests.Response:
        body: dict[str, Any] = {
            "id": user_id,
            "display_name": (display_name or "").strip(),
            "avatar_color": (avatar_color or "#38BDF8").strip(),
            "bio": (bio or "").strip(),
            "theme_name": (theme_name or "cyber_nebula").strip(),
            "custom_theme_colors": custom_theme_colors if isinstance(custom_theme_colors, dict) else {},
        }
        if last_synced_at is not None:
            body["last_synced_at"] = _to_pg_timestamptz(last_synced_at)
        return requests.post(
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
            r_auth = requests.get(
                f"{self.url}/auth/v1/settings",
                headers=self._headers(),
                timeout=self.timeout,
            )
            if r_auth.status_code != 200:
                return False, f"Không kết nối được máy chủ xác thực (HTTP {r_auth.status_code}).", {"tables_ready": False}

            r_rest = requests.get(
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
            r = requests.post(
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
            r = requests.post(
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

    def send_password_reset(self, email: str) -> tuple[bool, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err
        email_clean = (email or "").strip()
        if not email_clean:
            return False, "Vui lòng nhập địa chỉ Email để đặt lại mật khẩu."
        try:
            r = requests.post(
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
            r = requests.put(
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
            r = requests.post(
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
            r = requests.post(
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

    def fetch_profile(self, db: GameDatabase) -> tuple[bool, str, Optional[UserProfile]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, None
        local_prof = load_profile_from_db(db)
        try:
            r = requests.get(
                f"{self.url}/rest/v1/profiles?id=eq.{sess.user_id}&limit=1",
                headers=self._headers(access_token=sess.access_token),
                timeout=self.timeout,
            )
            if r.status_code != 200:
                return False, f"Không tải được hồ sơ (HTTP {r.status_code}): {_extract_error(r)}", None
            rows = r.json() if r.text else []
            if rows and isinstance(rows[0], dict):
                row = rows[0]
                prof = UserProfile(
                    user_id=sess.user_id,
                    email=sess.email,
                    display_name=str(row.get("display_name") or "").strip() or local_prof.display_name,
                    avatar_color=str(row.get("avatar_color") or "").strip() or local_prof.avatar_color,
                    bio=str(row.get("bio") or "").strip(),
                    theme_name=str(row.get("theme_name") or local_prof.theme_name),
                    custom_theme_colors=(
                        dict(row.get("custom_theme_colors"))
                        if isinstance(row.get("custom_theme_colors"), dict)
                        else {}
                    ),
                    last_synced_at=str(row.get("last_synced_at") or "").strip(),
                )
            else:
                prof = UserProfile(
                    user_id=sess.user_id,
                    email=sess.email,
                    display_name=local_prof.display_name or _fallback_display_name(sess.email),
                    avatar_color=local_prof.avatar_color or "#38BDF8",
                    bio=local_prof.bio,
                    theme_name=local_prof.theme_name,
                    custom_theme_colors=local_prof.custom_theme_colors,
                    last_synced_at=local_prof.last_synced_at,
                )
                self._upsert_profile_row(
                    access_token=sess.access_token,
                    user_id=sess.user_id,
                    display_name=prof.display_name,
                    avatar_color=prof.avatar_color,
                    bio=prof.bio,
                    theme_name=prof.theme_name,
                    custom_theme_colors=prof.custom_theme_colors,
                )
            save_profile_to_db(db, prof)
            return True, "Đã tải hồ sơ tài khoản.", prof
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải hồ sơ: {exc}", None

    def update_profile(
        self, db: GameDatabase, display_name: str, avatar_color: str, bio: str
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
        try:
            r = self._upsert_profile_row(
                access_token=sess.access_token,
                user_id=sess.user_id,
                display_name=disp,
                avatar_color=color,
                bio=bio_clean,
                theme_name=local_prof.theme_name,
                custom_theme_colors=local_prof.custom_theme_colors,
            )
            if r.status_code not in (200, 201, 204):
                return False, f"Lưu hồ sơ thất bại (HTTP {r.status_code}): {_extract_error(r)}", None
            prof = UserProfile(
                user_id=sess.user_id,
                email=sess.email,
                display_name=disp,
                avatar_color=color,
                bio=bio_clean,
                theme_name=local_prof.theme_name,
                custom_theme_colors=local_prof.custom_theme_colors,
                last_synced_at=local_prof.last_synced_at,
            )
            save_profile_to_db(db, prof)
            return True, "Đã lưu hồ sơ game thủ!", prof
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi lưu hồ sơ: {exc}", None

    def sync_library(self, db: GameDatabase, app_version: str = "") -> tuple[bool, str, dict]:
        """Smart 2-way normalized sync across profiles, user_folders, user_games, and user_play_sessions."""
        stats = {
            "pulled_folders": 0,
            "pulled_games": 0,
            "merged_games": 0,
            "pulled_sessions": 0,
            "pushed_folders": 0,
            "pushed_games": 0,
            "pushed_sessions": 0,
        }
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, stats
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, stats

        uid = sess.user_id
        tok = sess.access_token
        req_timeout = max(self.timeout, 15.0)
        local_prof = load_profile_from_db(db)

        try:
            # --- 1. PULL profile ---
            r_prof = requests.get(
                f"{self.url}/rest/v1/profiles?id=eq.{uid}&limit=1",
                headers=self._headers(access_token=tok),
                timeout=req_timeout,
            )
            if r_prof.status_code != 200:
                return False, f"Tải hồ sơ thất bại (HTTP {r_prof.status_code}): {_extract_error(r_prof)}", stats
            prof_rows = r_prof.json() if r_prof.text else []
            if prof_rows and isinstance(prof_rows[0], dict):
                pr = prof_rows[0]
                c_name = str(pr.get("display_name") or "").strip()
                c_color = str(pr.get("avatar_color") or "").strip()
                c_bio = str(pr.get("bio") or "").strip()
                if c_name:
                    local_prof.display_name = c_name
                if c_color:
                    local_prof.avatar_color = c_color
                if c_bio and not local_prof.bio:
                    local_prof.bio = c_bio
                save_profile_to_db(db, local_prof)

            # --- 2. PULL & merge folders ---
            r_folders = requests.get(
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
            r_games = requests.get(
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
            r_sess = requests.get(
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

            # --- 5. PUSH folders ---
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
                rp_f = requests.post(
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

            # --- 6. PUSH games (deduplicated by game_key) ---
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

            if best_games_by_key:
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
                    }
                    for gk, g in best_games_by_key.items()
                ]
                rp_g = requests.post(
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

            # --- 7. PUSH play sessions (deduplicated by game_key, started_at) ---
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
                rp_s = requests.post(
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

            # --- 8. PUSH profile ---
            sync_ts = now_iso()
            rp_p = self._upsert_profile_row(
                access_token=tok,
                user_id=uid,
                display_name=local_prof.display_name or _fallback_display_name(sess.email),
                avatar_color=local_prof.avatar_color or "#38BDF8",
                bio=local_prof.bio,
                theme_name=local_prof.theme_name,
                custom_theme_colors=local_prof.custom_theme_colors,
                last_synced_at=sync_ts,
            )
            if rp_p.status_code not in (200, 201, 204):
                return False, f"Cập nhật trạng thái hồ sơ thất bại (HTTP {rp_p.status_code}): {_extract_error(rp_p)}", stats

            db.set_setting("supabase_last_sync", sync_ts)
            parts = [f"Đã đồng bộ {stats['pushed_games']} game"]
            if stats["pulled_games"] > 0:
                parts.append(f"nhận {stats['pulled_games']} game mới")
            if stats["pulled_folders"] > 0:
                parts.append(f"nhận {stats['pulled_folders']} thư mục mới")
            if stats["pulled_sessions"] > 0:
                parts.append(f"nhận {stats['pulled_sessions']} phiên chơi")
            return True, " • ".join(parts) + "!", stats
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đồng bộ tài khoản: {exc}", stats
