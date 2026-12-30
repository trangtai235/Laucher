import platform
import re
import time
from dataclasses import dataclass
from typing import Optional

import requests

from .database import GameDatabase
from .models import now_iso

SUPABASE_TABLE = "nexus_user_libraries"

SUPABASE_SCHEMA_SQL = """-- Nexus Game Launcher — Supabase Cloud Sync Schema
-- Run this once in Supabase Dashboard -> SQL Editor.

create table if not exists public.nexus_user_libraries (
  user_id uuid primary key references auth.users(id) on delete cascade,
  payload jsonb not null default '{}'::jsonb,
  games_count integer not null default 0,
  device_name text not null default '',
  app_version text not null default '',
  updated_at timestamptz not null default now(),
  created_at timestamptz not null default now()
);

-- Keep updated_at current (SECURITY INVOKER with empty search_path)
create or replace function public.set_nexus_library_updated_at()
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

drop trigger if exists trg_nexus_user_libraries_updated_at on public.nexus_user_libraries;
create trigger trg_nexus_user_libraries_updated_at
before update on public.nexus_user_libraries
for each row execute function public.set_nexus_library_updated_at();

-- Explicit least-privilege Data API grants
revoke all on table public.nexus_user_libraries from anon, public;
grant usage on schema public to authenticated;
grant select, insert, update, delete on table public.nexus_user_libraries to authenticated;

-- Strict Row Level Security (cached auth.uid() via SELECT)
alter table public.nexus_user_libraries enable row level security;
alter table public.nexus_user_libraries force row level security;

drop policy if exists "nexus_libraries_select_own" on public.nexus_user_libraries;
create policy "nexus_libraries_select_own"
on public.nexus_user_libraries
for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "nexus_libraries_insert_own" on public.nexus_user_libraries;
create policy "nexus_libraries_insert_own"
on public.nexus_user_libraries
for insert
to authenticated
with check ((select auth.uid()) = user_id);

drop policy if exists "nexus_libraries_update_own" on public.nexus_user_libraries;
create policy "nexus_libraries_update_own"
on public.nexus_user_libraries
for update
to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

drop policy if exists "nexus_libraries_delete_own" on public.nexus_user_libraries;
create policy "nexus_libraries_delete_own"
on public.nexus_user_libraries
for delete
to authenticated
using ((select auth.uid()) = user_id);
"""

_PROJECT_REF_RE = re.compile(r"https?://([a-z0-9-]+)\.supabase\.co", re.IGNORECASE)


def normalize_supabase_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    if clean and not clean.startswith(("http://", "https://")):
        clean = "https://" + clean
    return clean


def extract_project_ref(url: str) -> str:
    m = _PROJECT_REF_RE.match(normalize_supabase_url(url))
    return m.group(1) if m else ""


def get_sql_editor_url(url: str) -> str:
    ref = extract_project_ref(url)
    if ref:
        return f"https://supabase.com/dashboard/project/{ref}/sql/new"
    return "https://supabase.com/dashboard"


