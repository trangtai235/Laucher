-- Nexus Game Launcher v0.3.0 — Full Ecosystem Backend Schema
-- Tables: profiles, user_folders, user_games, user_play_sessions,
--         user_launchers, user_devices, game_artwork_catalog
-- Storage: nexus-media (avatars <= 512 KB), nexus-saves (save ZIPs <= 5 MB)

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
  companion_apps jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, game_key)
);

alter table public.user_games add column if not exists companion_apps jsonb not null default '[]'::jsonb;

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
  ('nexus-saves', 'nexus-saves', false, 5242880, array['application/zip', 'application/octet-stream'])
on conflict (id) do update set
  public = excluded.public,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

-- Storage RLS: nexus-media (per-user folder + accepted friends read avatars)
drop policy if exists "nexus_media_select_own" on storage.objects;
drop policy if exists "nexus_media_select_own_or_friend" on storage.objects;
create policy "nexus_media_select_own_or_friend"
on storage.objects
for select
to authenticated
using (
  bucket_id = 'nexus-media'
  and (
    (storage.foldername(name))[1] = (select auth.uid()::text)
    or exists (
      select 1 from public.friendships f
      where f.status = 'accepted'
        and (
          (f.requester_id = (select auth.uid()) and f.addressee_id::text = (storage.foldername(name))[1])
          or (f.addressee_id = (select auth.uid()) and f.requester_id::text = (storage.foldername(name))[1])
        )
    )
  )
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

-- =====================================================================
-- v0.4.0: Cross-device Profile, Social Directory, Friendships,
--         Strict-Privacy Presence & 1-on-1 Direct Messages
-- =====================================================================
alter table public.profiles
  add column if not exists friend_code text not null default '',
  add column if not exists avatar_frame text not null default 'none',
  add column if not exists avatar_preset text not null default '',
  add column if not exists presence_mode text not null default 'online',
  add column if not exists custom_status text not null default '',
  add column if not exists show_playing_game boolean not null default true,
  add column if not exists profile_updated_at timestamptz not null default pg_catalog.now();

create unique index if not exists idx_profiles_friend_code_uniq
  on public.profiles (lower(friend_code))
  where friend_code <> '';

create table if not exists public.social_directory (
  user_id uuid primary key references auth.users(id) on delete cascade,
  friend_code text not null,
  display_name text not null default '',
  avatar_color text not null default '#38BDF8',
  avatar_frame text not null default 'none',
  avatar_preset text not null default '',
  gamer_level integer not null default 1,
  updated_at timestamptz not null default pg_catalog.now()
);

create unique index if not exists idx_social_directory_code_uniq
  on public.social_directory (lower(friend_code))
  where friend_code <> '';

create table if not exists public.friendships (
  id bigint generated always as identity primary key,
  requester_id uuid not null references auth.users(id) on delete cascade,
  addressee_id uuid not null references auth.users(id) on delete cascade,
  status text not null default 'pending' check (status in ('pending', 'accepted', 'blocked')),
  created_at timestamptz not null default pg_catalog.now(),
  updated_at timestamptz not null default pg_catalog.now(),
  constraint friendships_no_self check (requester_id <> addressee_id)
);

create unique index if not exists idx_friendships_pair_uniq
  on public.friendships (least(requester_id, addressee_id), greatest(requester_id, addressee_id));
create index if not exists idx_friendships_requester_status on public.friendships (requester_id, status);
create index if not exists idx_friendships_addressee_status on public.friendships (addressee_id, status);

create table if not exists public.user_presence (
  user_id uuid primary key references auth.users(id) on delete cascade,
  visible_status text not null default 'offline' check (visible_status in ('online', 'away', 'busy', 'offline')),
  custom_status text not null default '' check (char_length(custom_status) <= 80),
  current_game text not null default '' check (char_length(current_game) <= 120),
  bio text not null default '' check (char_length(bio) <= 240),
  avatar_path text not null default '',
  avatar_frame text not null default 'none',
  avatar_preset text not null default '',
  last_seen_at timestamptz,
  updated_at timestamptz not null default pg_catalog.now()
);

create table if not exists public.direct_messages (
  id bigint generated always as identity primary key,
  sender_id uuid not null references auth.users(id) on delete cascade,
  recipient_id uuid not null references auth.users(id) on delete cascade,
  body text not null check (char_length(body) between 1 and 500),
  msg_type text not null default 'text' check (msg_type in ('text', 'game_invite')),
  meta jsonb not null default '{}'::jsonb,
  read_at timestamptz,
  created_at timestamptz not null default pg_catalog.now(),
  constraint dm_no_self check (sender_id <> recipient_id)
);

create index if not exists idx_dm_pair_id
  on public.direct_messages (least(sender_id, recipient_id), greatest(sender_id, recipient_id), id desc);
create index if not exists idx_dm_sender_created on public.direct_messages (sender_id, created_at desc);
create index if not exists idx_dm_recipient_created on public.direct_messages (recipient_id, created_at desc);
create index if not exists idx_dm_recipient_unread
  on public.direct_messages (recipient_id, sender_id)
  where read_at is null;

revoke all on table public.social_directory, public.friendships, public.user_presence, public.direct_messages from anon;
grant select, insert, update, delete on table public.social_directory, public.friendships, public.user_presence, public.direct_messages to authenticated;
grant usage, select on sequence public.friendships_id_seq, public.direct_messages_id_seq to authenticated;

alter table public.social_directory enable row level security;
alter table public.social_directory force row level security;
alter table public.friendships enable row level security;
alter table public.friendships force row level security;
alter table public.user_presence enable row level security;
alter table public.user_presence force row level security;
alter table public.direct_messages enable row level security;
alter table public.direct_messages force row level security;

drop policy if exists social_directory_select_auth on public.social_directory;
create policy social_directory_select_auth on public.social_directory for select to authenticated using (true);
drop policy if exists social_directory_insert_own on public.social_directory;
create policy social_directory_insert_own on public.social_directory for insert to authenticated with check ((select auth.uid()) = user_id);
drop policy if exists social_directory_update_own on public.social_directory;
create policy social_directory_update_own on public.social_directory for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
drop policy if exists social_directory_delete_own on public.social_directory;
create policy social_directory_delete_own on public.social_directory for delete to authenticated using ((select auth.uid()) = user_id);

drop policy if exists friendships_select_participant on public.friendships;
create policy friendships_select_participant on public.friendships for select to authenticated using ((select auth.uid()) = requester_id or (select auth.uid()) = addressee_id);
drop policy if exists friendships_insert_requester on public.friendships;
create policy friendships_insert_requester on public.friendships for insert to authenticated with check ((select auth.uid()) = requester_id and status in ('pending', 'blocked'));
drop policy if exists friendships_update_participant on public.friendships;
create policy friendships_update_participant on public.friendships for update to authenticated
  using ((select auth.uid()) = requester_id or (select auth.uid()) = addressee_id)
  with check (((select auth.uid()) = addressee_id and status in ('accepted', 'blocked')) or ((select auth.uid()) = requester_id and status = 'blocked'));
drop policy if exists friendships_delete_participant on public.friendships;
create policy friendships_delete_participant on public.friendships for delete to authenticated using ((select auth.uid()) = requester_id or (select auth.uid()) = addressee_id);

drop policy if exists user_presence_select_self_or_friend on public.user_presence;
create policy user_presence_select_self_or_friend on public.user_presence for select to authenticated
  using (
    (select auth.uid()) = user_id
    or exists (
      select 1 from public.friendships f
      where f.status = 'accepted'
        and ((f.requester_id = (select auth.uid()) and f.addressee_id = user_presence.user_id)
          or (f.addressee_id = (select auth.uid()) and f.requester_id = user_presence.user_id))
    )
  );
drop policy if exists user_presence_insert_own on public.user_presence;
create policy user_presence_insert_own on public.user_presence for insert to authenticated with check ((select auth.uid()) = user_id);
drop policy if exists user_presence_update_own on public.user_presence;
create policy user_presence_update_own on public.user_presence for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
drop policy if exists user_presence_delete_own on public.user_presence;
create policy user_presence_delete_own on public.user_presence for delete to authenticated using ((select auth.uid()) = user_id);

drop policy if exists dm_select_participant on public.direct_messages;
create policy dm_select_participant on public.direct_messages for select to authenticated using ((select auth.uid()) = sender_id or (select auth.uid()) = recipient_id);
drop policy if exists dm_insert_accepted_friend on public.direct_messages;
create policy dm_insert_accepted_friend on public.direct_messages for insert to authenticated
  with check (
    (select auth.uid()) = sender_id
    and exists (
      select 1 from public.friendships f
      where f.status = 'accepted'
        and ((f.requester_id = (select auth.uid()) and f.addressee_id = direct_messages.recipient_id)
          or (f.addressee_id = (select auth.uid()) and f.requester_id = direct_messages.recipient_id))
    )
  );
drop policy if exists dm_update_recipient_read on public.direct_messages;
create policy dm_update_recipient_read on public.direct_messages for update to authenticated using ((select auth.uid()) = recipient_id) with check ((select auth.uid()) = recipient_id);
drop policy if exists dm_delete_sender on public.direct_messages;
create policy dm_delete_sender on public.direct_messages for delete to authenticated using ((select auth.uid()) = sender_id);

-- =====================================================================
-- v0.5.0: Chat Images, Public Gamer Profile Stats & Squads (max 15)
-- =====================================================================
alter table public.direct_messages drop constraint if exists direct_messages_msg_type_check;
alter table public.direct_messages
  add constraint direct_messages_msg_type_check
  check (msg_type in ('text', 'game_invite', 'image'));

alter table public.user_presence
  add column if not exists top_games jsonb not null default '[]'::jsonb,
  add column if not exists badges text[] not null default '{}'::text[];

create schema if not exists nexus_private;
revoke all on schema nexus_private from public;
grant usage on schema nexus_private to authenticated;

create table if not exists public.squads (
  id bigint generated always as identity primary key,
  name text not null check (char_length(name) between 1 and 40),
  invite_code text not null unique,
  owner_id uuid not null references auth.users(id) on delete cascade,
  pinned_note text not null default '' check (char_length(pinned_note) <= 120),
  accent_color text not null default '#38BDF8',
  created_at timestamptz not null default pg_catalog.now(),
  updated_at timestamptz not null default pg_catalog.now()
);
create index if not exists idx_squads_owner_id on public.squads (owner_id);

create table if not exists public.squad_members (
  squad_id bigint not null references public.squads(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null default 'member' check (role in ('owner', 'member')),
  joined_at timestamptz not null default pg_catalog.now(),
  primary key (squad_id, user_id)
);
create index if not exists idx_squad_members_user_id on public.squad_members (user_id);

create table if not exists public.squad_messages (
  id bigint generated always as identity primary key,
  squad_id bigint not null references public.squads(id) on delete cascade,
  sender_id uuid not null references auth.users(id) on delete cascade,
  body text not null check (char_length(body) between 1 and 500),
  msg_type text not null default 'text' check (msg_type in ('text', 'game_invite')),
  meta jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default pg_catalog.now()
);
create index if not exists idx_squad_messages_squad_id_desc on public.squad_messages (squad_id, id desc);
create index if not exists idx_squad_messages_sender on public.squad_messages (sender_id);

revoke all on table public.squads, public.squad_members, public.squad_messages from anon;
grant select, insert, update, delete on table public.squads, public.squad_members, public.squad_messages to authenticated;
grant usage, select on sequence public.squads_id_seq, public.squad_messages_id_seq to authenticated;

alter table public.squads enable row level security;
alter table public.squads force row level security;
alter table public.squad_members enable row level security;
alter table public.squad_members force row level security;
alter table public.squad_messages enable row level security;
alter table public.squad_messages force row level security;

drop policy if exists squads_select_auth on public.squads;
create policy squads_select_auth on public.squads for select to authenticated using (true);
drop policy if exists squads_insert_own on public.squads;
create policy squads_insert_own on public.squads for insert to authenticated with check ((select auth.uid()) = owner_id);
drop policy if exists squads_update_owner on public.squads;
create policy squads_update_owner on public.squads for update to authenticated using ((select auth.uid()) = owner_id) with check ((select auth.uid()) = owner_id);
drop policy if exists squads_delete_owner on public.squads;
create policy squads_delete_owner on public.squads for delete to authenticated using ((select auth.uid()) = owner_id);

drop policy if exists squad_members_select_member on public.squad_members;
create policy squad_members_select_member on public.squad_members for select to authenticated
  using ((select auth.uid()) = user_id or nexus_private.is_squad_member(squad_id) or nexus_private.is_squad_owner(squad_id));
drop policy if exists squad_members_insert_self on public.squad_members;
create policy squad_members_insert_self on public.squad_members for insert to authenticated
  with check ((select auth.uid()) = user_id and (role = 'member' or (role = 'owner' and nexus_private.is_squad_owner(squad_id))));
drop policy if exists squad_members_delete_self_or_owner on public.squad_members;
create policy squad_members_delete_self_or_owner on public.squad_members for delete to authenticated
  using ((select auth.uid()) = user_id or nexus_private.is_squad_owner(squad_id));

drop policy if exists squad_messages_select_member on public.squad_messages;
create policy squad_messages_select_member on public.squad_messages for select to authenticated
  using (nexus_private.is_squad_member(squad_id));
drop policy if exists squad_messages_insert_member on public.squad_messages;
create policy squad_messages_insert_member on public.squad_messages for insert to authenticated
  with check ((select auth.uid()) = sender_id and nexus_private.is_squad_member(squad_id));
drop policy if exists squad_messages_delete_sender on public.squad_messages;
create policy squad_messages_delete_sender on public.squad_messages for delete to authenticated
  using ((select auth.uid()) = sender_id);
