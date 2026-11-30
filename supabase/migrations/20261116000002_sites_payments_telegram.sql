-- Sites, zones, weekly progress, payments, flags, Telegram users and the append-only audit log.
--
-- Naming: in the existing code a "zone" (zone_id in week_records) is a whole site: civil, spidle,
-- cambridge. Here sites.id uses those same ids, and the zones table holds the 5-6 fixed-size sub-areas
-- inside a site. Camera measurements cover a whole site, so weekly_progress and payments are per site
-- (zone_id null) until zone-level measurement exists.
--
-- RLS is on with no policies everywhere: only the backend's secret key can read or write. The
-- frontend never talks to Supabase directly.

-- ---------------------------------------------------------------------------------------------
-- Sites and their parts
-- ---------------------------------------------------------------------------------------------

create table if not exists sites (
  id                    text primary key,                     -- same id as week_records.zone_id
  name                  text not null,
  description           text,
  use_case              text not null default 'clearance' check (use_case in ('clearance', 'earthworks')),
  payment_unit          text not null default 'm2' check (payment_unit in ('m2', 'm3')),
  rate_per_unit         numeric(14, 2) not null default 100 check (rate_per_unit >= 0),
  currency              text not null default 'SGD',
  area_m2               numeric(14, 2) check (area_m2 > 0),   -- null = not configured: no quantity
  area_is_placeholder   boolean not null default true,         -- true until a real surveyed area is entered
  excavation_depth_m    numeric(8, 2) check (excavation_depth_m > 0),  -- needed only for m3; never measured by the cameras
  start_date            date,
  end_date              date,
  telegram_chat_id      bigint unique,                         -- the site's shared RTO + contractor group
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

create table if not exists zones (
  id                  text primary key,                        -- e.g. civil-z1
  site_id             text not null references sites (id) on delete cascade,
  name                text not null,
  area_m2             numeric(14, 2) check (area_m2 > 0),
  area_is_placeholder boolean not null default true,
  max_dims            text,                                    -- e.g. '70 m x 50 m'
  notes               text,
  created_at          timestamptz not null default now()
);
create index if not exists zones_site_idx on zones (site_id);

create table if not exists cameras (
  id      text primary key,                                    -- same id as readings[].camera_id
  site_id text not null references sites (id) on delete cascade,
  label   text not null
);
create index if not exists cameras_site_idx on cameras (site_id);

-- ---------------------------------------------------------------------------------------------
-- Derived weekly figures (recomputed from week_records by backend/scripts/seed_supabase.py)
-- ---------------------------------------------------------------------------------------------

create table if not exists weekly_progress (
  id                 bigint generated always as identity primary key,
  site_id            text not null references sites (id) on delete cascade,
  zone_id            text references zones (id) on delete cascade,  -- null = whole site
  week               int not null check (week >= 1),
  date               date not null,
  progress_percent   numeric(6, 2) not null,
  delta_percent      numeric(6, 2) not null,                  -- versus the previous week, as measured (can be negative)
  quantity           numeric(14, 2),                          -- payable m2/m3 this week; null if the area is not configured
  unit               text not null check (unit in ('m2', 'm3')),
  confidence_score   int not null check (confidence_score between 0 and 100),
  confidence_reasons jsonb not null default '[]'::jsonb,
  verdict            text not null check (verdict in ('SINGLE_SOURCE', 'CONCURRENT_AGREEMENT', 'DISPUTE')),
  summary            text not null,
  raw                jsonb not null,                          -- the week_records.record it was computed from
  updated_at         timestamptz not null default now(),
  unique nulls not distinct (site_id, zone_id, week)
);
create index if not exists weekly_progress_site_week_idx on weekly_progress (site_id, week);

create table if not exists payments (
  id               bigint generated always as identity primary key,
  site_id          text not null references sites (id) on delete cascade,
  week             int not null check (week >= 1),
  quantity         numeric(14, 2),                            -- null = not measurable (area not configured)
  unit             text not null check (unit in ('m2', 'm3')),
  rate             numeric(14, 2) not null,
  amount           numeric(16, 2),                            -- quantity x rate; null when quantity is null
  currency         text not null default 'SGD',
  status           text not null default 'draft' check (status in ('draft', 'issued', 'acknowledged', 'disputed')),
  issued_at        timestamptz,
  issued_by        bigint,                                    -- telegram_user_id of the lead RTO
  acknowledged_by  bigint,                                    -- telegram_user_id of the contractor
  acknowledged_at  timestamptz,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  unique (site_id, week)
);

-- ---------------------------------------------------------------------------------------------
-- Flags: system anomalies and on-site reports
-- ---------------------------------------------------------------------------------------------

create table if not exists flags (
  id          bigint generated always as identity primary key,
  site_id     text not null references sites (id) on delete cascade,
  zone_id     text references zones (id) on delete set null,
  week        int,
  type        text not null check (type in ('velocity', 'payment_mismatch', 'obstruction', 'site_report', 'dispute')),
  severity    text not null default 'warning' check (severity in ('info', 'warning', 'critical')),
  message     text not null,
  photo_url   text,                                           -- bucket path of an attached photo
  source      text not null default 'system' check (source in ('system', 'telegram')),
  created_by  bigint,                                         -- telegram_user_id; null for system flags
  dedupe_key  text unique,                                    -- lets recomputed system flags be upserted, not duplicated
  resolved    boolean not null default false,
  resolved_by bigint,
  resolved_at timestamptz,
  created_at  timestamptz not null default now()
);
create index if not exists flags_site_idx on flags (site_id, resolved, week);

-- ---------------------------------------------------------------------------------------------
-- Telegram users and the audit trail
-- ---------------------------------------------------------------------------------------------

create table if not exists telegram_users (
  telegram_user_id bigint primary key,
  name             text not null,
  username         text,
  role             text check (role in ('lead_rto', 'rto', 'contractor')),  -- null while pending
  approved         boolean not null default false,
  approved_by      bigint,
  approved_at      timestamptz,
  created_at       timestamptz not null default now()
);

create table if not exists telegram_user_sites (
  telegram_user_id bigint not null references telegram_users (telegram_user_id) on delete cascade,
  site_id          text not null references sites (id) on delete cascade,
  primary key (telegram_user_id, site_id)
);

-- Every message in and out of the bot. Append-only: the triggers below reject UPDATE, DELETE and
-- TRUNCATE for every role, including the service key (which bypasses RLS but not triggers).
create table if not exists audit_log (
  id               bigint generated always as identity primary key,
  site_id          text references sites (id),                -- no cascade: a site with history cannot be deleted
  telegram_user_id bigint,
  chat_id          bigint,
  direction        text not null check (direction in ('in', 'out')),
  command          text,                                      -- e.g. /status; null for free text
  text             text,
  payload          jsonb not null default '{}'::jsonb,
  created_at       timestamptz not null default now()
);
create index if not exists audit_log_site_idx on audit_log (site_id, created_at desc);

create or replace function audit_log_is_append_only() returns trigger
language plpgsql as $$
begin
  raise exception 'audit_log is append-only: % is not allowed', tg_op;
end;
$$;

drop trigger if exists audit_log_no_update_delete on audit_log;
create trigger audit_log_no_update_delete
  before update or delete on audit_log
  for each row execute function audit_log_is_append_only();

drop trigger if exists audit_log_no_truncate on audit_log;
create trigger audit_log_no_truncate
  before truncate on audit_log
  for each statement execute function audit_log_is_append_only();

-- ---------------------------------------------------------------------------------------------
-- Row-level security: on, no policies (backend secret key only)
-- ---------------------------------------------------------------------------------------------

alter table sites               enable row level security;
alter table zones               enable row level security;
alter table cameras             enable row level security;
alter table weekly_progress     enable row level security;
alter table payments            enable row level security;
alter table flags               enable row level security;
alter table telegram_users      enable row level security;
alter table telegram_user_sites enable row level security;
alter table audit_log           enable row level security;
