"""
Add (or remove) the one seeded demo issue: Zone 4 (Huntington), Week 11, "Raised by you" on Insights.

    python -m backend.scripts.seed_site_issue            # add it (skipped if it is already there)
    python -m backend.scripts.seed_site_issue --remove   # remove it and its photo

The row is marked seeded = true and source = 'seed', so it is never mistaken for a real report. Its photo is
a placeholder: a synthetic render of the Zone 4 pit (docs/images/huntington/S09_rgb.png), stored in the
private site-photos bucket like any photo sent from site.

Needs supabase/migrations/20261210000001_site_issues.sql. Run it before `demo_checkpoint save`, otherwise a
restore removes it (the restore removes every upload added after the checkpoint).
"""
import argparse
import sys
from pathlib import Path

from backend.services.site_store import SiteStore

SITE = "huntington"
WEEK, WEEK_DATE = 11, "2026-12-15"
CREATED_AT = "2026-12-15T10:42:00+08:00"
COMMENT = "AI shows 96% but only one camera covers this zone, so progress was checked on site."
PHOTO = Path(__file__).resolve().parents[2] / "docs" / "images" / "huntington" / "S09_rgb.png"
PHOTO_PATH = f"{SITE}/issues/seed-week{WEEK}.png"


def add(store: SiteStore) -> None:
    if any(r.get("seeded") for r in store.list_issues(SITE, [WEEK])):
        print("The seeded issue is already there. Nothing changed.")
        return
    data = PHOTO.read_bytes()
    store.remove_photos([PHOTO_PATH])                  # a leftover file from an earlier seed
    store.put_photo(PHOTO_PATH, data, "image/png")
    row = store.add_upload({
        "site_id": SITE, "note": COMMENT, "storage_path": PHOTO_PATH, "mime_type": "image/png", "size_bytes": len(data),
        "uploaded_by_name": "Lead RTO", "source": "seed", "seeded": True,
        "week": WEEK, "week_date": WEEK_DATE, "created_at": CREATED_AT,
    })
    print(f"Added seeded issue #{row['id']}: Zone 4, Week {WEEK}, 15 Dec 2026 10:42.")


def remove(store: SiteStore) -> None:
    rows = store.delete_seeded_issues()
    store.remove_photos([r.get("storage_path") for r in rows])
    print(f"Removed {len(rows)} seeded issue(s)." if rows else "No seeded issue to remove.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--remove", action="store_true", help="remove the seeded issue and its photo")
    args = ap.parse_args(argv)
    store = SiteStore()
    (remove if args.remove else add)(store)
    return 0


if __name__ == "__main__":
    sys.exit(main())
