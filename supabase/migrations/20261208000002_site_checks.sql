-- Site checks: the Lead RTO checks the AI's latest weekly progress reading on site (Telegram bot).
--
--   verified   the reading matches the site (one tap)
--   disputed   it does not: the RTO's own site assessment (%), a short reason and a photo
--
-- Overlay, not overwrite: weekly_progress / week_records keep the AI's reading untouched. The dashboard
-- (Insights) and the monthly claim use the RTO's figure for that one week while a dispute stands, and show
-- the AI's figure beside it. Only the latest week can be checked; earlier weeks never change.
-- Append-only: a new check is a new row; the latest row for (site_id, week) is the current state.

create table if not exists site_checks (
  id                 bigint generated always as identity primary key,
  site_id            text not null references sites(id) on delete cascade,
  week               int  not null,                        -- the dashboard timeline's week number
  week_date          date not null,                        -- that week's check date (matches /api/timeline)
  metric             text not null default 'progress' check (metric in ('progress')),   -- Zone 4: substructure %
  decision           text not null check (decision in ('verified', 'disputed')),
  ai_value           numeric(5, 1) not null check (ai_value between 0 and 100),       -- what the AI read
  rto_value          numeric(5, 1) check (rto_value between 0 and 100),               -- the RTO's site assessment
  reason             text,
  photo_path         text,                                 -- private site-photos bucket
  actor_telegram_id  bigint,
  actor_name         text not null,
  source             text not null default 'telegram' check (source in ('telegram', 'dashboard')),
  created_at         timestamptz not null default now(),
  check (decision <> 'disputed'
         or (rto_value is not null and coalesce(btrim(reason), '') <> '' and photo_path is not null))
);
create index if not exists site_checks_site_week_idx on site_checks (site_id, week, id desc);

create or replace function site_checks_append_only() returns trigger
language plpgsql as $$
begin
  if tg_op = 'DELETE' and current_setting('app.demo_rollback', true) = 'on' then
    return old;                                            -- only inside demo_rollback()
  end if;
  raise exception 'site_checks is append-only: % is not allowed', tg_op;
end;
$$;
drop trigger if exists site_checks_no_update_delete on site_checks;
create trigger site_checks_no_update_delete before update or delete on site_checks
  for each row execute function site_checks_append_only();

alter table site_checks enable row level security;

-- Demo reset covers site checks too: checkpoints remember the last site check, and the rollback removes
-- checks made after it (their photos are removed by the script).
alter table demo_checkpoints add column if not exists max_site_check_id bigint not null default 0;

drop function if exists demo_rollback(bigint, bigint, bigint, bigint);
create or replace function demo_rollback(p_flag_id bigint, p_flag_event_id bigint, p_claim_review_id bigint,
                                         p_upload_id bigint, p_site_check_id bigint default null)
returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  n_uploads int; n_events int; n_reviews int; n_flags int; n_checks int := 0;
begin
  perform set_config('app.demo_rollback', 'on', true);       -- this transaction only
  delete from site_uploads  where id > p_upload_id;        get diagnostics n_uploads = row_count;
  delete from flag_events   where id > p_flag_event_id;    get diagnostics n_events  = row_count;
  delete from claim_reviews where id > p_claim_review_id;  get diagnostics n_reviews = row_count;
  delete from flags         where id > p_flag_id;          get diagnostics n_flags   = row_count;
  if p_site_check_id is not null then
    delete from site_checks where id > p_site_check_id;    get diagnostics n_checks  = row_count;
  end if;
  perform set_config('app.demo_rollback', 'off', true);
  return jsonb_build_object('uploads', n_uploads, 'flag_events', n_events, 'claim_reviews', n_reviews,
                            'flags', n_flags, 'site_checks', n_checks);
end;
$$;
revoke all on function demo_rollback(bigint, bigint, bigint, bigint, bigint) from public, anon, authenticated;
grant execute on function demo_rollback(bigint, bigint, bigint, bigint, bigint) to service_role;
