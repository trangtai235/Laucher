-- Nexus Game Launcher v0.2.0 — Normalized Backend Schema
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
