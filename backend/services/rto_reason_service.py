"""
Why an RTO is called: system flags that state their reason from the stored video analysis.

Used for the sites in settings.RTO_REASON_SITES (Spidle Hall and Cambridge Hall). Pure function, no I/O and no model
calls: weekly_progress rows (with `raw`, the stored video analysis of each week) + stored payments
+ site terms in, a list of Flag out. Each flag has a full-sentence `message` and a `details` dict:

  rule           which rule fired
  thresholds     the configured limits the rule compared against
  measured       the numbers it compared
  not_completed  what is outstanding: site work ("work") and checks nobody has done ("verification")
  evidence       the video analysis text and frame of the weeks involved, quoted as stored
  payment        the payment the flag puts in question (week, amount, status)
  action         what the RTO has to do to close the flag

Rules:
  the rules of anomaly_service.detect (slowdown, stall, spike, amount, regression, low_conf,
  low_confidence, obstruction), each with the evidence of its week; a spike and a slowdown also get a full
  reasoned message, what is not completed and the action that closes the flag
  completion     the site is measured complete, or its end date is reached, while the latest video
                 analysis still shows work outstanding (dedupe_key rto:completion:<site>)
"""
from dataclasses import replace
from typing import Dict, List, Optional, Sequence

from backend.config import settings
from backend.services.anomaly_service import LOCKED_STATUSES, Flag, detect, points_from_rows
from backend.services.payment_service import SiteTerms, payment_table, quantity_for, UNIT_LABEL

DETAILS_VERSION = 1

# What the two stored readings mean on each site. `progress` is arbitration.clearance_percent,
# `ground` is measurement.surface_scraped_percent.
ITEM_LABELS = {
    "spidle": {"progress": "Structure demolished", "ground": "Ground surface cleared (in camera view)"},
    "cambridge": {"progress": "Structure demolished", "ground": "Ground surface cleared (in camera view)"},
}
DEFAULT_LABELS = {"progress": "Measured progress", "ground": "Ground surface stripped (in camera view)"}


def _money(terms: SiteTerms, amount: float) -> str:
    sym = "S$" if terms.currency == "SGD" else f"{terms.currency} "
    return f"{sym}{amount:,.2f}"


def week_analysis(row: dict) -> dict:
    """The stored video analysis of one weekly_progress row, for the cameras that counted."""
    raw = row.get("raw") or {}
    arb = raw.get("arbitration") or {}
    included = arb.get("included_cameras")
    cameras = []
    for r in raw.get("readings") or []:
        if included is not None and r.get("camera_id") not in included:
            continue
        m = r.get("measurement") or {}
        cameras.append({
            "camera_id": r.get("camera_id"), "camera_label": r.get("camera_label"),
            "timestamp": r.get("timestamp"), "frame_url": r.get("frame_url"),
            "progress_percent": m.get("clearance_percent"),
            "ground_cleared_percent": m.get("surface_scraped_percent"),
            "evidence": (m.get("evidence") or "").strip(),
            "change_since_previous_week": (m.get("change_since_previous_week") or "").strip(),
        })
    ground = [c["ground_cleared_percent"] for c in cameras if c["ground_cleared_percent"] is not None]
    return {
        "week": row["week"], "date": str(row["date"]), "progress_percent": float(row["progress_percent"]),
        "verdict": row.get("verdict") or arb.get("verdict"),
        "confidence_score": row.get("confidence_score"),
        "ground_cleared_percent": round(sum(ground) / len(ground), 1) if ground else None,
        "cameras": cameras,
    }


def _evidence(a: dict) -> List[dict]:
    """One entry per camera that counted, quoting the analysis text as stored."""
    return [{"week": a["week"], "date": a["date"], "camera_id": c["camera_id"], "camera_label": c["camera_label"],
             "frame_url": c["frame_url"], "evidence": c["evidence"],
             "change_since_previous_week": c["change_since_previous_week"]} for c in a["cameras"]]


def _quote(a: dict, field: str) -> str:
    text = " ".join(c[field] for c in a["cameras"] if c[field])
    return f' Video analysis, week {a["week"]}: "{text}"' if text else ""


def _single_camera(a: dict) -> bool:
    return a["verdict"] == "SINGLE_SOURCE" or len(a["cameras"]) == 1


