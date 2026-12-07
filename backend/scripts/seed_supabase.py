"""
Fills the sites / zones / cameras / weekly_progress / payments tables from the measured weeks that
are already in Supabase (week_records + timeline_manifests).

    python -m backend.scripts.seed_supabase                 # DRY RUN: reads only, prints what it would write
    python -m backend.scripts.seed_supabase --apply         # writes
    python -m backend.scripts.seed_supabase --site spidle   # one site only

Safe to repeat:
- sites and zones are only inserted when missing. After that the table is the source of truth, so an
  area or rate edited in Supabase is kept and used for the figures below.
- cameras and weekly_progress are recomputed and upserted every run.
- a payment still in 'draft' is recomputed. One already issued, acknowledged or disputed is never
  changed; if its recomputed amount now differs, a critical payment_mismatch flag is raised.
- system flags (velocity, payment mismatch, obstruction) are recomputed after the weeks are written;
  ones that no longer apply are closed, ones a person resolved stay resolved.
Nothing is deleted.

Requires the tables from supabase/migrations/ to exist.
"""
import argparse
import datetime
import json
import sys
from typing import Dict, List, Optional

from backend.config import settings
from backend.services.cloud import supabase_client
from backend.services.confidence_service import score_week
from backend.services.payment_service import SiteTerms, formula_text, payment_table, totals
from backend.services.summary_service import summary_service
from backend.services.week_store import SupabaseWeekStore

VERDICT_TEXT = {
    "SINGLE_SOURCE": "single camera",
    "CONCURRENT_AGREEMENT": "cameras agree",
    "DISPUTE": "cameras disagree",
}


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def default_site_row(site_id: str) -> dict:
    z = settings.ZONES[site_id]
    return {
        "id": z.id, "name": z.name, "description": z.description,
        "use_case": z.use_case, "payment_unit": z.payment_unit,
        "rate_per_unit": settings.DEFAULT_RATE_PER_UNIT, "currency": settings.DEFAULT_CURRENCY,
        "area_m2": z.placeholder_area_m2, "area_is_placeholder": True,
        "start_date": z.start_date, "end_date": z.end_date,
    }


def default_zone_rows(site_id: str) -> List[dict]:
    z = settings.ZONES[site_id]
    each = round(z.placeholder_area_m2 / z.placeholder_zone_count, 2)
    return [{
        "id": f"{site_id}-z{i}", "site_id": site_id, "name": f"Zone {i}",
        "area_m2": each, "area_is_placeholder": True,
        "notes": "Placeholder: equal split of the placeholder site area, not surveyed.",
    } for i in range(1, z.placeholder_zone_count + 1)]


def terms_from_row(row: dict) -> SiteTerms:
    num = lambda v: None if v is None else float(v)
    return SiteTerms(
        site_id=row["id"], unit=row["payment_unit"], rate=float(row["rate_per_unit"]),
        currency=row["currency"], area_m2=num(row.get("area_m2")),
        area_is_placeholder=bool(row.get("area_is_placeholder", True)),
        excavation_depth_m=num(row.get("excavation_depth_m")),
    )


def summary_text(week: int, date: str, pct: float, delta: float, verdict: str, score: int) -> str:
    return (f"Week {week} ({date}): {pct:.1f}% complete ({delta:+.1f} pts), "
            f"{VERDICT_TEXT.get(verdict, verdict)}, confidence {score}%.")


def plan_site(site_id: str, site_row: dict) -> dict:
    store = SupabaseWeekStore(site_id)
    manifest = store.load_manifest()
    weeks = store.list_weeks()
    if manifest is None or not weeks:
        return {"site_id": site_id, "error": "no manifest or no week records in Supabase; build the timeline first"}

    cameras = {c.id: c.label for c in manifest.cameras}
    terms = terms_from_row(site_row)
    pays = {p.week: p for p in payment_table([(w.week, w.date, w.arbitration.clearance_percent) for w in weeks], terms)}

    progress_rows, payment_rows = [], []
    for rec in weeks:
        conf = score_week(rec, cameras)
        p = pays[rec.week]
        progress_rows.append({
            "site_id": site_id, "zone_id": None, "week": rec.week, "date": rec.date,
            "progress_percent": p.progress_percent, "delta_percent": p.delta_percent,
            "quantity": p.quantity, "unit": p.unit,
            "confidence_score": conf.score, "confidence_reasons": [r.as_dict() for r in conf.reasons],
            "verdict": rec.arbitration.verdict,
            "summary": summary_text(rec.week, rec.date, p.progress_percent, p.delta_percent, rec.arbitration.verdict, conf.score),
            "raw": json.loads(rec.model_dump_json()), "updated_at": _now(),
        })
        payment_rows.append({
            "site_id": site_id, "week": rec.week, "quantity": p.quantity, "unit": p.unit,
            "rate": p.rate, "amount": p.amount, "currency": p.currency, "updated_at": _now(),
        })
    return {
        "site_id": site_id, "terms": terms, "cameras": cameras,
        "progress": progress_rows, "payments": payment_rows,
        "table": [pays[w.week] for w in weeks], "totals": totals(list(pays.values())),
    }


