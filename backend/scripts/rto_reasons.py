"""
Shows, and with --apply stores, the system flags of one site with the reason behind each.

    python -m backend.scripts.rto_reasons                  # DRY RUN for spidle: reads only
    python -m backend.scripts.rto_reasons --apply          # writes the flags to Supabase
    python -m backend.scripts.rto_reasons --site spidle --json

Reads weekly_progress (the stored video analysis) and payments; makes no model calls. Writing follows
site_store.sync_system_flags: a flag a person resolved stays resolved, a status a person set is kept.
"""
import argparse
import json
import sys

from backend.config import settings
from backend.services.summary_service import summary_service


def main() -> int:
    parser = argparse.ArgumentParser(description="System flags of a site with the reason behind each.")
    parser.add_argument("--site", default="spidle", choices=list(settings.ZONES))
    parser.add_argument("--apply", action="store_true", help="Write to Supabase. Without this nothing is written.")
    parser.add_argument("--json", action="store_true", help="Print the full details of each flag")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    flags = summary_service.system_flags(args.site)
    stored = {f["dedupe_key"]: f for f in summary_service.store.list_flags(args.site, include_resolved=True)}
    print(f"{args.site}: {len(flags)} system flag(s) from the stored data")
    for f in flags:
        old = stored.get(f.dedupe_key)
        state = "NEW" if old is None else f"stored as #{old['id']} ({old.get('status') or ('resolved' if old['resolved'] else 'open')})"
        print(f"\n[{f.severity}] week {f.week} {f.type}  {f.dedupe_key}  -> {state}\n  {f.message}")
        for item in (f.details or {}).get("not_completed", []):
            print(f"    not completed ({item['kind']}): {item['item']}: {item['outstanding']}")
        if args.json:
            print(json.dumps(f.details, indent=2))
    if not args.apply:
        print("\nDRY RUN: nothing was written. Run again with --apply to write it.")
        return 0
    result = summary_service.refresh_flags(args.site)
    print(f"\nWritten: {result['open']} open, {result['kept_resolved']} kept resolved by a person, {result['closed']} closed.")
    if not result.get("details_stored", True):
        print("flags.details does not exist yet, so only the message was stored. "
              "Run supabase/migrations/20261203000001_flag_details.sql, then run this again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
