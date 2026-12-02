-- Two-way flag workflow: RTOs resolve, reopen and comment on flags from Telegram or the dashboard.
-- Run this in the Supabase SQL Editor after the earlier migrations. Safe to run twice.

-- Who closed a flag and why. resolved_by stays the Telegram user id (null when closed from the
-- dashboard or automatically); resolved_by_name is set whenever a person closed it, so recomputed
-- system flags leave it closed.
alter table flags add column if not exists resolved_by_name text;
alter table flags add column if not exists resolution_note  text;
alter table flags add column if not exists updated_at       timestamptz;

-- The conversation on each flag: every resolve, reopen and comment, from either side.
create table if not exists flag_updates (
  id               bigint generated always as identity primary key,
  flag_id          bigint not null references flags (id) on delete cascade,
  site_id          text   not null references sites (id) on delete cascade,
  action           text   not null check (action in ('comment', 'resolved', 'reopened')),
  note             text,
  author_name      text   not null,
  telegram_user_id bigint,                                   -- null when posted from the dashboard
  source           text   not null check (source in ('telegram', 'dashboard')),
  created_at       timestamptz not null default now()
);
create index if not exists flag_updates_flag_idx on flag_updates (flag_id, id);
create index if not exists flag_updates_site_idx on flag_updates (site_id, id desc);

alter table flag_updates enable row level security;   -- no policies: backend secret key only