def print_plan(plan: dict, site_row: dict, site_is_new: bool) -> None:
    sid = plan["site_id"]
    print(f"\n=== {sid}: {site_row['name']} ===")
    if "error" in plan:
        print(f"  SKIPPED: {plan['error']}")
        return
    t: SiteTerms = plan["terms"]
    area = f"{t.area_m2:,.0f} m²" + (" (PLACEHOLDER, not surveyed)" if t.area_is_placeholder else "") if t.area_m2 else "not configured"
    print(f"  site row: {'NEW, will be inserted' if site_is_new else 'exists, kept as is'}; unit {t.unit}, "
          f"rate {t.currency} {t.rate:,.2f}, area {area}")
    print(f"  cameras: {', '.join(f'{k} ({v})' for k, v in plan['cameras'].items())}")
    print(f"  {'wk':>3} {'date':10} {'prog%':>6} {'Δ':>6} {'conf':>4}  payment")
    for row, p in zip(plan["progress"], plan["table"]):
        reasons = "; ".join(r["message"] for r in row["confidence_reasons"]) or "-"
        print(f"  {row['week']:>3} {row['date']:10} {row['progress_percent']:>6.1f} {row['delta_percent']:>+6.1f} "
              f"{row['confidence_score']:>3}%  {formula_text(p, t)}   [{reasons}]")
    tot = plan["totals"]
    if tot["amount"] is not None:
        print(f"  TOTAL: {tot['quantity']:,.2f} {tot['unit']}  =  {tot['currency']} {tot['amount']:,.2f}"
              + (f"  ({tot['unmeasured_weeks']} weeks not measurable)" if tot["unmeasured_weeks"] else ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="Fill sites, weekly_progress and payments from week_records.")
    parser.add_argument("--apply", action="store_true", help="Write to Supabase. Without this nothing is written.")
    parser.add_argument("--site", choices=list(settings.ZONES), help="Only this site")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252 (no Δ, m²)
    client = supabase_client()
    site_ids = [args.site] if args.site else list(settings.ZONES)

    try:
        existing_sites = {r["id"]: r for r in client.table("sites").select("*").in_("id", site_ids).execute().data}
    except Exception as exc:
        print(f"Cannot read the `sites` table ({str(exc)[:200]}).\n"
              "Run supabase/migrations/*.sql in the Supabase SQL Editor first.")
        if args.apply:
            return 1
        print("Dry run continues with the default site settings from backend/config.py.")
        existing_sites = {}

    plans = []
    for sid in site_ids:
        site_row = existing_sites.get(sid) or default_site_row(sid)
        plan = plan_site(sid, site_row)
        print_plan(plan, site_row, sid not in existing_sites)
        plans.append((sid, site_row, plan))

    if not args.apply:
        print("\nDRY RUN: nothing was written. Run again with --apply to write it.")
        return 0

    print("\nWriting...")
    problems = 0
    for sid, site_row, plan in plans:
        if "error" in plan:
            problems += 1
            continue
        client.table("sites").upsert(default_site_row(sid), on_conflict="id", ignore_duplicates=True).execute()
        client.table("zones").upsert(default_zone_rows(sid), on_conflict="id", ignore_duplicates=True).execute()
        client.table("cameras").upsert(
            [{"id": cid, "site_id": sid, "label": label} for cid, label in plan["cameras"].items()], on_conflict="id"
        ).execute()
        client.table("weekly_progress").upsert(plan["progress"], on_conflict="site_id,zone_id,week").execute()

        stored = {r["week"]: r for r in client.table("payments").select("week,status,amount").eq("site_id", sid).execute().data}
        drafts, locked = [], []
        for row in plan["payments"]:
            old = stored.get(row["week"])
            if old is None or old["status"] == "draft":
                drafts.append(row)
            else:
                old_amt = None if old["amount"] is None else float(old["amount"])
                if old_amt != row["amount"]:
                    locked.append(f"week {row['week']} is {old['status']} at {old_amt}, recomputed {row['amount']}")
        if drafts:
            client.table("payments").upsert(drafts, on_conflict="site_id,week").execute()
        print(f"  {sid}: {len(plan['progress'])} weekly_progress rows, {len(drafts)} draft payments written, "
              f"{len(stored) - sum(1 for r in drafts if r['week'] in stored)} issued/acknowledged left unchanged")
        for line in locked:
            print(f"    NOT CHANGED, amount differs: {line}")
        try:
            result = summary_service.refresh_flags(sid)
            print(f"    flags: {result['open']} open, {result['kept_resolved']} kept resolved by a person, "
                  f"{result['closed']} closed (no longer apply)")
        except Exception as exc:
            print(f"    flags: skipped ({exc}). Apply supabase/migrations/20261124000001_flag_updates.sql to enable.")

    print("\nChecking what is stored...")
    for sid in site_ids:
        n_prog = client.table("weekly_progress").select("id", count="exact").eq("site_id", sid).execute().count
        n_pay = client.table("payments").select("id", count="exact").eq("site_id", sid).execute().count
        n_zone = client.table("zones").select("id", count="exact").eq("site_id", sid).execute().count
        print(f"  {sid:10s} zones {n_zone}, weekly_progress {n_prog}, payments {n_pay}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
