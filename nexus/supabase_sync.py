import hashlib
import json
import platform
import re
import time
import uuid
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

import requests
from PIL import Image

from .config import AVATARS_DIR, SUPABASE_DEFAULT_PUBLISHABLE_KEY, SUPABASE_DEFAULT_URL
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
)

AVATAR_BUCKET = "nexus-media"
SAVES_BUCKET = "nexus-saves"
MAX_CLOUD_SAVE_BYTES = 10 * 1024 * 1024

SUPABASE_SCHEMA_SQL = """-- Nexus Game Launcher v0.3.0 — Full Ecosystem Backend Schema
-- Tables: profiles, user_folders, user_games, user_play_sessions,
--         user_launchers, user_devices, game_artwork_catalog
-- Storage: nexus-media (avatars <= 512 KB), nexus-saves (save ZIPs <= 10 MB)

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
  avatar_path text not null default '',
  bio text not null default '',
  theme_name text not null default 'cyber_nebula',
  custom_theme_colors jsonb not null default '{}'::jsonb,
  preferences jsonb not null default '{}'::jsonb,
  last_synced_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.profiles add column if not exists avatar_path text not null default '';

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

create table if not exists public.user_launchers (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  launcher_key text not null,
  name text not null,
  category text not null default 'store',
  launch_type text not null default 'exe',
  executable_path text not null default '',
  launch_args text not null default '',
  accent_color text not null default '#38BDF8',
  is_pinned boolean not null default true,
  launch_count integer not null default 0 check (launch_count >= 0),
  last_launched_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, launcher_key)
);

create table if not exists public.user_devices (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  device_id text not null,
  device_name text not null default '',
  os_info text not null default '',
  app_version text not null default '',
  games_count integer not null default 0 check (games_count >= 0),
  total_playtime_seconds bigint not null default 0 check (total_playtime_seconds >= 0),
  last_seen_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, device_id)
);

create table if not exists public.game_artwork_catalog (
  game_key text primary key,
  title text not null default '',
  platform text not null default 'pc',
  cover_url text not null default '' check (cover_url = '' or cover_url ~ '^https://'),
  hero_url text not null default '' check (hero_url = '' or hero_url ~ '^https://'),
  source text not null default '',
  contributed_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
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

drop trigger if exists trg_user_launchers_updated_at on public.user_launchers;
create trigger trg_user_launchers_updated_at
before update on public.user_launchers
for each row execute function public.set_nexus_updated_at();

drop trigger if exists trg_user_devices_updated_at on public.user_devices;
create trigger trg_user_devices_updated_at
before update on public.user_devices
for each row execute function public.set_nexus_updated_at();

drop trigger if exists trg_game_artwork_catalog_updated_at on public.game_artwork_catalog;
create trigger trg_game_artwork_catalog_updated_at
before update on public.game_artwork_catalog
for each row execute function public.set_nexus_updated_at();

-- Indexes for RLS and query performance
create index if not exists idx_user_folders_user_id on public.user_folders (user_id);
create index if not exists idx_user_games_user_id on public.user_games (user_id);
create index if not exists idx_user_play_sessions_user_started on public.user_play_sessions (user_id, started_at desc);
create index if not exists idx_user_launchers_user_id on public.user_launchers (user_id);
create index if not exists idx_user_devices_user_seen on public.user_devices (user_id, last_seen_at desc);
create index if not exists idx_game_artwork_catalog_contributor on public.game_artwork_catalog (contributed_by);

-- Explicit least-privilege Data API grants
revoke all on table public.profiles, public.user_folders, public.user_games, public.user_play_sessions, public.user_launchers, public.user_devices, public.game_artwork_catalog from anon, public;
grant usage on schema public to anon, authenticated;
grant select on table public.game_artwork_catalog to anon;
grant select, insert, update, delete on table public.profiles, public.user_folders, public.user_games, public.user_play_sessions, public.user_launchers, public.user_devices, public.game_artwork_catalog to authenticated;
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

alter table public.user_launchers enable row level security;
alter table public.user_launchers force row level security;

alter table public.user_devices enable row level security;
alter table public.user_devices force row level security;

alter table public.game_artwork_catalog enable row level security;
alter table public.game_artwork_catalog force row level security;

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

-- Policies: public.user_launchers
drop policy if exists "user_launchers_select_own" on public.user_launchers;
create policy "user_launchers_select_own"
on public.user_launchers
for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "user_launchers_insert_own" on public.user_launchers;
create policy "user_launchers_insert_own"
on public.user_launchers
for insert
to authenticated
with check ((select auth.uid()) = user_id);

drop policy if exists "user_launchers_update_own" on public.user_launchers;
create policy "user_launchers_update_own"
on public.user_launchers
for update
to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

drop policy if exists "user_launchers_delete_own" on public.user_launchers;
create policy "user_launchers_delete_own"
on public.user_launchers
for delete
to authenticated
using ((select auth.uid()) = user_id);

-- Policies: public.user_devices
drop policy if exists "user_devices_select_own" on public.user_devices;
create policy "user_devices_select_own"
on public.user_devices
for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "user_devices_insert_own" on public.user_devices;
create policy "user_devices_insert_own"
on public.user_devices
for insert
to authenticated
with check ((select auth.uid()) = user_id);

drop policy if exists "user_devices_update_own" on public.user_devices;
create policy "user_devices_update_own"
on public.user_devices
for update
to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

drop policy if exists "user_devices_delete_own" on public.user_devices;
create policy "user_devices_delete_own"
on public.user_devices
for delete
to authenticated
using ((select auth.uid()) = user_id);

-- Policies: public.game_artwork_catalog
drop policy if exists "game_artwork_catalog_select_all" on public.game_artwork_catalog;
create policy "game_artwork_catalog_select_all"
on public.game_artwork_catalog
for select
to anon, authenticated
using (true);

drop policy if exists "game_artwork_catalog_insert_own" on public.game_artwork_catalog;
create policy "game_artwork_catalog_insert_own"
on public.game_artwork_catalog
for insert
to authenticated
with check ((select auth.uid()) = contributed_by);

drop policy if exists "game_artwork_catalog_update_own" on public.game_artwork_catalog;
create policy "game_artwork_catalog_update_own"
on public.game_artwork_catalog
for update
to authenticated
using ((select auth.uid()) = contributed_by)
with check ((select auth.uid()) = contributed_by);

drop policy if exists "game_artwork_catalog_delete_own" on public.game_artwork_catalog;
create policy "game_artwork_catalog_delete_own"
on public.game_artwork_catalog
for delete
to authenticated
using ((select auth.uid()) = contributed_by);

-- Private Storage buckets
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values
  ('nexus-media', 'nexus-media', false, 524288, array['image/jpeg', 'image/png', 'image/webp']),
  ('nexus-saves', 'nexus-saves', false, 10485760, array['application/zip', 'application/octet-stream'])
on conflict (id) do update set
  public = excluded.public,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

-- Storage RLS: nexus-media (per-user folder)
drop policy if exists "nexus_media_select_own" on storage.objects;
create policy "nexus_media_select_own"
on storage.objects
for select
to authenticated
using (
  bucket_id = 'nexus-media'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
);

drop policy if exists "nexus_media_insert_own" on storage.objects;
create policy "nexus_media_insert_own"
on storage.objects
for insert
to authenticated
with check (
  bucket_id = 'nexus-media'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
);

drop policy if exists "nexus_media_update_own" on storage.objects;
create policy "nexus_media_update_own"
on storage.objects
for update
to authenticated
using (
  bucket_id = 'nexus-media'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
)
with check (
  bucket_id = 'nexus-media'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
);

drop policy if exists "nexus_media_delete_own" on storage.objects;
create policy "nexus_media_delete_own"
on storage.objects
for delete
to authenticated
using (
  bucket_id = 'nexus-media'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
);

-- Storage RLS: nexus-saves (per-user folder)
drop policy if exists "nexus_saves_select_own" on storage.objects;
create policy "nexus_saves_select_own"
on storage.objects
for select
to authenticated
using (
  bucket_id = 'nexus-saves'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
);

drop policy if exists "nexus_saves_insert_own" on storage.objects;
create policy "nexus_saves_insert_own"
on storage.objects
for insert
to authenticated
with check (
  bucket_id = 'nexus-saves'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
);

drop policy if exists "nexus_saves_update_own" on storage.objects;
create policy "nexus_saves_update_own"
on storage.objects
for update
to authenticated
using (
  bucket_id = 'nexus-saves'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
)
with check (
  bucket_id = 'nexus-saves'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
);

drop policy if exists "nexus_saves_delete_own" on storage.objects;
create policy "nexus_saves_delete_own"
on storage.objects
for delete
to authenticated
using (
  bucket_id = 'nexus-saves'
  and (storage.foldername(name))[1] = (select auth.uid()::text)
);
"""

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
    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        cropped = rgb.crop((left, top, left + side, top + side))
        if cropped.width != size or cropped.height != size:
            cropped = cropped.resize((size, size), Image.Resampling.LANCZOS)
        buf = BytesIO()
        cropped.save(buf, format="JPEG", quality=84, optimize=True)
        return buf.getvalue()


