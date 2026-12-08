"""
Save the flag and claim state before a demo, and put it back afterwards.

    python -m backend.scripts.demo_checkpoint save              # before the demo (name: showcase)
    python -m backend.scripts.demo_checkpoint restore           # after it: shows what will change, asks first
    python -m backend.scripts.demo_checkpoint restore --yes     # no question
    python -m backend.scripts.demo_checkpoint list

A checkpoint (table demo_checkpoints) keeps every flag row and the last id of each history table.
Restoring puts each flag back exactly as saved (status, reasons, dates, who changed it) and removes
everything added after the checkpoint: flag history, claim reviews, Lead RTO site checks (so a disputed
week shows the AI's reading again), photos (rows and files in the site-photos bucket) and flags
reported from the bot. The dashboard and the bot read Supabase, so both
show the saved state again within seconds. audit_log is never touched: the record of the demo stays.

Needs supabase/migrations/20261208000001_demo_checkpoints.sql and 20261208000002_site_checks.sql.
"""
import argparse
import datetime
import sys
from collections import Counter

from backend.services.site_store import PHOTO_BUCKET, SiteStore

NOT_RESTORED = ("id", "created_at")


def _max_id(db, table: str) -> int:
    rows = db.table(table).select("id").order("id", desc=True).limit(1).execute().data
    return rows[0]["id"] if rows else 0


def _all_flags(db) -> list:
    out, start = [], 0
    while True:                                   # PostgREST returns at most 1000 rows per request
        page = db.table("flags").select("*").order("id").range(start, start + 999).execute().data
        out += page
        if len(page) < 1000:
            return out
        start += 1000


def save(db, name: str) -> None:
    flags = _all_flags(db)
    row = {"name": name, "flags": flags, "max_flag_id": max((f["id"] for f in flags), default=0),
           "max_flag_event_id": _max_id(db, "flag_events"), "max_claim_review_id": _max_id(db, "claim_reviews"),
           "max_upload_id": _max_id(db, "site_uploads"), "max_site_check_id": _max_id(db, "site_checks")}
    db.table("demo_checkpoints").upsert({**row, "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}).execute()
    by_status = Counter(f["status"] for f in flags)
    print(f"Saved checkpoint '{name}': {len(flags)} flags ({', '.join(f'{n} {s}' for s, n in sorted(by_status.items()))}).")
    print(f"Restore it after the demo with: python -m backend.scripts.demo_checkpoint restore{'' if name == 'showcase' else ' --name ' + name}")


def restore(db, name: str, yes: bool) -> None:
    found = db.table("demo_checkpoints").select("*").eq("name", name).execute().data
    if not found:
        sys.exit(f"No checkpoint '{name}'. Save one first: python -m backend.scripts.demo_checkpoint save")
    cp = found[0]
    saved = {f["id"]: f for f in cp["flags"]}
    now = {f["id"]: f for f in _all_flags(db)}
    changed = [fid for fid, f in saved.items() if fid in now and
               any(now[fid].get(k) != v for k, v in f.items() if k not in NOT_RESTORED)]
    new_flags = [fid for fid in now if fid > cp["max_flag_id"]]
    uploads = db.table("site_uploads").select("id,storage_path").gt("id", cp["max_upload_id"]).execute().data
    events = db.table("flag_events").select("id", count="exact").gt("id", cp["max_flag_event_id"]).execute().count
    reviews = db.table("claim_reviews").select("id", count="exact").gt("id", cp["max_claim_review_id"]).execute().count
    checks = db.table("site_checks").select("id,photo_path").gt("id", cp.get("max_site_check_id") or 0).execute().data

    print(f"Checkpoint '{name}' saved {str(cp['created_at'])[:16].replace('T', ' ')} UTC. Restoring will:")
    print(f"  put back {len(changed)} changed flag(s)" + (f": #{', #'.join(map(str, sorted(changed)))}" if changed else ""))
    print(f"  remove {len(new_flags)} new flag(s), {events or 0} flag history line(s), {reviews or 0} claim review(s), "
          f"{len(uploads)} photo/note upload(s), {len(checks)} site check(s)")
    if not (changed or new_flags or uploads or events or reviews or checks):
        print("Nothing to do: everything already matches the checkpoint.")
        return
    if not yes and input("Type yes to continue: ").strip().lower() != "yes":
        print("Cancelled; nothing changed.")
        return

    removed = db.rpc("demo_rollback", {"p_flag_id": cp["max_flag_id"], "p_flag_event_id": cp["max_flag_event_id"],
                                       "p_claim_review_id": cp["max_claim_review_id"],
                                       "p_upload_id": cp["max_upload_id"],
                                       "p_site_check_id": cp.get("max_site_check_id") or 0}).execute().data
    for fid in changed:
        db.table("flags").update({k: v for k, v in saved[fid].items() if k not in NOT_RESTORED}).eq("id", fid).execute()
    paths = [u["storage_path"] for u in uploads if u.get("storage_path")] + \
        [c["photo_path"] for c in checks if c.get("photo_path")]
    if paths:
        db.storage.from_(PHOTO_BUCKET).remove(paths)
    print(f"Restored. Removed: {removed}. Photo files deleted: {len(paths)}.")
    print("The dashboard shows it within 15 seconds; reopen a flag in the bot to see it there.")


def list_checkpoints(db) -> None:
    rows = db.table("demo_checkpoints").select("name,created_at,max_flag_id").order("created_at").execute().data
    if not rows:
        print("No checkpoints yet.")
    for r in rows:
        print(f"{r['name']:<16} saved {str(r['created_at'])[:16].replace('T', ' ')} UTC")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=("save", "restore", "list"))
    p.add_argument("--name", default="showcase", help="checkpoint name (default: showcase)")
    p.add_argument("--yes", action="store_true", help="restore without asking")
    a = p.parse_args()
    db = SiteStore().db
    {"save": lambda: save(db, a.name), "restore": lambda: restore(db, a.name, a.yes),
     "list": lambda: list_checkpoints(db)}[a.action]()


if __name__ == "__main__":
    main()
