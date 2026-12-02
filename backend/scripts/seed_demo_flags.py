"""
Demo flags for walking through the Lead RTO flow: open flags on Spidle and Civil, in specific zones,
covering every reason (low AI confidence, camera blocked, too fast, too slow, debris not cleared).

    python -m backend.scripts.seed_demo_flags            # add them, or reset them to open
    python -m backend.scripts.seed_demo_flags --remove   # close them (marked "demo cleanup")

- Every demo flag's message ends in "(demo)" and its dedupe_key starts with "demo:", so it is never
  mistaken for a measurement and recomputed system flags never touch it.
- It also recomputes each site's real system flags (as seed_supabase does), which adds the
  "low AI confidence" flags for any week at or below ANOMALY_LOW_CONFIDENCE.
- Running it again puts the demo flags back to open. Their history (flag_events) and photos stay:
  both are append-only by design.
"""
import argparse

from backend.services.site_store import site_store
from backend.services.summary_service import SummaryService

DEMO = [
    # site, n, zone, type, severity, message
    ("spidle", 1, "spidle-z1", "velocity", "warning",
     "Progress jumped +38.0 pts in one week in zone 1. Check the frames before accepting it (demo)."),
    ("spidle", 2, "spidle-z2", "low_confidence", "warning",
     "AI confidence was 55% this week in zone 2. Main reason: dust cloud over the demolition face (demo)."),
    ("spidle", 3, "spidle-z4", "debris", "warning",
     "Debris not cleared: brick and roof sheeting piled at the north gate after demolition (demo)."),
    ("civil", 1, "civil-z1", "velocity", "warning",
     "Progress slowed to +0.3 pts this week in zone 1, against a pace of 2.0 pts/week (demo)."),
    ("civil", 2, "civil-z2", "obstruction", "info",
     "Camera 2: view blocked by a parked excavator; the zone 2 reading was not counted (demo)."),
    ("civil", 3, "civil-z3", "debris", "warning",
     "Debris not cleared: concrete rubble and timber left along the east boundary (demo)."),
]

RESET = {"status": "open", "dispute_reason": None, "corrected_value": None, "deferred_until": None,
         "defer_reason": None, "resolution_note": None, "resolved_by": None, "resolved_at": None,
         "status_changed_by": None, "status_changed_at": None}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--remove", action="store_true", help="close the demo flags instead of adding them")
    args = ap.parse_args()
    db = site_store.db
    known_zones = {z["id"] for s in ("spidle", "civil") for z in site_store.list_zones(s)}

    if args.remove:
        rows = db.table("flags").update({"status": "resolved", "status_changed_by": "demo cleanup"}) \
            .like("dedupe_key", "demo:%").neq("status", "resolved").execute().data
        print(f"Closed {len(rows)} demo flags.")
        return

    svc = SummaryService(site_store)
    for site in site_store.list_sites():
        print(f"  {site['id']}: system flags {svc.refresh_flags(site['id'])}")

    for site_id, n, zone, ftype, severity, message in DEMO:
        if zone not in known_zones:
            print(f"  skipped {site_id} #{n}: zone {zone} does not exist")
            continue
        progress = site_store.list_progress(site_id)
        week = progress[-1]["week"] if progress else None
        db.table("flags").upsert({
            "site_id": site_id, "zone_id": zone, "week": week, "type": ftype, "severity": severity,
            "message": message, "source": "system", "dedupe_key": f"demo:{site_id}:{n}", **RESET,
        }, on_conflict="dedupe_key").execute()
    demo = db.table("flags").select("id,site_id,zone_id,type,status").like("dedupe_key", "demo:%") \
        .order("id").execute().data
    print(f"{len(demo)} demo flags open:")
    for f in demo:
        print(f"  #{f['id']:<4} {f['site_id']:<7} {f['zone_id']:<10} {f['type']}")


if __name__ == "__main__":
    main()
