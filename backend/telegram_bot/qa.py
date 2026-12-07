"""
Free-text questions from the Lead RTO, answered by Gemini from ONE site's stored data only.

Scoping: the context is built for the selected site only (the site named in the question, else the
one last opened in the bot), so answers can never mix sites up. The model is told the site's name
and that the JSON is all it may use; anything missing is "not measured".

Cost: the cheap model (BOT_QA_MODEL), a small context (the last BOT_QA_MAX_WEEKS weeks plus any week
the question names, per-zone camera readings for those weeks, open flags only), answers capped at
BOT_QA_MAX_OUTPUT_TOKENS, and one ai_queries row per question with the token counts.
The Gemini key comes only from GEMINI_API_KEY in the environment.
"""
import json
import logging
import re
import time
from typing import List, Optional

from google import genai
from google.genai import types

from backend.config import settings
from backend.services.summary_service import SummaryService
from backend.services.volumetric_service import VolumetricsNotBuilt, get_volumetrics

log = logging.getLogger(__name__)

INSTRUCTION = """You answer questions from the Lead RTO (the client's site supervisor) in a private
Telegram chat, about ONE construction site: {site}. Use ONLY the JSON data supplied; it is about
{site} and nothing else. Never mention or guess about any other site.

Rules:
- Never invent, estimate or extrapolate a number, date, name or event. Quote figures exactly as given.
- If the data does not contain the answer, reply exactly: "not measured" and, in one short sentence,
  say what is missing.
- No forecasts or predictions ("when will it finish?" -> "not measured: the data has no forecast").
- Progress is percent cleared/demolished since the camera baseline. A zone's progress is the reading
  of the camera covering it (zones.readings); a zone with no camera has no progress figure.
- You have no payment data: payment or claim questions get "not measured here: tap /finance for the monthly claim".
- Mention the confidence score and its reasons when a figure rests on a week with confidence below 80%.
- Be brief: lead with the answer (the number first), then at most 2 short lines of context.
  Plain text, no markdown, no tables, no preamble like "Based on the data"."""


def _weeks_named(question: str) -> List[int]:
    return [int(n) for n in re.findall(r"(?i)\b(?:week|wk|w)\s*(\d{1,3})\b", question)]


def site_context(summaries: SummaryService, site_id: str, question: str = "") -> dict:
    """Everything the model may use, for one site, kept small."""
    store = summaries.store
    [site] = summaries.sites([site_id])
    rows = summaries.payments(site_id)["rows"]           # one row per week with confidence and flags
    named = set(_weeks_named(question))
    recent = {r["week"] for r in rows[-settings.BOT_QA_MAX_WEEKS:]}
    keep = recent | named
    weeks = [{
        "week": r["week"], "date": r["date"], "progress_percent": r["progress_percent"],
        "change_pts": r["delta_percent"], "confidence": r["confidence"]["score"],
        "confidence_reasons": [x["message"] for x in r["confidence"]["reasons"]],
    } for r in rows if r["week"] in keep]

    zones = []
    for z in store.list_zones(site_id):
        entry = {"zone": z["name"], "id": z["id"]}
        if z.get("camera_id"):
            entry["camera"] = z["camera_id"]
            entry["readings"] = [{"week": x["week"], "progress_percent": x["percent"], "counted_in_site_figure": x["counted"]}
                                 for x in summaries.zone_readings(site_id, z["camera_id"]) if x["week"] in keep]
        else:
            entry["readings"] = "not measured (no camera covers this zone)"
        zones.append(entry)

    flags = [{
        "id": f["id"], "week": f.get("week"), "zone": f.get("zone_id"), "type": f["type"], "status": f.get("status"),
        "message": f["message"][:200], "deferred_until": f.get("deferred_until"),
        "dispute_reason": f.get("dispute_reason"), "rto_corrected_value": f.get("corrected_value"),
    } for f in store.list_flags(site_id) if f["type"] != "payment_mismatch"][:15]

    ctx = {
        "site": {k: site[k] for k in ("id", "name", "description", "start_date", "end_date")},
        "weeks_included": f"the last {len(recent)} measured weeks" + (f" plus weeks {sorted(named - recent)}" if named - recent else ""),
        "weeks": weeks,
        "zones": zones,
        "open_flags": flags,
    }
    if site_id in ("huntington", "civil"):
        try:
            vdata = get_volumetrics(site_id)
            ctx["optical_dem_volumetrics"] = {
                "calibration_mode": vdata["calibration_mode"],
                "calibration_disclosure": vdata["calibration_disclosure"],
                "milestones": [{
                    "week": m["milestone_index"],
                    "code": m["code"],
                    "date": m["date"],
                    "active_pit_area_m2": m.get("active_pit_area_m2"),
                    "weekly_cut_m3": m["weekly_cut_m3"],
                    "weekly_fill_m3": m["weekly_fill_m3"],
                    "cum_net_excavated_m3": m["cum_net_excavated_m3"],
                    "ci_band_m3": [m["ci_low_m3"], m["ci_high_m3"]],
                    "ci_pct": m["ci_pct"],
                    "max_depth_below_datum_m": m.get("max_depth_below_datum_m"),
                    "wall_toe_north_z_m": m.get("wall_toe_north_z_m"),
                    "wall_toe_west_south_z_m": m.get("wall_toe_west_south_z_m"),
                } for m in vdata["milestones"]],
            }
        except VolumetricsNotBuilt:
            pass
    return ctx


