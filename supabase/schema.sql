-- Nexus Game Launcher — Supabase Cloud Sync Schema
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
