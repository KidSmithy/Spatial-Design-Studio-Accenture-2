"""
Domain- & Period-Split Direct Google GenAI Narrative & Volumetric Q&A Service (Zero ADK).

Implements a clean 2 domains × 2 periods matrix of 4 separate functions & prompt pairs:
  1. `narrate_demolition_weekly`   (Zones 2 & 3, Week)  — Operational: DEMOLITION | SITE STATUS | MONITORING
  2. `narrate_demolition_monthly`  (Zones 2 & 3, Month) — Financial:   DEMOLITION | SITE STATUS | FINANCIAL
  3. `narrate_groundworks_weekly`  (Zones 1 & 4, Week)  — Operational: EXCAVATION | SITE STATUS | MONITORING
  4. `narrate_groundworks_monthly` (Zones 1 & 4, Month) — Financial:   EXCAVATION | SITE STATUS | FINANCIAL

Every ExecutiveBriefing passes through `format_guardrail.check_executive_briefing` with 1 automatic
targeted repair pass on failure, and uses `build_deterministic_headline(data)` for zero-drift headlines.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Type, TypeVar

from google.genai import types
from pydantic import BaseModel, ValidationError

from backend.config import settings
from backend.models.schemas import (
    CategorizedChange,
    ExecutiveBriefing,
    InsightsNarrative,
    InsightsResponse,
    SITE_WORK_DEMOLITION,
)
from backend.services.cloud import supabase_client
from backend.services.format_guardrail import (
    build_deterministic_headline,
    check_executive_briefing,
    expected_slots,
    format_date_human,
    format_sgd,
    normalize_executive_briefing,
    normalize_text,
)
from backend.services.geometry_service import HUNTINGTON_METRICS, is_demolition_zone
from backend.services.llm_client import llm_client
from backend.services.volumetric_service import VolumetricsNotBuilt, get_volumetrics

logger = logging.getLogger(__name__)

CACHE_VERSION = "v3_aligned_"
NARRATIVE_DIR = Path("insights")

M = TypeVar("M", bound=BaseModel)


# ---------------------------------------------------------------------------
# Supabase Narrative Cache Helpers
# ---------------------------------------------------------------------------

def _cache_has(path: Path) -> bool:
    return bool(
        supabase_client()
        .table("insight_narratives")
        .select("cache_key")
        .eq("cache_key", path.stem)
        .execute()
        .data
    )


def _cache_read(path: Path, model: Type[M]) -> M:
    rows = (
        supabase_client()
        .table("insight_narratives")
        .select("narrative")
        .eq("cache_key", path.stem)
        .execute()
        .data
    )
    return model.model_validate(rows[0]["narrative"])


def _cache_write(path: Path, record: BaseModel) -> None:
    supabase_client().table("insight_narratives").upsert(
        {"cache_key": path.stem, "narrative": json.loads(record.model_dump_json())}
    ).execute()


# ---------------------------------------------------------------------------
# 4 Dedicated Prompt Pairs (Demolition/Groundworks × Weekly/Monthly)
# ---------------------------------------------------------------------------

DEMOLITION_WEEKLY_NARRATIVE_INSTRUCTION = (
    "You write a weekly operational demolition briefing for a site engineer (Spidle Hall or Cambridge Hall). "
    "Structural teardown % and rubble m³ come deterministically from watertight Blender 3D STL meshes. "
    "Use demolition terminology (structural teardown, standing envelope m³, rubble piles, graded pad) and Unicode units (m³, m²). "
    "Never mention financial/contract figures or earthworks terms ('surface scraped', 'subgrade', 'concrete slab'). "
    "Quote dates as '22 Oct 2025' and numbers strictly as supplied."
)

DEMOLITION_WEEKLY_EXECUTIVE_INSTRUCTION = (
    "You write a weekly operational demolition card from the supplied facts.\n"
    "STRICT FORMAT RULES (checked by an automated Pass/Fail guardrail):\n"
    "- `key_changes`: EXACTLY 3 items in this EXACT category order:\n"
    "  1. `DEMOLITION` — 1 crisp sentence (<= 20 words) on structural volume removed / standing state.\n"
    "  2. `SITE STATUS` — 1 crisp sentence (<= 20 words) on rubble volume, clearing state, or pad condition.\n"
    "  3. `MONITORING` — 1 crisp sentence (<= 20 words) on active equipment or camera visibility.\n"
    "- Use Unicode m³ / m² and human dates ('22 Oct 2025'). Never use earthworks terms or invent numbers."
)

DEMOLITION_MONTHLY_NARRATIVE_INSTRUCTION = (
    "You write a monthly executive & financial demolition briefing for a project director (Spidle Hall or Cambridge Hall). "
    "Combine the month's 3D STL structural teardown progress with the exact Monthly Contract Financials supplied in SGD (S$). "
    "Note that figures are contractor claim recommendations subject to Quantity Surveyor (QS) certification. "
    "Use demolition terminology, Unicode units (m³, m²), and human dates ('22 Oct 2025'). Quote all S$ and % figures strictly as supplied."
)

DEMOLITION_MONTHLY_EXECUTIVE_INSTRUCTION = (
    "You write a monthly executive & financial demolition card from the supplied facts.\n"
    "STRICT FORMAT RULES (checked by an automated Pass/Fail guardrail):\n"
    "- `key_changes`: EXACTLY 3 items in this EXACT category order:\n"
    "  1. `DEMOLITION` — 1 crisp sentence (<= 20 words) summarizing monthly structural teardown % and m³ removed.\n"
    "  2. `SITE STATUS` — 1 crisp sentence (<= 20 words) on month-end rubble and site clearing status.\n"
    "  3. `FINANCIAL` — 1 crisp sentence (<= 20 words) citing exact S$ earned this month, cumulative earned, and remaining contract balance.\n"
    "- Use Unicode m³ / m², human dates ('22 Oct 2025'), and exact S$ formatting. Never use earthworks terms or invent figures."
)

GROUNDWORKS_WEEKLY_NARRATIVE_INSTRUCTION = (
    "You write a weekly operational civil groundworks / soilworks briefing for a site engineer "
    "(Civil Clearance & Earthworks or Huntington Apartments). "
    "Excavation volumes (cut/fill m³, cumulative net m³, CI bands), active pit area, and slab/strata figures come from "
    "calibrated Optical DEM telemetry (No site LiDAR). "
    "Use groundworks terminology, Unicode units (m³, m²), and human dates ('22 Oct 2025'). "
    "Never mention financial/contract figures or building-demolition terms ('teardown', 'pre-demolition')."
)

GROUNDWORKS_WEEKLY_EXECUTIVE_INSTRUCTION = (
    "You write a weekly operational groundworks / soilworks card from the supplied facts.\n"
    "STRICT FORMAT RULES (checked by an automated Pass/Fail guardrail):\n"
    "- `key_changes`: EXACTLY 3 items in this EXACT category order:\n"
    "  1. `EXCAVATION` — 1 crisp sentence (<= 20 words) on weekly cut/fill m³, net excavation, or pit depth.\n"
    "  2. `SITE STATUS` — 1 crisp sentence (<= 20 words) on active pit area, soil strata, or cured concrete slab %.\n"
    "  3. `MONITORING` — 1 crisp sentence (<= 20 words) on equipment, protected trees, or camera visibility.\n"
    "- Use Unicode m³ / m² and human dates ('22 Oct 2025'). Never use demolition terms or invent numbers."
)

GROUNDWORKS_MONTHLY_NARRATIVE_INSTRUCTION = (
    "You write a monthly executive & financial groundworks / soilworks briefing for a project director "
    "(Civil Clearance & Earthworks or Huntington Apartments). "
    "Combine the month's Optical DEM excavation & substructure progress with the exact Monthly Contract Financials supplied in SGD (S$). "
    "Explicitly note simulated contract pricing (where flagged), Optical DEM (No LiDAR), and QS certification caveats. "
    "Use groundworks terminology, Unicode units (m³, m²), and human dates ('22 Oct 2025')."
)

GROUNDWORKS_MONTHLY_EXECUTIVE_INSTRUCTION = (
    "You write a monthly executive & financial groundworks / soilworks card from the supplied facts.\n"
    "STRICT FORMAT RULES (checked by an automated Pass/Fail guardrail):\n"
    "- `key_changes`: EXACTLY 3 items in this EXACT category order:\n"
    "  1. `EXCAVATION` — 1 crisp sentence (<= 20 words) summarizing monthly excavation/substructure progress and cut m³.\n"
    "  2. `SITE STATUS` — 1 crisp sentence (<= 20 words) on month-end active pit area, strata, or cured concrete slab %.\n"
    "  3. `FINANCIAL` — 1 crisp sentence (<= 20 words) citing exact S$ earned this month, cumulative earned, and remaining contract balance.\n"
    "- Use Unicode m³ / m², human dates ('22 Oct 2025'), and exact S$ formatting. Never use demolition terms or invent figures."
)

VOLUMETRIC_QA_INSTRUCTION = (
    "You are a civil earthworks volumetric telemetry assistant. Answer the user's question strictly from the "
    "supplied Supabase Optical DEM JSON data.\n"
    "Rules:\n"
    "- Cite exact m³ figures, human dates ('22 Oct 2025'), pit depth, and [Low..High] confidence bands (±%).\n"
    "- Explicitly state that figures are Optical DEM estimates (No site LiDAR).\n"
    "- Never invent or extrapolate figures not present in the JSON. If missing, say 'not measured'.\n"
    "- Be concise and engineering-focused."
)


# ---------------------------------------------------------------------------
# Domain-Specific Fact Formatters (Weekly vs. Monthly Financial Block)
# ---------------------------------------------------------------------------

def _is_demolition(data: InsightsResponse) -> bool:
    if data.site_work_type == SITE_WORK_DEMOLITION:
        return True
    if data.zone:
        return is_demolition_zone(data.zone)
    return any(
        any(k in (f.camera_id or "").lower() for k in ("cambridge", "spidle") for f in m.frames)
        for m in data.milestones
    )


def _financial_facts_lines(data: InsightsResponse) -> list[str]:
    fin = data.monthly_financials
    if data.compare != "month" or fin is None:
        return []
    sim_note = " (simulated contract prices)" if fin.is_simulated else ""
    lines = [
        "",
        f"Monthly Contract Financials ({fin.month_label}{sim_note}):",
        f"- Earned this month: {format_sgd(fin.earned_this_month_sgd)}",
        f"- Cumulative earned to date: {format_sgd(fin.cumulative_earned_sgd)} of {format_sgd(fin.contract_total_sgd)} ({fin.cumulative_earned_pct:.1f}%)",
        f"- Remaining contract balance: {format_sgd(fin.remaining_contract_sgd)}",
    ]
    for t in fin.tasks:
        lines.append(
            f"  * {t.label} ({format_sgd(t.contract_price_sgd)}): {t.start_pct:.1f}% -> {t.end_pct:.1f}% "
            f"({t.progress_pts:+.1f}%) = {format_sgd(t.earned_sgd)} this month"
        )
    lines.append("- Note: RTO recommends based on 3D measurements; Quantity Surveyor (QS) certifies payment.")
    return lines


def facts_for_demolition(data: InsightsResponse) -> str:
    s = data.stats
    lines = [
        f"Domain: Building Demolition (Zones 2 & 3) | Mode: {data.compare}",
        f"Period: {data.label} ({format_date_human(data.start)} to {format_date_human(data.end)})",
        f"Weekly milestones in period: {s.milestones}",
        f"3D STL Structural Teardown: {s.start_clearance_percent:.1f}% before period -> {s.end_clearance_percent:.1f}% at end "
        f"(change {s.clearance_change:+.1f}%).",
        "",
        "Milestones:",
    ]
    for m in data.milestones:
        change = "n/a" if m.change_vs_reference is None else f"{m.change_vs_reference:+.1f}%"
        geo_str = ""
        if m.geometry:
            g = m.geometry
            bits = [f"source={g.source}"]
            if g.standing_m3 is not None and g.removed_m3 is not None:
                bits.append(f"standing={g.standing_m3:,.1f} m³, removed={g.removed_m3:,.1f} m³")
            if g.rubble_m3 is not None and g.rubble_m3 > 0:
                bits.append(f"rubble={g.rubble_m3:,.1f} m³")
            if g.silhouette_iou is not None:
                bits.append(f"silhouette_iou={g.silhouette_iou:.3f}")
            geo_str = " | " + ", ".join(bits)
        lines.append(
            f"- Week {m.week} ({format_date_human(m.date)}): demolished {m.clearance_percent:.1f}% (change vs {m.reference_label}: {change}){geo_str}."
        )
        for f in m.frames:
            if f.is_baseline:
                continue
            state = "counted" if f.included else "left out"
            lines.append(f"  Camera {f.camera_label} [{state}]: {f.evidence or ''}")
            if f.comparison:
                lines.append(f"    Observed change vs {m.reference_label}: {f.comparison}")

    lines += _financial_facts_lines(data)
    lines += [
        "",
        "Data limits: Structural teardown % is integrated from watertight Blender STL meshes fitted to fixed-camera "
        "video (0.0% volume drift). Occluded wings and rubble volumes are estimates; snapshots are weekly.",
    ]
    return "\n".join(lines)


def facts_for_groundworks(data: InsightsResponse) -> str:
    s = data.stats
    lines = [
        f"Domain: Civil Groundworks / Soilworks (Zones 1 & 4) | Mode: {data.compare}",
        f"Period: {data.label} ({format_date_human(data.start)} to {format_date_human(data.end)})",
        f"Weekly milestones in period: {s.milestones}",
        f"Progress: {s.start_clearance_percent:.1f}% before period -> {s.end_clearance_percent:.1f}% at end "
        f"(change {s.clearance_change:+.1f}%). Secondary metric (pit area / slab): {s.end_surface_scraped_pct:.1f}%. "
        f"Protected boxed trees seen: {s.trees_boxed}.",
        f"Camera health: single-source weeks={s.single_source_milestones}/{s.milestones}, "
        f"obstructed/excluded views={s.occluded_readings}.",
        "",
        "Milestones:",
    ]
    for m in data.milestones:
        change = "n/a" if m.change_vs_reference is None else f"{m.change_vs_reference:+.1f}%"
        geo_str = ""
        if m.geometry:
            g = m.geometry
            bits = [f"source={g.source}"]
            if g.weekly_cut_m3 is not None:
                bits.append(f"cut={g.weekly_cut_m3:,.1f} m³, fill={g.weekly_fill_m3 or 0.0:,.1f} m³")
            if g.cum_net_excavated_m3 is not None:
                ci = f" (±{g.ci_pct:.1f}%)" if g.ci_pct else ""
                bits.append(f"cum_net={g.cum_net_excavated_m3:,.1f} m³{ci}")
            if g.active_pit_area_m2 is not None and g.site_area_m2:
                bits.append(f"active_pit={g.active_pit_area_m2:,.1f}/{g.site_area_m2:,.1f} m² ({g.secondary_percent:.1f}%)")
            if g.max_depth_below_datum_m is not None:
                bits.append(f"max_depth=-{g.max_depth_below_datum_m:.2f}m")
            if g.slab_pct is not None:
                bits.append(f"cured_slab={g.slab_pct:.1f}%, worked_footprint={g.worked_footprint_pct or 0.0:.1f}%")
            geo_str = " | " + ", ".join(bits)
        lines.append(
            f"- Week {m.week} ({format_date_human(m.date)}): {m.clearance_percent:.1f}% (change vs {m.reference_label}: {change}){geo_str}."
        )
        for f in m.frames:
            if f.is_baseline:
                continue
            state = "counted" if f.included else "left out"
            lines.append(f"  Camera {f.camera_label} [{state}]: {f.evidence or ''}")
            if f.comparison:
                lines.append(f"    Observed change vs {m.reference_label}: {f.comparison}")

    is_huntington = (data.zone == "huntington") or any(
        any("huntington" in (f.camera_id or "").lower() for f in m.frames) for m in data.milestones
    )
    if is_huntington:
        vol_by_week = {}
        try:
            vdata = get_volumetrics("huntington")
            vol_by_week = {int(vm["milestone_index"]): vm for vm in vdata.get("milestones", [])}
        except VolumetricsNotBuilt:
            pass
        lines.append("\nHuntington Soil Strata & Optical DEM Telemetry:")
        for m in data.milestones:
            hm = HUNTINGTON_METRICS.get(m.week)
            vm = vol_by_week.get(m.week)
            if hm:
                vol_txt = (
                    f" | DEM Cut: {vm['weekly_cut_m3']:,.1f} m³, Fill: {vm['weekly_fill_m3']:,.1f} m³, "
                    f"Cum. Net: {vm['cum_net_excavated_m3']:,.1f} m³ (CI ±{vm['ci_pct']:.1f}%)"
                    if vm
                    else ""
                )
                lines.append(
                    f"- Week {m.week} ({format_date_human(m.date)}): Phase '{hm['phase']}', Substructure {hm['civil_substructure_progress_pct']}%, "
                    f"Slab {hm['cured_concrete_slab_pct']}%, Footprint {hm['worked_footprint_pct']}%{vol_txt}."
                )
    else:
        try:
            cvol = get_volumetrics("civil")
            c_by_w = {int(vm["milestone_index"]): vm for vm in cvol.get("milestones", [])}
            lines.append("\nZone 1 Dual-Camera Optical DEM Telemetry:")
            for m in data.milestones:
                vm = c_by_w.get(m.week)
                if vm:
                    lines.append(
                        f"- Week {m.week} ({format_date_human(vm['date'])}): Phase '{vm['phase']}', Active Pit {vm.get('active_pit_area_m2', 0):,.0f} m², "
                        f"Cut {vm['weekly_cut_m3']:,.1f} m³, Fill {vm['weekly_fill_m3']:,.1f} m³, "
                        f"Cum. Net {vm['cum_net_excavated_m3']:,.1f} m³ (CI ±{vm['ci_pct']:.1f}%), Max Depth -{vm.get('max_depth_below_datum_m', 0):.2f}m."
                    )
        except VolumetricsNotBuilt:
            pass

    lines += _financial_facts_lines(data)
    lines += [
        "",
        "Data limits: Excavation volumes and depths are Optical DEM estimates (No site LiDAR) with stated confidence bands. "
        "Camera keyframes are weekly noon snapshots.",
    ]
    return "\n".join(lines)


def _fallback_executive(narrative: InsightsNarrative, data: InsightsResponse, domain: str) -> ExecutiveBriefing:
    slots = expected_slots(domain, data.compare)
    findings = [normalize_text(k) for k in narrative.key_findings if k.strip()]
    while len(findings) < 3:
        findings.append(normalize_text(narrative.summary.split(".")[0] if narrative.summary else "Progress verified from 3D measurements."))
    if data.compare == "month" and data.monthly_financials is not None:
        fin = data.monthly_financials
        findings[2] = (
            f"Monthly claim totals {format_sgd(fin.earned_this_month_sgd)}, bringing cumulative earned to "
            f"{format_sgd(fin.cumulative_earned_sgd)} ({format_sgd(fin.remaining_contract_sgd)} remaining)."
        )
    return ExecutiveBriefing(
        headline=build_deterministic_headline(data),
        key_changes=[CategorizedChange(category=slots[i], text=findings[i]) for i in range(3)],
        action_items=[normalize_text(r) for r in narrative.recommendations[:3]],
        disclaimers=[normalize_text(c) for c in narrative.caveats[:3]],
    )


# ---------------------------------------------------------------------------
# Narrative & Volumetric Q&A Service (4 Separate Functions + Guardrail Runner)
# ---------------------------------------------------------------------------

class NarrativeService:
    @staticmethod
    def _cache_path(data: InsightsResponse, tag: str, facts: str) -> Path:
        digest = hashlib.sha256((CACHE_VERSION + tag + settings.GEMINI_MODEL + facts).encode("utf-8")).hexdigest()[:16]
        return NARRATIVE_DIR / f"{CACHE_VERSION}{tag}_{data.start}_{data.end}_{digest}.json"

    async def _run_guarded_briefing(
        self,
        data: InsightsResponse,
        refresh: bool,
        domain: str,
        facts: str,
        narrative_instruction: str,
        executive_instruction: str,
    ) -> InsightsNarrative:
        mode = "month" if data.compare == "month" else "week"
        tag = f"{domain}_{mode}"
        path = self._cache_path(data, tag, facts)
        exec_path = path.with_suffix(".exec.json")
        det_headline = build_deterministic_headline(data)

        if not refresh and _cache_has(path):
            try:
                cached = _cache_read(path, InsightsNarrative)
                if _cache_has(exec_path):
                    try:
                        cached.executive = _cache_read(exec_path, ExecutiveBriefing)
                    except ValidationError:
                        logger.warning("Ignoring unreadable executive cache %s", exec_path)
                if cached.executive is None:
                    cached.executive = _fallback_executive(cached, data, domain)
                cached.headline = det_headline
                cached.executive.headline = det_headline
                return cached
            except ValidationError:
                logger.warning("Ignoring unreadable narrative cache %s", path)

        fact_parts = [types.Part.from_text(text=facts)]

        narrative_task = llm_client.generate_structured(
            parts=fact_parts,
            schema=InsightsNarrative,
            system_instruction=narrative_instruction,
            label=f"{tag}_narrative",
        )
        executive_task = llm_client.generate_structured(
            parts=fact_parts,
            schema=ExecutiveBriefing,
            system_instruction=executive_instruction,
            label=f"{tag}_executive",
        )
        narrative_res, exec_res = await asyncio.gather(narrative_task, executive_task, return_exceptions=True)

        if isinstance(narrative_res, BaseException):
            raise narrative_res

        narrative: InsightsNarrative = narrative_res
        narrative = narrative.model_copy(update={
            "headline": det_headline,
            "summary": normalize_text(narrative.summary),
            "key_findings": [normalize_text(k) for k in narrative.key_findings],
            "recommendations": [normalize_text(r) for r in narrative.recommendations],
            "caveats": [normalize_text(c) for c in narrative.caveats],
        })

        if isinstance(exec_res, BaseException):
            logger.warning("%s executive call failed (%s); using deterministic fallback", tag, exec_res)
            executive = _fallback_executive(narrative, data, domain)
        else:
            executive = normalize_executive_briefing(exec_res)
            check = check_executive_briefing(executive, domain=domain, compare=mode)
            if not check.passed:
                logger.info("%s executive guardrail FAIL (%s); running 1-shot repair pass", tag, "; ".join(check.violations))
                repair_note = (
                    "FORMAT GUARDRAIL FAILED on your previous ExecutiveBriefing JSON:\n"
                    f"Previous JSON: {executive.model_dump_json()}\n"
                    "Violations to fix:\n" + "\n".join(f"- {v}" for v in check.violations) + "\n"
                    "Return corrected JSON fixing EVERY violation while citing only the supplied facts."
                )
                try:
                    repaired = await llm_client.generate_structured(
                        parts=[*fact_parts, types.Part.from_text(text=repair_note)],
                        schema=ExecutiveBriefing,
                        system_instruction=executive_instruction,
                        label=f"{tag}_executive_repair",
                    )
                    executive = normalize_executive_briefing(repaired)
                    check2 = check_executive_briefing(executive, domain=domain, compare=mode)
                    if not check2.passed:
                        logger.warning("%s executive guardrail still flagged after repair: %s", tag, "; ".join(check2.violations))
                except Exception as exc:
                    logger.warning("%s executive repair failed (%s); keeping normalized output", tag, exc)

            executive = executive.model_copy(update={"headline": det_headline})
            _cache_write(exec_path, executive)

        narrative.executive = executive
        _cache_write(path, narrative)
        return narrative

    # ---- 4 Dedicated Domain × Period Briefing Functions ----

    async def narrate_demolition_weekly(self, data: InsightsResponse, refresh: bool = False) -> InsightsNarrative:
        """Zones 2 & 3 (Spidle, Cambridge) — Weekly operational demolition briefing."""
        return await self._run_guarded_briefing(
            data=data,
            refresh=refresh,
            domain="demolition",
            facts=facts_for_demolition(data),
            narrative_instruction=DEMOLITION_WEEKLY_NARRATIVE_INSTRUCTION,
            executive_instruction=DEMOLITION_WEEKLY_EXECUTIVE_INSTRUCTION,
        )

    async def narrate_demolition_monthly(self, data: InsightsResponse, refresh: bool = False) -> InsightsNarrative:
        """Zones 2 & 3 (Spidle, Cambridge) — Monthly executive & financial demolition briefing."""
        return await self._run_guarded_briefing(
            data=data,
            refresh=refresh,
            domain="demolition",
            facts=facts_for_demolition(data),
            narrative_instruction=DEMOLITION_MONTHLY_NARRATIVE_INSTRUCTION,
            executive_instruction=DEMOLITION_MONTHLY_EXECUTIVE_INSTRUCTION,
        )

    async def narrate_groundworks_weekly(self, data: InsightsResponse, refresh: bool = False) -> InsightsNarrative:
        """Zones 1 & 4 (Civil, Huntington) — Weekly operational groundworks briefing."""
        return await self._run_guarded_briefing(
            data=data,
            refresh=refresh,
            domain="groundworks",
            facts=facts_for_groundworks(data),
            narrative_instruction=GROUNDWORKS_WEEKLY_NARRATIVE_INSTRUCTION,
            executive_instruction=GROUNDWORKS_WEEKLY_EXECUTIVE_INSTRUCTION,
        )

    async def narrate_groundworks_monthly(self, data: InsightsResponse, refresh: bool = False) -> InsightsNarrative:
        """Zones 1 & 4 (Civil, Huntington) — Monthly executive & financial groundworks briefing."""
        return await self._run_guarded_briefing(
            data=data,
            refresh=refresh,
            domain="groundworks",
            facts=facts_for_groundworks(data),
            narrative_instruction=GROUNDWORKS_MONTHLY_NARRATIVE_INSTRUCTION,
            executive_instruction=GROUNDWORKS_MONTHLY_EXECUTIVE_INSTRUCTION,
        )

    async def narrate(self, data: InsightsResponse, refresh: bool = False) -> InsightsNarrative:
        """Dispatch strictly to one of the 4 dedicated Domain × Period functions."""
        is_dem = _is_demolition(data)
        is_month = data.compare == "month"
        if is_dem and is_month:
            return await self.narrate_demolition_monthly(data, refresh=refresh)
        if is_dem:
            return await self.narrate_demolition_weekly(data, refresh=refresh)
        if is_month:
            return await self.narrate_groundworks_monthly(data, refresh=refresh)
        return await self.narrate_groundworks_weekly(data, refresh=refresh)

    async def ask_volumetrics(self, question: str, zone_id: str = "huntington") -> dict:
        """Direct google-genai volumetric Q&A (Zero ADK) with GCS heatmap attachment matching."""
        run_data = get_volumetrics(zone_id)
        context_json = json.dumps(run_data, ensure_ascii=False, default=str)
        prompt = f"ZONE: {zone_id}\nOPTICAL DEM DATA (JSON):\n{context_json}\n\nQUESTION:\n{question}"
        answer = await llm_client.generate_text(
            prompt=prompt,
            system_instruction=VOLUMETRIC_QA_INSTRUCTION,
            label="volumetric_qa",
        )

        attachments: list[dict] = []
        ms_by_idx = {int(m["milestone_index"]): m for m in run_data.get("milestones", [])}
        mentioned = {int(n) for n in re.findall(r"(?:week|milestone|[wm])\s*0?(\d{1,2})\b", question, flags=re.I)}
        wants_visual = bool(re.search(r"\b(heatmap|visual|proof|map|image|chart|show)\b", question, flags=re.I))
        target_indices = sorted(i for i in mentioned if i in ms_by_idx)
        if not target_indices and wants_visual and ms_by_idx:
            target_indices = [max(ms_by_idx)]

        for idx in target_indices[:3]:
            row = ms_by_idx[idx]
            attachments.append({
                "type": "image",
                "url": row["heatmap_media_url"],
                "label": f"{row['code']} ({row['date']}) 2D DEM Cut/Fill Heatmap",
                "caption": (
                    f"Cut: {row['weekly_cut_m3']:,.1f} m³ | Fill: {row['weekly_fill_m3']:,.1f} m³ | "
                    f"Cum. Net: {row['cum_net_excavated_m3']:,.1f} m³ [{row['ci_low_m3']:,.0f}..{row['ci_high_m3']:,.0f}]"
                ),
            })

        return {
            "zone_id": zone_id,
            "answer": normalize_text(answer),
            "tools_used": ["direct_supabase_volumetrics"],
            "attachments": attachments,
            "calibration_mode": run_data["calibration_mode"],
        }


narrative_service = NarrativeService()
