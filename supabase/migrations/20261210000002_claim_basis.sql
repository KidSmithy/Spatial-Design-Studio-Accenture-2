-- Which progress figures a Lead RTO's claim decision used, when a site check corrected a scan in that month:
--   site    the Lead RTO's site figure for the corrected week (the default, and the figure the dashboard shows)
--   camera  the camera's own reading for that week
-- amount_sgd is the claim total on that basis. Months without a correction are the same either way ('site').

alter table claim_reviews add column if not exists basis text not null default 'site';

alter table claim_reviews drop constraint if exists claim_reviews_basis_check;
alter table claim_reviews add constraint claim_reviews_basis_check check (basis in ('site', 'camera'));
