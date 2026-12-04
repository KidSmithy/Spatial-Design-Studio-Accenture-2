"""
Free-text questions, answered by Gemini from one site's stored data only.

The model gets the site's terms, every week's progress / confidence / payment / status, and the
open flags as JSON, and is told to answer only from that. If the data does not say, the answer is
"not measured". It never sees other sites (RTOs only see the sites they are approved for).
"""
import json
import logging

from google import genai
from google.genai import types

from backend.config import settings
from backend.services.summary_service import SummaryService
from backend.services.volumetric_service import VolumetricsNotBuilt, get_volumetrics

log = logging.getLogger(__name__)

INSTRUCTION = """You answer questions from a site RTO (the client's site supervisor) in a private
Telegram chat, about ONE construction site. Use ONLY the JSON data supplied.

Rules:
- Never invent, estimate or extrapolate a number, date, name or event. Quote figures exactly as given.
- If the data does not contain the answer, reply exactly: "not measured" and, in one short sentence,
  say what is missing.
- No forecasts or predictions ("when will it finish?" -> "not measured: the data has no forecast").
- Progress is percent cleared/demolished since the camera baseline. Payment = quantity x rate.
- Mention the confidence score and its reasons when a figure rests on a week with confidence below 80%.
- Site areas marked area_is_placeholder are not surveyed; say so if the answer depends on them.
- Be brief: lead with the answer (the number first), then at most 2 short lines of context.
  Plain text, no markdown, no tables, no preamble like "Based on the data"."""


def site_context(summaries: SummaryService, site_id: str) -> dict:
    [site] = summaries.sites([site_id])
    pays = summaries.payments(site_id)
    weeks = [{
        "week": r["week"], "date": r["date"], "progress_percent": r["progress_percent"],
        "change_pts": r["delta_percent"], "payment": r["formula"],
        "confidence": r["confidence"]["score"], "confidence_reasons": [x["message"] for x in r["confidence"]["reasons"]],
        "flags": [f"{f['severity']}: {f['message']}" for f in r["flags"]],
    } for r in pays["rows"]]
    ctx = {
        "site": {k: site[k] for k in ("id", "name", "description", "payment_unit", "rate_per_unit", "currency",
                                      "area_m2", "area_is_placeholder", "start_date", "end_date")},
        "totals": pays["totals"],
        "weeks": weeks,
        "open_flags": [f"{f['severity']} (week {f.get('week')}): {f['message']}"
                       for f in summaries.store.list_flags(site_id)],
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


async def answer(summaries: SummaryService, site_id: str, question: str) -> str:
    if not settings.GEMINI_API_KEY:
        return "Free-text questions are not set up on this server (no GEMINI_API_KEY). Use /help for commands."
    context = json.dumps(site_context(summaries, site_id), ensure_ascii=False, default=str)
    client = genai.Client(api_key=settings.GEMINI_API_KEY, http_options=types.HttpOptions(
        timeout=settings.BOT_QA_TIMEOUT_SECONDS * 1000, retry_options=types.HttpRetryOptions(attempts=1)))
    errors = []
    for model in [settings.GEMINI_MODEL, *settings.BOT_QA_FALLBACK_MODELS]:
        try:
            resp = await client.aio.models.generate_content(
                model=model,
                contents=f"SITE DATA (JSON):\n{context}\n\nQUESTION:\n{question}",
                config=types.GenerateContentConfig(system_instruction=INSTRUCTION, temperature=0.0),
            )
        except Exception as exc:  # overloaded, timed out, unavailable: try the next model
            log.warning("Gemini %s failed: %s", model, str(exc)[:200])
            errors.append(f"{model}: {type(exc).__name__}")
            continue
        text = (resp.text or "").strip()
        return text or "not measured"
    log.error("Every Gemini model failed: %s", "; ".join(errors))
    return "I could not answer that right now (the AI service is busy). /status and /payment still work."