def _cross_check_item() -> dict:
    return {"kind": "verification", "item": "Independent check of the reading",
            "outstanding": "One camera only: no second view has confirmed this reading."}


def _payment(week: int, payments: Dict[int, dict], table: dict) -> Optional[dict]:
    row = table.get(week)
    if row is None:
        return None
    stored = payments.get(week) or {}
    amount = stored.get("amount", row.amount)
    return {"week": week, "amount": None if amount is None else float(amount),
            "quantity": row.quantity, "unit": row.unit, "status": stored.get("status", "draft")}


def _kind(flag: Flag) -> str:
    parts = flag.dedupe_key.split(":")
    # obstruction:<site>:<week> and low_confidence:<site>:<week> carry the rule first; the others second
    return parts[0] if flag.type in ("obstruction", "low_confidence") else parts[1]


def _spike(flag: Flag, a: dict, prev: Optional[dict], pay: Optional[dict], terms: SiteTerms) -> Flag:
    s = settings
    before = prev["progress_percent"] if prev else 0.0
    gain = round(a["progress_percent"] - before, 2)
    since = f"{before:.1f}% (week {prev['week']}, {prev['date']})" if prev else "the 0.0% baseline"
    single = _single_camera(a)
    not_completed = [{"kind": "verification", "item": "Check of the jump against the frames or on site",
                      "outstanding": f"The {gain:+.1f} pts jump has not been confirmed by a person."}]
    if single:
        not_completed.append(_cross_check_item())
    paying = ""
    if pay and pay["amount"]:
        paying = (f" {_money(terms, pay['amount'])} payable ({pay['status']}) rests on "
                  + ("one camera with no cross-check." if single else "this reading."))
    message = (f"Progress jumped {gain:+.1f} pts in one week, from {since} to {a['progress_percent']:.1f}% "
               f"(week {a['week']}, {a['date']}); a jump of {s.ANOMALY_SPIKE_PTS:.0f} pts or more is checked before payment."
               f"{paying}{_quote(a, 'change_since_previous_week')}"
               " Not completed: a check of the jump against the frames or on site.")
    details = {
        "version": DETAILS_VERSION, "rule": "spike",
        "thresholds": {"spike_pts": s.ANOMALY_SPIKE_PTS},
        "measured": {"gain_pts": gain, "from_percent": before, "to_percent": a["progress_percent"],
                     "from_week": prev["week"] if prev else None, "to_week": a["week"],
                     "confidence_score": a["confidence_score"], "verdict": a["verdict"]},
        "not_completed": not_completed,
        "evidence": (_evidence(prev) if prev else []) + _evidence(a),
        "payment": pay,
        "action": f"Compare the week {prev['week'] if prev else a['week']} and week {a['week']} frames or inspect on site, "
                  "then resolve the flag, or dispute it with the corrected percentage.",
    }
    return replace(flag, message=message, details=details)


