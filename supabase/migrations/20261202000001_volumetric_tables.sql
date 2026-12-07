-- Optional normalized volumetric tables for future migration (RLS enabled, service-key only).
-- Live runtime currently stores keyed records in `insight_narratives` (`volumetrics_run:{zone_id}`
-- and `volumetrics_milestone:{zone_id}:{mm}`) so teammate DDL is not a blocker.

create table if not exists volumetric_runs (
  zone_id               text primary key,
  calibration_mode      text not null,
  primary_depth_model   text not null,
  secondary_ci_model    text not null,
  site_width_x_m        double precision not null,
  site_length_y_m       double precision not null,
  site_area_m2          double precision not null,
  base_datum_z_m        double precision not null,
  camera_reproj_rmse_px double precision not null,
  benchmark_summary     jsonb not null default '{}'::jsonb,
  qa_summary            jsonb not null default '{}'::jsonb,
  updated_at            timestamptz not null default now()
);

create table if not exists volumetric_milestones (
  zone_id                 text not null references volumetric_runs(zone_id) on delete cascade,
  milestone_index         int not null,
  code                    text not null,
  date                    date not null,
  phase                   text not null,
  weekly_cut_m3           double precision not null,
  weekly_fill_m3          double precision not null,
  weekly_net_excavated_m3 double precision not null,
  cum_cut_vs_m01_m3       double precision not null,
  cum_net_excavated_m3    double precision not null,
  ci_low_m3               double precision not null,
  ci_high_m3              double precision not null,
  ci_pct                  double precision not null,
  depthpro_cum_net_m3     double precision not null,
  inter_model_pit_mae_m   double precision not null,
  avg_depth_below_datum_m double precision not null,
  max_depth_below_datum_m double precision not null,
  wall_toe_north_z_m      double precision not null,
  wall_toe_west_south_z_m double precision not null,
  concrete_deck_visible   boolean not null default false,
  heatmap_gcs_key         text not null,
  heatmap_media_url       text not null,
  metrics                 jsonb not null default '{}'::jsonb,
  updated_at              timestamptz not null default now(),
  primary key (zone_id, milestone_index)
);

-- RLS on with no policies: only the backend's secret (service) key can read or write.
alter table volumetric_runs       enable row level security;
alter table volumetric_milestones enable row level security;
