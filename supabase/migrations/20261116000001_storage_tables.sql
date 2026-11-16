-- Tables used by backend/services/week_store.py, video_clock.py, baseline_store.py and the insights
-- cache. These were first created by hand from the README; this file records them so a fresh project
-- can be set up from migrations alone. Safe to run on a project that already has them.

create table if not exists timeline_manifests (
  zone_id    text primary key,
  manifest   jsonb not null,
  updated_at timestamptz not null default now()
);

create table if not exists week_records (
  zone_id    text not null,
  week       int not null,
  date       date not null,
  record     jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (zone_id, week)
);

create table if not exists clock_states (
  camera_id  text primary key,
  state      jsonb not null,
  updated_at timestamptz not null default now()
);

create table if not exists uploaded_baselines (
  camera_id text primary key,
  baseline  jsonb not null
);

create table if not exists insight_narratives (
  cache_key  text primary key,
  narrative  jsonb not null,
  created_at timestamptz not null default now()
);

-- RLS on with no policies: only the backend's secret (service) key can read or write.
alter table timeline_manifests enable row level security;
alter table week_records       enable row level security;
alter table clock_states       enable row level security;
alter table uploaded_baselines enable row level security;
alter table insight_narratives enable row level security;