def _slowdown(flag: Flag, site_id: str, a: dict, prev: Optional[dict], window: List[dict], gains: Dict[int, float],
              pay: Optional[dict], terms: SiteTerms) -> Flag:
    """`window` are the analyses of the weeks the pace was taken over; `gains` is the gain of each week."""
    s = settings
    labels = ITEM_LABELS.get(site_id, DEFAULT_LABELS)
    gain = round(gains[a["week"]], 2)
    pace = round(sum(max(0.0, gains[w["week"]]) for w in window) / len(window), 2)
    span = f"weeks {window[0]['week']}-{window[-1]['week']}" if len(window) > 1 else f"week {window[0]['week']}"
    left = round(100.0 - a["progress_percent"], 2)
    qty = quantity_for(left, terms)
    size = f" (about {qty:,.0f} {UNIT_LABEL[terms.unit]})" if qty is not None else ""
    not_completed = [
        {"kind": "work", "item": labels["progress"], "measured_percent": a["progress_percent"],
         "required_percent": s.ANOMALY_COMPLETE_PCT, "outstanding_quantity": qty, "unit": terms.unit,
         "outstanding": f"{left:.1f}% still to do{size}."},
        {"kind": "verification", "item": "Reason for the slower week",
         "outstanding": "No person has recorded why work slowed this week."},
    ]
    if _single_camera(a):
        not_completed.append(_cross_check_item())
    message = (f"Progress slowed to {gain:+.1f} pts in week {a['week']} ({a['date']}), at {a['progress_percent']:.1f}%, "
               f"against a pace of {pace:+.1f} pts/week over {span}; a week below "
               f"{s.ANOMALY_SLOWDOWN_RATIO * 100:.0f}% of the pace is flagged."
               f"{_quote(a, 'change_since_previous_week')}"
               f" Not completed: {labels['progress'].lower()}, {left:.1f}% still to do; the reason for the slower week.")
    details = {
        "version": DETAILS_VERSION, "rule": "slowdown",
        "thresholds": {"slowdown_ratio": s.ANOMALY_SLOWDOWN_RATIO, "trailing_weeks": s.ANOMALY_TRAILING_WEEKS,
                       "min_pace_pts": s.ANOMALY_MIN_PACE_PTS},
        "measured": {"gain_pts": gain, "pace_pts_per_week": pace,
                     "pace_weeks": [{"week": w["week"], "gain_pts": round(gains[w["week"]], 2)} for w in window],
                     "from_percent": prev["progress_percent"] if prev else 0.0, "to_percent": a["progress_percent"],
                     "from_week": prev["week"] if prev else None, "to_week": a["week"],
                     "confidence_score": a["confidence_score"], "verdict": a["verdict"]},
        "not_completed": not_completed,
        "evidence": (_evidence(prev) if prev else []) + _evidence(a),
        "payment": pay,
        "action": "Confirm on site why work slowed, then resolve the flag with the reason, "
                  "or dispute it with the corrected percentage if the reading is wrong.",
    }
    return replace(flag, message=message, details=details)


def _completion(site: dict, analyses: List[dict], payments: Dict[int, dict], table: dict,
                terms: SiteTerms) -> Optional[Flag]:
    s = settings
    site_id = site["id"]
    labels = ITEM_LABELS.get(site_id, DEFAULT_LABELS)
    latest = analyses[-1]
    complete = latest["progress_percent"] >= s.ANOMALY_COMPLETE_PCT
    end_date = None if site.get("end_date") is None else str(site["end_date"])
    end_reached = end_date is not None and latest["date"] >= end_date
    if not complete and not end_reached:
        return None

    # The run of weeks, up to the latest, in which the site has been measured complete.
    run = []
    for a in reversed(analyses):
        if a["progress_percent"] < s.ANOMALY_COMPLETE_PCT:
            break
        run.insert(0, a)

    not_completed = []
    if not complete:
        left = round(100.0 - latest["progress_percent"], 2)
        qty = quantity_for(left, terms)
        size = f" (about {qty:,.0f} {UNIT_LABEL[terms.unit]})" if qty is not None else ""
        not_completed.append({
            "kind": "work", "item": labels["progress"], "measured_percent": latest["progress_percent"],
            "required_percent": s.ANOMALY_COMPLETE_PCT, "outstanding_quantity": qty, "unit": terms.unit,
            "outstanding": f"{left:.1f}% still to do{size}."})
    ground = latest["ground_cleared_percent"]
    if ground is not None and ground < s.RTO_GROUND_CLEARED_PCT:
        history = [a for a in (run or [latest]) if a["ground_cleared_percent"] is not None]
        trail = ""
        if len(history) > 1:
            trail = (f"; weeks {history[0]['week']}-{history[-1]['week']} read "
                     + ", ".join(f"{a['ground_cleared_percent']:.1f}%" for a in history))
        not_completed.append({
            "kind": "work", "item": labels["ground"], "measured_percent": ground,
            "required_percent": s.RTO_GROUND_CLEARED_PCT,
            "readings": [{"week": a["week"], "percent": a["ground_cleared_percent"]} for a in history],
            "outstanding": f"{ground:.1f}% against the {s.RTO_GROUND_CLEARED_PCT:.0f}% needed{trail}."})
    if not not_completed:
        return None
    single = _single_camera(latest)
    if single:
        not_completed.append(_cross_check_item())

    flag_week = run[0] if complete else latest
    pay = _payment(flag_week["week"], payments, table)
    locked = bool(pay) and pay["status"] in LOCKED_STATUSES
    work = [i for i in not_completed if i["kind"] == "work"]
    listing = " ".join(f"{i['item']}: {i['outstanding']}" for i in work)

    if complete:
        opening = (f"Measured {latest['progress_percent']:.1f}% complete since week {flag_week['week']} ({flag_week['date']}), "
                   f"but the latest video analysis (week {latest['week']}, {latest['date']}) does not show a finished site.")
    else:
        opening = (f"The site end date ({end_date}) is reached and the latest video analysis "
                   f"(week {latest['week']}, {latest['date']}) shows the work is not finished.")
    if complete and end_reached:
        opening += f" The site end date ({end_date}) is reached."
    closing = " One camera only, no cross-check." if single else ""
    if pay and pay["amount"]:
        closing += (f" {_money(terms, pay['amount'])} for week {pay['week']} is already {pay['status']}: inspect on site."
                    if locked else
                    f" Confirm on site before {_money(terms, pay['amount'])} for week {pay['week']} ({pay['status']}) is issued.")
    else:
        closing += " Confirm on site before the site is accepted as complete."
    message = f"{opening} Not completed: {listing}{_quote(latest, 'evidence')}{closing}"

    details = {
        "version": DETAILS_VERSION, "rule": "completion",
        "thresholds": {"complete_percent": s.ANOMALY_COMPLETE_PCT, "ground_cleared_percent": s.RTO_GROUND_CLEARED_PCT},
        "measured": {"progress_percent": latest["progress_percent"], "ground_cleared_percent": ground,
                     "complete_since_week": flag_week["week"] if complete else None,
                     "as_of_week": latest["week"], "as_of_date": latest["date"],
                     "end_date": end_date, "end_date_reached": end_reached,
                     "confidence_score": latest["confidence_score"], "verdict": latest["verdict"]},
        "not_completed": not_completed,
        "evidence": (_evidence(flag_week) if flag_week is not latest else []) + _evidence(latest),
        "payment": pay,
        "action": "Inspect the site. Resolve the flag when the outstanding items are done, defer it with a date "
                  "if the work is scheduled, or dispute it with the corrected percentage.",
    }
    return Flag("payment_mismatch", "critical" if locked else "warning", flag_week["week"], message,
                f"rto:completion:{site_id}", details)