def compute_library_fingerprint(db: GameDatabase) -> str:
    """Fast SHA-256 fingerprint of syncable local library + profile state."""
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
        str(db.get_setting("account_bio", "") or ""),
        str(db.get_setting("theme_name", "cyber_nebula") or ""),
        db.get_setting("custom_theme_colors", {}) or {},
        {k: db.get_setting(k) for k in _PREF_SYNC_KEYS},
    )
    blob = json.dumps(
        {"g": games, "f": folders, "l": launchers, "s": sess_sig, "p": profile_sig},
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
    avatar_path: str = ""
    bio: str = ""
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
        db.set_setting("account_display_name", "")
        db.set_setting("account_avatar_path", "")
        db.set_setting("account_avatar_local", "")
        db.set_setting("account_bio", "")
        db.set_setting("supabase_last_sync", "")
        db.set_setting("supabase_sync_hash", "")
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
    if profile.avatar_path is not None:
        db.set_setting("account_avatar_path", str(profile.avatar_path).strip())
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
    avatar_path = str(db.get_setting("account_avatar_path", "") or "").strip()
    bio = str(db.get_setting("account_bio", "") or "").strip()
    theme_name = str(db.get_setting("theme_name", "cyber_nebula") or "cyber_nebula").strip()
    raw_custom = db.get_setting("custom_theme_colors", {})
    custom_cols = dict(raw_custom) if isinstance(raw_custom, dict) else {}
    prefs = {k: db.get_setting(k) for k in _PREF_SYNC_KEYS}
    last_sync = str(db.get_setting("supabase_last_sync", "") or "").strip()
    return UserProfile(
        user_id=uid,
        email=email,
        display_name=disp,
        avatar_color=color or "#38BDF8",
        avatar_path=avatar_path,
        bio=bio,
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
        avatar_path: str = "",
        bio: str = "",
        theme_name: str = "cyber_nebula",
        custom_theme_colors: Optional[dict[str, Any]] = None,
        preferences: Optional[dict[str, Any]] = None,
        last_synced_at: Optional[str] = None,
    ) -> requests.Response:
        body: dict[str, Any] = {
            "id": user_id,
            "display_name": (display_name or "").strip(),
            "avatar_color": (avatar_color or "#38BDF8").strip(),
            "avatar_path": (avatar_path or "").strip(),
            "bio": (bio or "").strip(),
            "theme_name": (theme_name or "cyber_nebula").strip(),
            "custom_theme_colors": custom_theme_colors if isinstance(custom_theme_colors, dict) else {},
            "preferences": preferences if isinstance(preferences, dict) else {},
        }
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
                row = rows[0]
                prof = UserProfile(
                    user_id=sess.user_id,
                    email=sess.email,
                    display_name=str(row.get("display_name") or "").strip() or local_prof.display_name,
                    avatar_color=str(row.get("avatar_color") or "").strip() or local_prof.avatar_color,
                    avatar_path=str(row.get("avatar_path") or "").strip() or local_prof.avatar_path,
                    bio=str(row.get("bio") or "").strip(),
                    theme_name=str(row.get("theme_name") or local_prof.theme_name),
                    custom_theme_colors=(
                        dict(row.get("custom_theme_colors"))
                        if isinstance(row.get("custom_theme_colors"), dict)
                        else {}
                    ),
                    preferences=dict(row.get("preferences")) if isinstance(row.get("preferences"), dict) else {},
                    last_synced_at=str(row.get("last_synced_at") or "").strip(),
                )
            else:
                prof = UserProfile(
                    user_id=sess.user_id,
                    email=sess.email,
                    display_name=local_prof.display_name or _fallback_display_name(sess.email),
                    avatar_color=local_prof.avatar_color or "#38BDF8",
                    avatar_path=local_prof.avatar_path,
                    bio=local_prof.bio,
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
                avatar_path=local_prof.avatar_path,
                bio=bio_clean,
                theme_name=local_prof.theme_name,
                custom_theme_colors=local_prof.custom_theme_colors,
                preferences=local_prof.preferences,
            )
            if r.status_code not in (200, 201, 204):
                return False, f"Lưu hồ sơ thất bại (HTTP {r.status_code}): {_extract_error(r)}", None
            prof = UserProfile(
                user_id=sess.user_id,
                email=sess.email,
                display_name=disp,
                avatar_color=color,
                avatar_path=local_prof.avatar_path,
                bio=bio_clean,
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
    def upload_avatar(self, db: GameDatabase, image_path: Path) -> tuple[bool, str, str]:
        cfg_err = self._validate_config()
        if cfg_err:
            return False, cfg_err, ""
        src = Path(image_path)
        if not src.is_file():
            return False, "Không tìm thấy tệp ảnh đã chọn.", ""
        ok, msg, sess = self.ensure_valid_session(db)
        if not ok or sess is None:
            return False, msg, ""
        try:
            jpeg_bytes = prepare_avatar_jpeg_bytes(src, size=128)
        except Exception as exc:
            return False, f"Không thể xử lý ảnh đại diện: {exc}", ""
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
            db.set_setting("account_avatar_path", remote_path)
            db.set_setting("account_avatar_local", str(local_file))
            local_prof = load_profile_from_db(db)
            local_prof.avatar_path = remote_path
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
                )
            except requests.RequestException:
                pass
            return True, f"Đã cập nhật ảnh đại diện ({len(jpeg_bytes) / 1024:.1f} KB)!", str(local_file)
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi tải ảnh đại diện: {exc}", ""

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
            return False, "Bản sao lưu Save vượt quá giới hạn Cloud (10 MB)."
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
            # --- 1. PULL profile ---
            r_prof = self._http_call(
                "get",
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
                c_avatar = str(pr.get("avatar_path") or "").strip()
                c_bio = str(pr.get("bio") or "").strip()
                c_theme = str(pr.get("theme_name") or "").strip()
                c_custom = pr.get("custom_theme_colors")
                c_prefs = pr.get("preferences")
                if c_name:
                    local_prof.display_name = c_name
                if c_color:
                    local_prof.avatar_color = c_color
                if c_avatar:
                    local_prof.avatar_path = c_avatar
                if c_bio and not local_prof.bio:
                    local_prof.bio = c_bio
                if c_theme and local_prof.theme_name == "cyber_nebula" and c_theme != "cyber_nebula":
                    local_prof.theme_name = c_theme
                    db.set_setting("theme_name", c_theme)
                    stats["theme_synced"] = True
                if isinstance(c_custom, dict) and c_custom and not local_prof.custom_theme_colors:
                    local_prof.custom_theme_colors = dict(c_custom)
                    db.set_setting("custom_theme_colors", dict(c_custom))
                    stats["theme_synced"] = True
                if isinstance(c_prefs, dict):
                    for pk in _PREF_SYNC_KEYS:
                        if pk in c_prefs and not local_prof.preferences.get(pk) and c_prefs[pk]:
                            local_prof.preferences[pk] = c_prefs[pk]
                save_profile_to_db(db, local_prof)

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
            return True, " • ".join(parts) + "!", stats
        except requests.RequestException as exc:
            return False, f"Lỗi mạng khi đồng bộ tài khoản: {exc}", stats
