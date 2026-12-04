"""
Site, payment and week views built from the Supabase tables. Shared by the REST API
(backend/routers/sites.py) and the Telegram bot, so both always show the same figures.

Reads only stored rows: no model calls. Missing data raises NotFound; nothing is filled in.
"""
import datetime
from typing import Dict, List, Optional

from backend.config import settings
from backend.services.anomaly_service import detect, points_from_rows
from backend.services.confidence_service import Confidence, ConfidenceReason
from backend.services.payment_service import WeekPayment, formula_text
from backend.services.rto_reason_service import detect_with_reasons
from backend.services.site_store import SiteStore, site_store, terms_from_site

ANOMALY_TYPES = ("velocity", "payment_mismatch")


class NotFound(LookupError):
    """The site or week does not exist in the stored data."""


def confidence_out(score: int, reasons: List[dict]) -> dict:
    c = Confidence(score=int(score), reasons=[ConfidenceReason(**r) for r in reasons or []])
    return {"score": c.score, "headline": c.headline, "reasons": [r.as_dict() for r in c.reasons]}


def _flag_out(f: dict) -> dict:
    return {**f, "created_at": str(f["created_at"])}


class SummaryService:
    def __init__(self, store: SiteStore = site_store):
        self.store = store

    def _site(self, site_id: str) -> dict:
        site = self.store.get_site(site_id)
        if site is None:
            raise NotFound(f"Unknown site '{site_id}'. Known sites: {', '.join(s['id'] for s in self.store.list_sites())}")
        return site

    # ---- anomaly refresh -------------------------------------------------------------------
    def zone_readings(self, site_id: str, camera_id: str) -> List[dict]:
        """
        A zone's progress is the reading of the camera that covers it (the dashboard's per-zone view).
        One row per stored week that has a reading from that camera, oldest first.
        """
        out = []
        for r in self.store.list_progress(site_id, with_raw=True):
            raw = r.get("raw") or {}
            reading = next((x for x in raw.get("readings", []) if x.get("camera_id") == camera_id), None)
            pct = (reading or {}).get("measurement", {}).get("clearance_percent")
            if pct is None:
                continue
            included = (raw.get("arbitration") or {}).get("included_cameras")
            out.append({"week": r["week"], "date": str(r["date"]), "percent": float(pct),
                        "camera_label": reading.get("camera_label") or camera_id,
                        "counted": included is None or camera_id in included})
        return out

    def refresh_flags(self, site_id: str) -> dict:
        """Recompute this site's system flags from the stored weeks and payments, and store them."""
        return self.store.sync_system_flags(site_id, [f.as_row(site_id) for f in self.system_flags(site_id)])

    def system_flags(self, site_id: str) -> list:
        """The system flags the stored data gives now. Reads only; nothing is written."""
        site = self._site(site_id)
        payments, terms = self.store.list_payments(site_id), terms_from_site(site)
        if site_id in settings.RTO_REASON_SITES:
            return detect_with_reasons(site, self.store.list_progress(site_id, with_raw=True), payments, terms)
        return detect(site_id, points_from_rows(self.store.list_progress(site_id)), payments, terms)

    # ---- why an RTO is called ----------------------------------------------------------------
    def rto_call(self, site_id: str) -> dict:
        """The site's open flags as one answer: is an RTO needed, and exactly why."""
        site = self._site(site_id)
        progress = self.store.list_progress(site_id)
        latest = progress[-1] if progress else None
        # Until flags.details exists in the table, the same details are computed from the stored weeks.
        computed = ({f.dedupe_key: f.details for f in self.system_flags(site_id)}
                    if site_id in settings.RTO_REASON_SITES else {})
        reasons = []
        for f in sorted(self.store.list_flags(site_id), key=lambda f: (f.get("week") or 0, f["id"])):
            d = f.get("details") or computed.get(f.get("dedupe_key")) or {}
            reasons.append({
                "flag_id": f["id"], "week": f.get("week"), "type": f["type"], "severity": f["severity"],
                "status": f.get("status") or "open", "source": f["source"],
                "rule": d.get("rule") or (f["type"] if f["source"] != "system" else None),
                "why": f["message"], "not_completed": d.get("not_completed") or [],
                "evidence": d.get("evidence") or [], "measured": d.get("measured"),
                "thresholds": d.get("thresholds"), "payment": d.get("payment"), "action": d.get("action"),
            })
        return {
            "site_id": site_id, "site_name": site["name"],
            "call_rto": any(r["severity"] in ("warning", "critical") for r in reasons),
            "as_of_week": latest["week"] if latest else None,
            "as_of_date": str(latest["date"]) if latest else None,
            "progress_percent": float(latest["progress_percent"]) if latest else None,
            "reasons": reasons,
        }

    # ---- sites ------------------------------------------------------------------------------
    def sites(self, site_ids: Optional[List[str]] = None) -> List[dict]:
        out = []
        for site in self.store.list_sites():
            if site_ids is not None and site["id"] not in site_ids:
                continue
            progress = self.store.list_progress(site["id"])
            payments = self.store.list_payments(site["id"])
            flags = self.store.list_flags(site["id"])
            latest = progress[-1] if progress else None
            amounts = [float(p["amount"]) for p in payments if p.get("amount") is not None]
            counts: Dict[str, int] = {}
            for f in flags:
                counts[f["severity"]] = counts.get(f["severity"], 0) + 1
            out.append({
                **{k: site.get(k) for k in ("id", "name", "description", "use_case", "payment_unit", "currency",
                                            "area_is_placeholder")},
                "rate_per_unit": float(site["rate_per_unit"]),
                "area_m2": None if site.get("area_m2") is None else float(site["area_m2"]),
                "excavation_depth_m": None if site.get("excavation_depth_m") is None else float(site["excavation_depth_m"]),
                "start_date": None if site.get("start_date") is None else str(site["start_date"]),
                "end_date": None if site.get("end_date") is None else str(site["end_date"]),
                "weeks_measured": len(progress),
                "latest": None if latest is None else {
                    "week": latest["week"], "date": str(latest["date"]),
                    "progress_percent": float(latest["progress_percent"]),
                    "delta_percent": float(latest["delta_percent"]),
                    "confidence": confidence_out(latest["confidence_score"], latest["confidence_reasons"]),
                },
                "open_flags": counts,
                "total_amount": round(sum(amounts), 2) if amounts else None,
            })
        return out

    # ---- payments ---------------------------------------------------------------------------
    def payments(self, site_id: str) -> dict:
        site = self._site(site_id)
        terms = terms_from_site(site)
        progress = {p["week"]: p for p in self.store.list_progress(site_id)}
        flags_by_week: Dict[int, List[dict]] = {}
        for f in self.store.list_flags(site_id):
            if f.get("week") is not None:
                flags_by_week.setdefault(f["week"], []).append(f)

        rows, by_status = [], {}
        total_q = total_a = 0.0
        unmeasured = 0
        for pay in self.store.list_payments(site_id):
            wp = progress.get(pay["week"])
            if wp is None:
                continue
            rows.append(self._payment_row(pay, wp, terms, flags_by_week.get(pay["week"], [])))
            if pay.get("amount") is None:
                unmeasured += 1
            else:
                total_q += float(pay["quantity"])
                total_a += float(pay["amount"])
                by_status[pay["status"]] = round(by_status.get(pay["status"], 0.0) + float(pay["amount"]), 2)
        measured = len(rows) - unmeasured
        return {
            "site_id": site_id, "unit": terms.unit, "rate_per_unit": terms.rate, "currency": terms.currency,
            "area_m2": terms.area_m2, "area_is_placeholder": terms.area_is_placeholder,
            "rows": rows,
            "totals": {"weeks": len(rows), "unmeasured_weeks": unmeasured,
                       "quantity": round(total_q, 2) if measured else None,
                       "amount": round(total_a, 2) if measured else None,
                       "by_status": by_status, "unit": terms.unit, "currency": terms.currency},
        }

    def _payment_row(self, pay: dict, wp: dict, terms, flags: List[dict]) -> dict:
        num = lambda v: None if v is None else float(v)
        as_week = WeekPayment(week=pay["week"], date=str(wp["date"]), progress_percent=float(wp["progress_percent"]),
                              delta_percent=float(wp["delta_percent"]), payable_percent=0.0,
                              quantity=num(pay.get("quantity")), unit=pay["unit"], rate=float(pay["rate"]),
                              amount=num(pay.get("amount")), currency=pay["currency"])
        return {
            "week": pay["week"], "date": str(wp["date"]),
            "progress_percent": float(wp["progress_percent"]), "delta_percent": float(wp["delta_percent"]),
            "quantity": as_week.quantity, "unit": pay["unit"], "rate": as_week.rate, "amount": as_week.amount,
            "currency": pay["currency"], "formula": formula_text(as_week, terms),
            "status": pay["status"],
            "issued_at": None if pay.get("issued_at") is None else str(pay["issued_at"]),
            "acknowledged_by": pay.get("acknowledged_by"),
            "acknowledged_by_name": pay.get("acknowledged_by_name"),
            "acknowledged_at": None if pay.get("acknowledged_at") is None else str(pay["acknowledged_at"]),
            "confidence": confidence_out(wp["confidence_score"], wp["confidence_reasons"]),
            "anomaly": any(f["type"] in ANOMALY_TYPES for f in flags),
            "flags": [_flag_out(f) for f in flags],
        }

    # ---- one week ---------------------------------------------------------------------------
    def week(self, site_id: str, week: int) -> dict:
        site = self._site(site_id)
        wp = self.store.get_progress(site_id, week)
        if wp is None:
            raise NotFound(f"Week {week} of '{site_id}' has not been measured.")
        pay = self.store.get_payment(site_id, week)
        if pay is None:
            raise NotFound(f"No payment row for week {week} of '{site_id}'. Run the seed script.")
        flags = self.store.list_flags(site_id, week=week)
        prev = self.store.get_progress(site_id, week - 1) if week > 1 else None
        date = datetime.date.fromisoformat(str(wp["date"]))
        start = date if prev is None else datetime.date.fromisoformat(str(prev["date"])) + datetime.timedelta(days=1)

        raw = wp.get("raw") or {}
        arb = raw.get("arbitration", {})
        included = set(arb.get("included_cameras", []))
        cameras = [{
            "camera_id": r["camera_id"], "camera_label": r["camera_label"], "included": r["camera_id"] in included,
            "clearance_percent": r.get("measurement", {}).get("clearance_percent"),
            "evidence": r.get("measurement", {}).get("evidence"),
            "change_since_previous_week": r.get("measurement", {}).get("change_since_previous_week"),
            "frame_url": r.get("frame_url"),
        } for r in raw.get("readings", [])]

        return {
            "site_id": site_id, "site_name": site["name"], "week": week, "date": str(date),
            "period_start": str(start), "period_end": str(date),
            "progress_percent": float(wp["progress_percent"]), "delta_percent": float(wp["delta_percent"]),
            "verdict": wp["verdict"], "summary": wp["summary"], "arbiter_reasoning": arb.get("reasoning", ""),
            "confidence": confidence_out(wp["confidence_score"], wp["confidence_reasons"]),
            "payment": self._payment_row(pay, wp, terms_from_site(site), flags),
            "flags": [_flag_out(f) for f in flags],
            "cameras": cameras,
        }


summary_service = SummaryService()