def detect_with_reasons(site: dict, rows: Sequence[dict], payments: Sequence[dict], terms: SiteTerms) -> List[Flag]:
    """`site` is the sites row; `rows` are its weekly_progress rows including `raw`."""
    site_id = site["id"]
    rows = sorted((r for r in rows if r.get("zone_id") is None), key=lambda r: r["week"])
    if not rows:
        return []
    analyses = [week_analysis(r) for r in rows]
    by_week = {a["week"]: a for a in analyses}
    index = {a["week"]: i for i, a in enumerate(analyses)}
    table = {p.week: p for p in payment_table([(a["week"], a["date"], a["progress_percent"]) for a in analyses], terms)}
    stored = {p["week"]: p for p in payments}
    gains = {week: row.delta_percent for week, row in table.items()}

    flags: List[Flag] = []
    for f in detect(site_id, points_from_rows(rows), payments, terms):
        a = by_week[f.week]
        kind = _kind(f)
        prev = analyses[index[f.week] - 1] if index[f.week] else None
        if kind == "spike":
            flags.append(_spike(f, a, prev, _payment(f.week, stored, table), terms))
        elif kind == "slowdown":
            window = analyses[index[f.week] - settings.ANOMALY_TRAILING_WEEKS:index[f.week]]
            flags.append(_slowdown(f, site_id, a, prev, window, gains, _payment(f.week, stored, table), terms))
        else:
            flags.append(replace(f, details={
                "version": DETAILS_VERSION, "rule": kind,
                "measured": {"progress_percent": a["progress_percent"], "confidence_score": a["confidence_score"],
                             "verdict": a["verdict"]},
                "not_completed": [], "evidence": _evidence(a), "payment": _payment(f.week, stored, table)}))

    done = _completion(site, analyses, stored, table, terms)
    if done is not None:
        flags.append(done)
    return sorted(flags, key=lambda f: (f.week, f.type, f.dedupe_key))
