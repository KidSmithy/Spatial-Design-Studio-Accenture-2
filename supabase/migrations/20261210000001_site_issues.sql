-- Issues the Lead RTO raises from site: a photo and a comment sent to the Telegram bot, for one zone
-- (site) and the week the message was sent in. Shown on Insights under "Raised by you".
--
-- They are rows in site_uploads (photos and notes from site), which the demo reset already covers:
--   week       the project week of the message date (the site's week 1 date = week 1; 6 Oct 2026 for Zone 4)
--   week_date  that week's check date, the same date the dashboard timeline uses
--   seeded     true for the one demo issue added by backend/scripts/seed_site_issue.py, so it can be removed
--   source     'seed' added for that row
-- Rows with a week and no flag are issues; older rows (flag photos, general updates) keep week null.

alter table site_uploads add column if not exists week      int;
alter table site_uploads add column if not exists week_date date;
alter table site_uploads add column if not exists seeded    boolean not null default false;

alter table site_uploads drop constraint if exists site_uploads_source_check;
alter table site_uploads add constraint site_uploads_source_check
  check (source in ('telegram', 'dashboard', 'seed'));

create index if not exists site_uploads_issue_idx on site_uploads (site_id, week, created_at desc)
  where week is not null and flag_id is null;