def _log(summaries: SummaryService, row: dict) -> None:
    try:
        summaries.store.add_ai_query(row)
    except Exception:
        log.warning("Could not log the AI query", exc_info=True)


async def answer(summaries: SummaryService, site_id: str, question: str, user_id: Optional[int] = None) -> str:
    if not settings.GEMINI_API_KEY:
        return "Typed questions are not set up on this server (no GEMINI_API_KEY). Use /help for commands."
    question = question[:500]
    [site] = summaries.sites([site_id])
    context = json.dumps(site_context(summaries, site_id, question), ensure_ascii=False, default=str)
    client = genai.Client(api_key=settings.GEMINI_API_KEY, http_options=types.HttpOptions(
        timeout=settings.BOT_QA_TIMEOUT_SECONDS * 1000, retry_options=types.HttpRetryOptions(attempts=1)))
    config = types.GenerateContentConfig(system_instruction=INSTRUCTION.format(site=site["name"]), temperature=0.0,
                                         max_output_tokens=settings.BOT_QA_MAX_OUTPUT_TOKENS)
    errors, billing = [], False
    for model in [settings.BOT_QA_MODEL, *settings.BOT_QA_FALLBACK_MODELS]:
        started = time.monotonic()
        base = {"site_id": site_id, "telegram_user_id": user_id, "model": model, "question": question}
        try:
            resp = await client.aio.models.generate_content(
                model=model, contents=f"SITE DATA for {site['name']} (JSON):\n{context}\n\nQUESTION:\n{question}",
                config=config)
        except Exception as exc:  # overloaded, timed out, out of credit: log it and try the next model
            log.warning("Gemini %s failed: %s", model, str(exc)[:200])
            errors.append(f"{model}: {type(exc).__name__}")
            billing = billing or "credits are depleted" in str(exc) or str(exc).startswith("402")
            _log(summaries, {**base, "ok": False, "error": str(exc)[:300],
                             "latency_ms": int((time.monotonic() - started) * 1000)})
            continue
        u = resp.usage_metadata
        _log(summaries, {**base, "ok": True, "latency_ms": int((time.monotonic() - started) * 1000),
                         "prompt_tokens": getattr(u, "prompt_token_count", None),
                         "output_tokens": getattr(u, "candidates_token_count", None),
                         "total_tokens": getattr(u, "total_token_count", None)})
        text = (resp.text or "").strip()
        return text or "not measured"
    log.error("Every Gemini model failed: %s", "; ".join(errors))
    if billing:
        return "Typed questions are off: the Gemini account has run out of credit. /status and /flags still work."
    return "I could not answer that right now (the AI service is busy). /status and /flags still work."
