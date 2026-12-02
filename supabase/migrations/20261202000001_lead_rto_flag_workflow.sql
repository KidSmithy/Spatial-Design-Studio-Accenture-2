-- Lead RTO flag workflow: whitelist, flag status flow with history, site photos, AI usage log.
-- Replaces 20261124000001_flag_updates.sql, which was never applied.
-- Run in the Supabase SQL Editor after the earlier migrations. Safe to run twice.

-- ---------------------------------------------------------------------------------------------
-- 1. Lead RTO whitelist: only these Telegram users can use the bot
-- ---------------------------------------------------------------------------------------------
create table if not exists lead_rtos (
  telegram_user_id bigint primary key,
  name             text not null,
  site_ids         text[],                                  -- null = every site
  active           boolean not null default true,           -- false = access removed, history kept
  added_by         text,
  created_at       timestamptz not null default now()
);

-- Carry over lead RTOs already approved through the old /approve flow.
insert into lead_rtos (telegram_user_id, name, added_by)
select telegram_user_id, name, 'migrated from telegram_users'
from telegram_users where role = 'lead_rto' and approved
on conflict (telegram_user_id) do nothing;

-- ---------------------------------------------------------------------------------------------
-- 1b. Zones measured by a camera: the dashboard's per-zone progress is that camera's reading
-- ---------------------------------------------------------------------------------------------
alter table zones add column if not exists camera_id text references cameras (id) on delete set null;
update zones set camera_id = 'cam1' where id = 'civil-z1' and camera_id is null
  and exists (select 1 from cameras where id = 'cam1');
update zones set camera_id = 'cam2' where id = 'civil-z2' and camera_id is null
  and exists (select 1 from cameras where id = 'cam2');

-- ---------------------------------------------------------------------------------------------
-- 2. Flags: status flow  open -> acknowledged -> disputed / deferred -> resolved
-- ---------------------------------------------------------------------------------------------
alter table flags drop constraint if exists flags_type_check;
alter table flags add constraint flags_type_check check (type in (
  'velocity', 'payment_mismatch', 'obstruction', 'site_report', 'dispute',
  'low_confidence',                                         -- AI confidence at or below the threshold
  'debris'));                                               -- debris not cleared

alter table flags add column if not exists status text not null default 'open';
alter table flags drop constraint if exists flags_status_check;
alter table flags add constraint flags_status_check
  check (status in ('open', 'acknowledged', 'disputed', 'deferred', 'resolved'));
update flags set status = 'resolved' where resolved and status = 'open';

alter table flags add column if not exists dispute_reason    text;
alter table flags add column if not exists corrected_value   numeric(6, 2);   -- RTO's figure; the AI reading is kept as is
alter table flags add column if not exists deferred_until    date;
alter table flags add column if not exists defer_reason      text;
alter table flags add column if not exists resolution_note   text;
alter table flags add column if not exists status_changed_by text;            -- name of the last person to change it
alter table flags add column if not exists status_changed_at timestamptz;

-- `resolved` stays for existing readers and always follows `status`.
create or replace function flags_sync_resolved() returns trigger
language plpgsql as $$
begin
  new.resolved := (new.status = 'resolved');
  return new;
end;
$$;
drop trigger if exists flags_sync_resolved on flags;
create trigger flags_sync_resolved before insert or update on flags
  for each row execute function flags_sync_resolved();
create index if not exists flags_status_idx on flags (site_id, status, zone_id);

-- ---------------------------------------------------------------------------------------------
-- 3. Flag history: every status change and note, append-only
-- ---------------------------------------------------------------------------------------------
create table if not exists flag_events (
  id               bigint generated always as identity primary key,
  flag_id          bigint not null references flags (id) on delete cascade,
  site_id          text   not null references sites (id) on delete cascade,
  action           text   not null check (action in ('acknowledge', 'dispute', 'defer', 'resolve', 'reopen', 'note')),
  from_status      text,
  to_status        text,                                    -- null for a note
  reason           text,
  corrected_value  numeric(6, 2),
  deferred_until   date,
  actor_telegram_id bigint,                                 -- null when done on the dashboard
  actor_name       text   not null,
  source           text   not null check (source in ('telegram', 'dashboard')),
  created_at       timestamptz not null default now()
);
create index if not exists flag_events_flag_idx on flag_events (flag_id, id);
create index if not exists flag_events_site_idx on flag_events (site_id, id desc);

create or replace function flag_events_append_only() returns trigger
language plpgsql as $$
begin
  raise exception 'flag_events is append-only: % is not allowed', tg_op;
end;
$$;
drop trigger if exists flag_events_no_update_delete on flag_events;
create trigger flag_events_no_update_delete before update or delete on flag_events
  for each row execute function flag_events_append_only();

-- ---------------------------------------------------------------------------------------------
-- 4. Photos and notes from site (attached to a flag, or a general site update)
-- ---------------------------------------------------------------------------------------------
create table if not exists site_uploads (
  id                bigint generated always as identity primary key,
  site_id           text   not null references sites (id) on delete cascade,
  zone_id           text   references zones (id) on delete set null,
  flag_id           bigint references flags (id) on delete set null,          -- null = general site update
  flag_event_id     bigint references flag_events (id) on delete set null,    -- e.g. the resolve it proves
  drawing_ref       text,                                   -- drawing or item number the RTO quotes
  note              text,
  storage_path      text,                                   -- path in the site-photos bucket; null = note only
  mime_type         text,
  size_bytes        int,
  telegram_file_id  text unique,                            -- stops the same photo being stored twice
  uploaded_by       bigint,
  uploaded_by_name  text   not null,
  source            text   not null check (source in ('telegram', 'dashboard')),
  created_at        timestamptz not null default now(),
  check (storage_path is not null or note is not null)
);
create index if not exists site_uploads_site_idx on site_uploads (site_id, zone_id, created_at desc);
create index if not exists site_uploads_flag_idx on site_uploads (flag_id);

-- Private bucket: the dashboard gets short-lived signed links from the backend.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('site-photos', 'site-photos', false, 10485760, array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do nothing;

-- ---------------------------------------------------------------------------------------------
-- 5. Gemini usage: one row per question, for cost tracking
-- ---------------------------------------------------------------------------------------------
create table if not exists ai_queries (
  id                bigint generated always as identity primary key,
  site_id           text references sites (id),
  telegram_user_id  bigint,
  model             text not null,
  question          text not null,
  prompt_tokens     int,
  output_tokens     int,
  total_tokens      int,
  latency_ms        int,
  ok                boolean not null,
  error             text,
  created_at        timestamptz not null default now()
);
create index if not exists ai_queries_created_idx on ai_queries (created_at desc);

-- ---------------------------------------------------------------------------------------------
-- Row-level security: on, no policies (backend secret key only)
-- ---------------------------------------------------------------------------------------------
alter table lead_rtos    enable row level security;
alter table flag_events  enable row level security;
alter table site_uploads enable row level security;
alter table ai_queries   enable row level security;
