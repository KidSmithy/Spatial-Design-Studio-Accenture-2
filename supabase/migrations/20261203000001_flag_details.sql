-- The structured reason behind a system flag: which rule fired, the thresholds and measured numbers,
-- what is not completed, the video analysis evidence, the payment in question and the action that
-- closes it. Written by backend/services/rto_reason_service.py for the sites in RTO_REASON_SITES.
-- Run this in the Supabase SQL Editor. Safe to run twice. Until it is run the backend still writes
-- the full reason into flags.message and leaves details out.
alter table flags add column if not exists details jsonb;
