-- Monthly claim reviews by the Lead RTO (Telegram bot or dashboard).
--
-- The monthly claim itself is not stored: it is calculated from the weekly scans with the task prices in
-- frontend/src/components/monthlyPaymentConfig.js (mirrored in backend/services/insights_service.py).
-- This table only records what the Lead RTO decided about a site's claim for a month:
--   recommended  the RTO recommends it for certification (a QS still certifies; nothing releases money)
--   questioned   the RTO does not agree with it yet, with a reason
-- Append-only: a change of mind is a new row, and the latest row for (site_id, month) is the current state.
-- amount_sgd keeps the claim total the RTO saw, so the dashboard can tell when new scans have changed it.

create table if not exists claim_reviews (
  id                 bigint generated always as identity primary key,
  site_id            text not null references sites(id) on delete cascade,
  month              text not null check (month ~ '^\d{4}-\d{2}$'),        -- 'YYYY-MM'
  decision           text not null check (decision in ('recommended', 'questioned')),
  reason             text,
  amount_sgd         numeric(14, 2) not null,
  period_start       date,                                                 -- the two scans the claim spans
  period_end         date,
  actor_telegram_id  bigint,
  actor_name         text not null,
  source             text not null check (source in ('telegram', 'dashboard')),
  created_at         timestamptz not null default now(),
  check (decision <> 'questioned' or coalesce(btrim(reason), '') <> '')
);
create index if not exists claim_reviews_site_month_idx on claim_reviews (site_id, month, id desc);

create or replace function claim_reviews_append_only() returns trigger
language plpgsql as $$
begin
  raise exception 'claim_reviews is append-only: % is not allowed', tg_op;
end;
$$;
drop trigger if exists claim_reviews_no_update_delete on claim_reviews;
create trigger claim_reviews_no_update_delete before update or delete on claim_reviews
  for each row execute function claim_reviews_append_only();

-- Row-level security: on, no policies (backend secret key only)
alter table claim_reviews enable row level security;
