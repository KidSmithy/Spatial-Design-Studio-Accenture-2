-- Demo checkpoints: save the flag / claim state before a demo, put it back afterwards.
--
-- python -m backend.scripts.demo_checkpoint save      (before the demo)
-- python -m backend.scripts.demo_checkpoint restore   (after it: back to exactly the saved state)
--
-- A checkpoint keeps every flag row as it was and the last id of each history table. Restoring puts
-- the flag rows back and removes what was added after the checkpoint: flag history, claim reviews,
-- photos and flags reported from the bot. audit_log is never touched, so the record that the demo
-- happened stays.
--
-- flag_events and claim_reviews are append-only. Their triggers now let a delete through only inside
-- demo_rollback() (it sets a transaction-local flag); every other update or delete is still refused.

create table if not exists demo_checkpoints (
  name                 text primary key,
  created_at           timestamptz not null default now(),
  flags                jsonb  not null,          -- every flag row at save time
  max_flag_id          bigint not null default 0,
  max_flag_event_id    bigint not null default 0,
  max_claim_review_id  bigint not null default 0,
  max_upload_id        bigint not null default 0
);
alter table demo_checkpoints enable row level security;

-- Append-only triggers: refuse, unless demo_rollback() is running in this transaction.
create or replace function flag_events_append_only() returns trigger
language plpgsql as $$
begin
  if tg_op = 'DELETE' and current_setting('app.demo_rollback', true) = 'on' then
    return old;
  end if;
  raise exception 'flag_events is append-only: % is not allowed', tg_op;
end;
$$;

create or replace function claim_reviews_append_only() returns trigger
language plpgsql as $$
begin
  if tg_op = 'DELETE' and current_setting('app.demo_rollback', true) = 'on' then
    return old;
  end if;
  raise exception 'claim_reviews is append-only: % is not allowed', tg_op;
end;
$$;

-- Removes rows added after a checkpoint. The flag rows themselves are put back by the script.
create or replace function demo_rollback(p_flag_id bigint, p_flag_event_id bigint, p_claim_review_id bigint,
                                         p_upload_id bigint)
returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  n_uploads int; n_events int; n_reviews int; n_flags int;
begin
  perform set_config('app.demo_rollback', 'on', true);       -- this transaction only
  delete from site_uploads  where id > p_upload_id;        get diagnostics n_uploads = row_count;
  delete from flag_events   where id > p_flag_event_id;    get diagnostics n_events  = row_count;
  delete from claim_reviews where id > p_claim_review_id;  get diagnostics n_reviews = row_count;
  delete from flags         where id > p_flag_id;          get diagnostics n_flags   = row_count;
  perform set_config('app.demo_rollback', 'off', true);
  return jsonb_build_object('uploads', n_uploads, 'flag_events', n_events, 'claim_reviews', n_reviews,
                            'flags', n_flags);
end;
$$;

-- Only the backend's secret key may call it.
revoke all on function demo_rollback(bigint, bigint, bigint, bigint) from public, anon, authenticated;
grant execute on function demo_rollback(bigint, bigint, bigint, bigint) to service_role;