def _extract_error(resp: requests.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            return str(data.get("msg") or data.get("message") or data.get("error_description") or data.get("error") or resp.text)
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


def save_session_to_db(db: GameDatabase, session: Optional[SupabaseSession]) -> None:
    if session is None:
        db.set_setting("supabase_access_token", "")
        db.set_setting("supabase_refresh_token", "")
        db.set_setting("supabase_expires_at", 0)
        db.set_setting("supabase_user_id", "")
        db.set_setting("supabase_email", "")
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


class SupabaseSyncClient:
    """Zero-dependency Supabase Auth + PostgREST sync client (publishable key + user JWT + RLS)."""

    def __init__(self, url: str, publishable_key: str, timeout: float = 10.0):
        self.url = normalize_supabase_url(url)
        self.publishable_key = (publishable_key or "").strip()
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
            return "Chưa nhập Supabase Project URL."
        if not self.publishable_key:
            return "Chưa nhập Supabase Publishable Key (sb_publishable_...)."
        if self.publishable_key.startswith("sb_secret_"):
            return "Không dùng Secret Key trên app desktop! Hãy dùng Publishable Key (sb_publishable_...)."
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

    def test_connection(self, access_token: str = "") -> tuple[bool, str, dict]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, {"table_ready": False}
        try:
            r_auth = requests.get(
                f"{self.url}/auth/v1/settings",
                headers=self._headers(),
                timeout=self.timeout,
            )
            if r_auth.status_code != 200:
                return False, f"URL hoặc Publishable Key không hợp lệ (HTTP {r_auth.status_code}).", {"table_ready": False}

            r_rest = requests.get(
                f"{self.url}/rest/v1/{SUPABASE_TABLE}?select=user_id&limit=1",
                headers=self._headers(access_token=access_token),
                timeout=self.timeout,
            )
            body_low = (r_rest.text or "").lower()
            if r_rest.status_code == 404 or "pgrst205" in body_low or "could not find the table" in body_low:
                return (
                    True,
                    "Kết nối Supabase thành công! Bạn chỉ cần chạy SQL tạo bảng 'nexus_user_libraries' 1 lần trong SQL Editor.",
                    {"table_ready": False},
                )
            if r_rest.status_code in (200, 401, 403):
                return (
                    True,
                    "Kết nối Supabase thành công! Bảng đồng bộ đã sẵn sàng (RLS đã kích hoạt).",
                    {"table_ready": True},
                )
            return True, f"Đã kết nối Auth nhưng REST trả về HTTP {r_rest.status_code}.", {"table_ready": False}
        except requests.RequestException as exc:
            return False, f"Không thể kết nối tới Supabase: {exc}", {"table_ready": False}

    def sign_up(self, email: str, password: str) -> tuple[bool, str, Optional[SupabaseSession]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        email_clean = (email or "").strip()
        if not email_clean or not password:
            return False, "Vui lòng nhập đầy đủ Email và Mật khẩu.", None
        try:
            r = requests.post(
                f"{self.url}/auth/v1/signup",
                headers=self._headers(),
                json={"email": email_clean, "password": password},
                timeout=self.timeout,
            )
            if r.status_code not in (200, 201):
                return False, f"Đăng ký thất bại: {_extract_error(r)}", None
            data = r.json() if r.text else {}
            sess = self._parse_session(data)
            if sess is not None:
                return True, f"Đăng ký & đăng nhập thành công ({sess.email})!", sess
            return (
                True,
                "Đã gửi email xác nhận tài khoản! Hãy mở hộp thư bấm xác nhận rồi quay lại Đăng nhập "
                "(hoặc tắt 'Confirm email' trong Supabase Auth).",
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
                return False, f"Đăng nhập thất bại: {_extract_error(r)}", None
            sess = self._parse_session(r.json())
            if sess is None:
                return False, "Phản hồi đăng nhập thiếu token.", None
            return True, f"Đã đăng nhập: {sess.email}", sess
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đăng nhập: {exc}", None

    def refresh_session(self, refresh_token: str) -> tuple[bool, str, Optional[SupabaseSession]]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, None
        if not refresh_token:
            return False, "Thiếu refresh token — vui lòng đăng nhập lại.", None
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
            return False, "Bạn chưa đăng nhập tài khoản Supabase.", None
        if sess.access_token and sess.expires_at > int(time.time()) + 60:
            return True, "", sess
        if not sess.refresh_token:
            return False, "Phiên đăng nhập đã hết hạn — vui lòng đăng nhập lại.", None
        ok, msg, refreshed = self.refresh_session(sess.refresh_token)
        if not ok or refreshed is None:
            return False, msg, None
        save_session_to_db(db, refreshed)
        return True, "", refreshed

    def push_library(self, db: GameDatabase, app_version: str = "") -> tuple[bool, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        payload = db.export_payload_dict()
        games_count = len(payload.get("games", []))
        body = {
            "user_id": sess.user_id,
            "payload": payload,
            "games_count": games_count,
            "device_name": platform.node() or "Windows PC",
            "app_version": app_version or "",
        }
        try:
            r = requests.post(
                f"{self.url}/rest/v1/{SUPABASE_TABLE}?on_conflict=user_id",
                headers=self._headers(
                    access_token=sess.access_token,
                    extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
                ),
                json=body,
                timeout=max(self.timeout, 15.0),
            )
            if r.status_code in (200, 201, 204):
                db.set_setting("supabase_last_sync", now_iso())
                return True, f"Đã đẩy {games_count} game lên Supabase thành công!"
            err_low = (r.text or "").lower()
            if r.status_code == 404 or "pgrst205" in err_low:
                return False, "Chưa có bảng 'nexus_user_libraries' trên Supabase. Hãy bấm 'Sao chép SQL tạo bảng' và chạy 1 lần trong SQL Editor."
            return False, f"Đẩy dữ liệu thất bại (HTTP {r.status_code}): {_extract_error(r)}"
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đẩy lên Supabase: {exc}"

    def pull_library(self, db: GameDatabase) -> tuple[bool, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg
        try:
            r = requests.get(
                f"{self.url}/rest/v1/{SUPABASE_TABLE}?user_id=eq.{sess.user_id}&select=payload,updated_at,device_name,games_count&limit=1",
                headers=self._headers(access_token=sess.access_token),
                timeout=max(self.timeout, 15.0),
            )
            if r.status_code != 200:
                err_low = (r.text or "").lower()
                if r.status_code == 404 or "pgrst205" in err_low:
                    return False, "Chưa có bảng 'nexus_user_libraries' trên Supabase. Hãy chạy SQL tạo bảng 1 lần trong SQL Editor."
                return False, f"Tải dữ liệu thất bại (HTTP {r.status_code}): {_extract_error(r)}"
            rows = r.json()
            if not rows:
                return True, "Tài khoản chưa có bản sao lưu nào trên Supabase. Hãy bấm 'Đẩy lên Supabase' trước!"
            payload = rows[0].get("payload")
            if not isinstance(payload, dict):
                return False, "Dữ liệu trên Supabase không đúng định dạng."
            imported, skipped = db.import_payload_dict(payload)
            db.set_setting("supabase_last_sync", now_iso())
            return True, f"Đã tải & đồng bộ {imported} game mới từ Supabase (bỏ qua {skipped} mục trùng)."
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải từ Supabase: {exc}"
