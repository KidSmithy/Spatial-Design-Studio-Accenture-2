"""
Telegram message text (HTML parse mode) built from summary_service views. Pure functions.

Kept short on purpose: one idea per line, the headline number in bold, details only when they
matter (a confidence reason only when confidence is below 100%). Every number comes from the
stored data; anything missing is "not measured".
"""
import datetime
import re
from html import escape
from typing import List, Optional, Sequence

SEVERITY_ICON = {"critical": "🔴", "warning": "🟠", "info": "🔵"}
UNIT = {"m2": "m²", "m3": "m³"}


def e(x) -> str:
    return escape(str(x), quote=False)


def bar(score: int, width: int = 10) -> str:
    filled = max(0, min(width, int(score / 100 * width + 0.5)))  # half rounds up (round() would give 65% six blocks)
    return "▰" * filled + "▱" * (width - filled)


def day(iso: str) -> str:
    return datetime.date.fromisoformat(iso[:10]).strftime("%d %b")


def span(start: str, end: str) -> str:
    a, b = datetime.date.fromisoformat(start[:10]), datetime.date.fromisoformat(end[:10])
    if a == b:
        return f"{b:%d %b %Y}"
    if a.year != b.year:
        return f"{a:%d %b %Y} – {b:%d %b %Y}"
    return f"{a:%d %b} – {b:%d %b %Y}"


def num(x: float) -> str:
    """43.0 -> '43', 43.25 -> '43.3'."""
    return f"{x:.0f}" if abs(x - round(x)) < 0.05 else f"{x:.1f}"


def signed(x: float) -> str:
    return ("+" if x >= 0 else "−") + num(abs(x))


def money(amount: Optional[float], currency: str = "SGD") -> str:
    if amount is None:
        return "not measured"
    sym = "S$" if currency == "SGD" else f"{currency} "
    return f"{sym}{amount:,.0f}" if float(amount).is_integer() else f"{sym}{amount:,.2f}"


# ---- small pieces ---------------------------------------------------------------------------

def _reason(r: dict) -> str:
    cam = r["message"].split(":")[0] if ":" in r["message"] else ""
    short = {
        "NO_FOOTAGE": f"{cam}: no footage", "SITE_NOT_IN_VIEW": f"{cam}: site out of view",
        "OCCLUDED": f"{cam}: view blocked", "SINGLE_SOURCE": "one camera only, no cross-check",
        "DISPUTE": "cameras disagree", "REVISED": "figure was revised", "PROGRESS_DROP": f"{cam}: reading dropped",
    }.get(r.get("code"), r["message"])
    return short


def confidence_line(conf: dict) -> List[str]:
    lines = [f"🎯 <b>{conf['score']}%</b> confident  {bar(conf['score'], 5)}"]
    reasons = sorted(conf["reasons"], key=lambda r: -r["penalty"])
    if reasons:
        more = f" (+{len(reasons) - 1} more)" if len(reasons) > 1 else ""
        lines.append(f"     <i>{e(_reason(reasons[0]))}{more}</i>")
    return lines


def flag_label(f: dict) -> str:
    """The flag's short wording without icon or week, e.g. 'Big jump +43 pts'."""
    m = f["message"]
    pts = re.search(r"[+-]\d+(?:\.\d+)? pts", m)
    if f["type"] == "velocity" and m.startswith("Progress jumped"):
        text = "Big jump" + (f" {signed(float(pts.group(0)[:-4]))} pts" if pts else "")
    elif f["type"] == "velocity" and m.startswith("Progress slowed"):
        text = "Slowed down" + (f" ({signed(float(pts.group(0)[:-4]))} pts)" if pts else "")
    elif f["type"] == "velocity" and m.startswith("No measurable progress"):
        n = re.search(r"for (\d+) weeks", m)
        at = re.search(r"still at ([\d.]+)%", m)
        text = "No progress" + (f" for {n.group(1)} weeks" if n else "") + (f", stuck at {num(float(at.group(1)))}%" if at else "")
    elif f["type"] == "payment_mismatch" and "confidence measurement" in m:
        text = "Payment rests on low confidence"
    elif f["type"] == "payment_mismatch" and m.startswith("Measured progress fell"):
        text = "Progress fell after being paid"
    elif f["type"] == "payment_mismatch":
        text = "Payment no longer matches measurement"
    elif f["type"] == "obstruction":
        text = "Camera view blocked"
    elif f["type"] == "site_report":
        text = "Report: " + (m if len(m) <= 50 else m[:48] + "…")
    else:
        text = m if len(m) <= 55 else m[:53] + "…"
    return text


def flag_icon(f: dict) -> str:
    return "📍" if f["type"] == "site_report" else SEVERITY_ICON.get(f["severity"], "•")


def flag_short(f: dict, with_id: bool = False) -> str:
    """One short line per flag, e.g. '🟠 Wk 4 · Big jump +43 pts' (with_id: '#12 🟠 Wk 4 · ...')."""
    wk = f"Wk {f['week']} · " if f.get("week") else ""
    tag = f"<code>#{f['id']}</code> " if with_id else ""
    return f"{tag}{flag_icon(f)} {wk}{e(flag_label(f))}" + (" 📷" if f.get("photo_url") else "") + status_tag(f)


STATUS = {"open": "🔴 Open", "acknowledged": "👍 Acknowledged", "disputed": "❌ Disputed",
          "deferred": "⏸ Deferred", "resolved": "✅ Resolved"}


def status_tag(f: dict) -> str:
    st = f.get("status", "open")
    if st == "open":
        return ""
    if st == "deferred" and f.get("deferred_until"):
        return f"  <i>· ⏸ till {day(f['deferred_until'])}</i>"
    return f"  <i>· {STATUS[st]}</i>"


def _flags_block(flags: Sequence[dict], limit: int = 3) -> List[str]:
    if not flags:
        return []
    lines = [""] + [flag_short(f) for f in list(flags)[:limit]]
    if len(flags) > limit:
        lines.append(f"<i>+{len(flags) - limit} more flags</i>")
    return lines




# ---- messages -------------------------------------------------------------------------------

def week_summary(s: dict) -> str:
    return "\n".join([
        f"<b>{e(s['site_name'])}</b> · Week {s['week']}",
        f"<i>{span(s['period_start'], s['period_end'])}</i>",
        "",
        f"📈 {_progress_word(s['progress_percent'])}  ({signed(s['delta_percent'])} this week)",
        *confidence_line(s["confidence"]),
        *_flags_block(s["flags"]),
    ])


def status(site: dict, flags: Sequence[dict]) -> str:
    l = site["latest"]
    if l is None:
        return f"<b>{e(site['name'])}</b>\nNo weeks measured yet."
    count = f"🚩 {len(flags)} open flag{'s' if len(flags) != 1 else ''}" if flags else "✅ No open flags"
    return "\n".join([
        "📊 <b>Site status</b>",
        f"<b>{e(site['name'])}</b> · Week {l['week']}",
        f"<i>latest, {day(l['date'])}</i>",
        "",
        f"📈 {_progress_word(l['progress_percent'])}  ({signed(l['delta_percent'])} this week)",
        *confidence_line(l["confidence"]),
        count,
        "",
        "Tap a week for more 👇",
    ])


# ---- the main menu and the site picker -------------------------------------------------------

MENU = [("📊 1. Site status", "status"), ("💰 2. Finance", "finance"), ("🚩 3. Flags", "flags"),
        ("📋 4. Site check", "check"), ("📝 5. Report a discrepancy", "report")]

MENU_TEXT = """<b>What do you want to do?</b>

📊 <b>1. Site status</b> · progress of sites still in progress
💰 <b>2. Finance</b> · this month's claim: recommend or question it
🚩 <b>3. Flags</b> · issues to resolve, defer or dispute
📋 <b>4. Site check</b> · on site: does this week's AI reading match what you see?

📝 <b>5. Report a discrepancy</b> · note what you found for a zone and week (photo optional, no % needed)

📷 Or just send a photo with a comment.

Tap one 👇"""

PICK_TITLE = {"status": "📊 <b>Site status</b>", "finance": "💰 <b>Finance</b>", "flags": "🚩 <b>Flags</b>",
              "check": "📋 <b>Site check</b>", "report": "📝 <b>Report a discrepancy</b>"}


# ---- site check: the Lead RTO checks this week's AI reading on site -----------------------------

def _check_state(label: str, c: Optional[dict]) -> List[str]:
    if c is None:
        return ["⏳ Not checked on site yet"]
    when = day(str(c["created_at"]))
    if c["decision"] == "verified":
        return [f"✅ <b>Verified on site</b> by {ROLE}, {when}"]
    return [f"❌ <b>Disputed on site</b> by {ROLE}, {when}",
            f"     Site assessment <b>{num(float(c['rto_value']))}%</b> (AI read {num(float(c['ai_value']))}%)",
            f"     <i>“{e(c.get('reason') or '')}”</i> 📷"]


def check_line(w, c: Optional[dict]) -> str:
    """One line under Site status: this week's site check state, above its buttons."""
    if c is None:
        state = "not checked on site yet"
    elif c["decision"] == "verified":
        state = f"✅ verified by {ROLE}, {day(str(c['created_at']))}"
    else:
        state = (f"❌ disputed by {ROLE}: site {num(float(c['rto_value']))}% (AI {num(float(c['ai_value']))}%), "
                 f"{day(str(c['created_at']))}")
    return f"\n\n📋 <b>Site check · Week {w.week}</b> (AI {num(w.ai_value)}%): {state}"


def check_card(site_name: str, label: str, w, c: Optional[dict]) -> str:
    """w: site_check_service.LatestWeek; c: the latest check of that week, if any."""
    prev = f"\nLast week (Week {w.prev_week}): {num(w.prev_value)}%" if w.prev_value is not None else ""
    return "\n".join([
        "📋 <b>Site check</b>", f"<b>{e(site_name)}</b> · Week {w.week} · {day(w.date)}", "",
        f"AI reading this week: <b>{e(label)} {num(w.ai_value)}%</b>{prev}", "",
        *_check_state(label, c), "",
        "Does the AI reading match what you see on site? 👇",
    ])


def ask_check_value(label: str, w) -> str:
    prev = f"   Last week: {num(w.prev_value)}%" if w.prev_value is not None else ""
    return (f"❌ <b>{e(label)}</b> · Week {w.week}\nAI reading: {num(w.ai_value)}%{prev}\n\n"
            "What do you assess on site? Tap, or type a number 👇\n"
            "<i>Not sure of the %? Tap 📝 Report without a % to just note what you found.</i>")


def ask_check_reason(label: str, value: float) -> str:
    return f"Site assessment: <b>{e(label)} {num(value)}%</b>\n\nWhy is the AI reading wrong? Type a short reason 👇"


def ask_check_photo() -> str:
    return "📷 Send one photo of what you see, as evidence 👇"


def check_confirm(label: str, w, value: float, reason: str) -> str:
    below = (f"\n⚠️ That is below last week's {num(w.prev_value)}%. Progress normally does not go backwards; "
             "submit only if you are sure." if w.prev_value is not None and value < w.prev_value else "")
    return (f"Submit this site check?\n\n<b>{e(label)}</b> · Week {w.week}\n"
            f"AI {num(w.ai_value)}% → site <b>{num(value)}%</b>\n<i>“{e(reason)}”</i> 📷 1 photo{below}\n\n"
            "<i>The dashboard and the monthly claim will use your figure for this week. The AI's reading is kept.</i>")


def check_saved(decision: str, claim_before: Optional[float], claim_after: Optional[float], month: Optional[str],
                questioned: Optional[str] = None) -> str:
    if decision == "verified":
        return "✔️ <i>Saved: shown as verified on site on the dashboard</i>\n\n"
    claim = ""
    if claim_before is not None and claim_after is not None and month and round(claim_before) != round(claim_after):
        claim = f", {month_name(month)} claim {sgd(claim_before)} → <b>{sgd(claim_after)}</b>"
    q = f"\n❓ <i>{month_name(questioned)} claim marked <b>Questioned</b> for the QS to check</i>" if questioned else ""
    return f"✔️ <i>Saved: the dashboard now uses your figure{claim}</i>{q}\n\n"


def check_notice(site_name: str, label: str, c: dict) -> str:
    """Telegram message to the site's other Lead RTOs."""
    head = "✅ <b>Verified on site</b>" if c["decision"] == "verified" else "❌ <b>Disputed on site</b>"
    lines = [f"{head} by {ROLE}", f"<i>{e(site_name)} · Week {c['week']}</i>", ""]
    if c["decision"] == "disputed":
        lines += [f"{e(label)}: AI {num(float(c['ai_value']))}% → site <b>{num(float(c['rto_value']))}%</b>",
                  f"<i>“{e(c.get('reason') or '')}”</i>"]
    else:
        lines.append(f"{e(label)} {num(float(c['ai_value']))}% matches the site")
    return "\n".join(lines)


def site_picker(cmd: str, sites: Sequence[dict], completed: int = 0, open_flags: Optional[dict] = None) -> str:
    """Step 2 of each menu item: which site. Status lists only sites still in progress."""
    done = f"\n<i>✅ {completed} finished site{'s' if completed != 1 else ''} not shown.</i>" if completed else ""
    if not sites:
        return PICK_TITLE[cmd] + "\n\n" + (("All your sites are finished. ✅" + done) if completed
                                           else "No sites are assigned to you yet. Ask the project admin.")
    lines = [PICK_TITLE[cmd] + " · which site?", ""]
    for s in sites:
        l = s["latest"]
        if cmd == "status" and l:
            lines.append(f"🏗 {e(s['name'])}\n     <b>{num(l['progress_percent'])}%</b> done · week {l['week']} "
                         f"({signed(l['delta_percent'])})")
        elif cmd == "flags" and open_flags is not None:
            n = open_flags.get(s["id"], 0)
            lines.append(f"🏗 {e(s['name'])} · " + (f"{n} open" if n else "none open"))
        else:
            lines.append(f"🏗 {e(s['name'])}")
    lines += ["", "Tap a site 👇" + done]
    return "\n".join(lines)


def _progress_word(pct: float) -> str:
    """'✅ <b>Completed</b>' at 100%, otherwise '<b>8%</b> done'."""
    return "✅ <b>Completed</b>" if pct >= 99.95 else f"<b>{num(pct)}%</b> done"


def flags_list(site_name: str, flags: Sequence[dict], week: Optional[int] = None) -> str:
    where = f" · Week {week}" if week is not None else ""
    head = f"🚩 <b>Flags</b>\n<b>{e(site_name)}</b>{where}"
    if not flags:
        return f"{head}\n\n✅ No open flags"
    return f"{head} · {len(flags)} open\n\n" \
        + "\n".join(flag_short(f, with_id=True) for f in list(flags)[:12]) \
        + (f"\n<i>+{len(flags) - 12} more on the dashboard</i>" if len(flags) > 12 else "") \
        + "\n\nTap a flag to ✅ resolve, ⏸ defer or ❌ dispute it 👇"


def resolved_list(site_name: str, flags: Sequence[dict]) -> str:
    """Flags that were closed, newest first."""
    if not flags:
        return f"<b>{e(site_name)}</b> · resolved\n\nNothing resolved yet."
    lines = [f"<b>{e(site_name)}</b> · recently resolved", ""]
    for f in list(flags)[:10]:
        who = "auto" if f.get("status_changed_by") in (None, "system") else ROLE
        when = f" {day(f['resolved_at'])}" if f.get("resolved_at") else ""
        lines.append(f"✅ <code>#{f['id']}</code> {e(flag_label(f))}  <i>· {e(who)}{when}</i>")
    return "\n".join(lines)


SOURCE_TEXT = {"telegram": "Telegram", "dashboard": "dashboard"}
ROLE = "Lead RTO"        # people who act in the bot are shown by role, not by name (as on the dashboard)


def actor(name: Optional[str], source: Optional[str] = "telegram") -> str:
    """Who did it: 'Lead RTO' for anything done in the bot, the typed name for the dashboard."""
    return ROLE if source == "telegram" or not name else name
EVENT_TEXT = {"acknowledge": "👍 acknowledged", "dispute": "❌ disputed", "defer": "⏸ deferred",
              "resolve": "✅ resolved", "reopen": "↩️ reopened", "note": "💬"}
DONE = {"acknowledge": "👍 Acknowledged", "dispute": "❌ Disputed", "defer": "⏸ Deferred",
        "resolve": "✅ Resolved", "reopen": "↩️ Reopened", "note": "💬 Note added"}


def _event_line(ev: dict) -> str:
    extra = ""
    if ev.get("deferred_until"):
        extra += f" till {day(str(ev['deferred_until']))}"
    if ev.get("corrected_value") is not None:
        extra += f", says {num(float(ev['corrected_value']))}%"
    note = f" “{e(ev['reason'])}”" if ev.get("reason") else ""
    return (f"• {day(ev['created_at'])} {e(actor(ev['actor_name'], ev['source']))} {EVENT_TEXT.get(ev['action'], ev['action'])}"
            f"{extra}{note}  <i>{SOURCE_TEXT.get(ev['source'], ev['source'])}</i>")


def _state_lines(f: dict) -> List[str]:
    st, by = f.get("status", "open"), f.get("status_changed_by")
    by = "" if not by or by == "system" else f" by {ROLE}"
    if st == "disputed":
        out = [f"❌ <b>Disputed</b>{by}", f"     <i>“{e(f.get('dispute_reason') or '')}”</i>"]
        if f.get("corrected_value") is not None:
            out.append(f"     RTO's figure: <b>{num(float(f['corrected_value']))}%</b> (the AI reading is kept)")
        return out
    if st == "deferred":
        return [f"⏸ <b>Deferred</b> until <b>{day(str(f['deferred_until']))}</b>{by}",
                f"     <i>“{e(f.get('defer_reason') or '')}”</i>"]
    if st == "resolved":
        auto = " (no longer applies)" if f.get("status_changed_by") == "system" else ""
        out = [f"✅ <b>Resolved</b>{by}{auto}"]
        if f.get("resolution_note"):
            out.append(f"     <i>“{e(f['resolution_note'])}”</i>")
        return out
    return [f"{STATUS[st].split(' ')[0]} <b>{STATUS[st].split(' ', 1)[1]}</b>{by}"]


def flag_card(site_name: str, f: dict, zone_name: Optional[str], creator: Optional[str],
              events: Sequence[dict], photos: int) -> str:
    wk = f" · Week {f['week']}" if f.get("week") else ""
    where = e(site_name) + (f" · {e(zone_name)}" if zone_name else "")
    by = (f"Reported by {e(creator)}" if creator
          else "On-site report" if f["type"] == "site_report" else "Raised by the system")
    lines = [f"{flag_icon(f)} <b>#{f['id']} {e(flag_label(f))}</b>{wk}", f"<i>{where}</i>", "",
             e(f["message"]), f"<i>{by}, {day(f['created_at'])}</i>", "", *_state_lines(f)]
    events = list(events)
    if events and events[-1].get("to_status") == f.get("status"):
        events = events[:-1]                # the change that set the current status is shown just above
    if events:
        lines += ["", "<b>Earlier</b>"] + [_event_line(ev) for ev in events[-4:]]
        if len(events) > 4:
            lines.append(f"<i>+{len(events) - 4} more on the dashboard</i>")
    return "\n".join(lines)


def _what(f: dict) -> str:
    return f"<b>#{f['id']} {e(flag_label(f))}</b>"


def ask_dispute_reason(f: dict) -> str:
    return f"❌ Disputing {_what(f)}\n\nWhy is the AI reading wrong? Type the reason 👇"


def ask_defer_date(f: dict) -> str:
    return (f"⏸ Deferring {_what(f)}\n\nWhen can it be fixed? Tap, or type a date "
            "(<code>15 Dec</code>, <code>2026-12-15</code> or <code>10 days</code>) 👇")


def ask_defer_reason(f: dict, until: str) -> str:
    return f"⏸ Deferring {_what(f)} until <b>{day(until)}</b>\n\nWhy can't it be fixed yet? Type the reason 👇"


def ask_resolve(f: dict) -> str:
    return (f"✅ Mark {_what(f)} as resolved?\n\n"
            "<i>It shows as Resolved on the dashboard (Insights) straight away.</i>")


def ask_resolve_note(f: dict) -> str:
    return (f"📝 Resolving {_what(f)}.\n\nType a short note: what did you find or fix on site? 👇\n"
            "<i>e.g. hoarding moved, camera view clear again</i>")


def no_photos() -> str:
    return ("This bot doesn't take photos.\n"
            "Open 🚩 <b>Flags</b> from the menu and tap a flag to ✅ resolve, ⏸ defer or ❌ dispute it.")


# ---- issues raised from site: a photo and a comment -------------------------------------------

def ask_issue_zone(has_comment: bool) -> str:
    return ("📷 <b>Raise an issue</b>\n\nWhich zone is this photo from?"
            + ("" if has_comment else "\n(Next I'll ask for a short comment.)"))


def ask_issue_comment(zone: str) -> str:
    return f"📷 <b>{e(zone)}</b>\n\nType a short comment: what is wrong?"


def ask_report_week(zone: str) -> str:
    return f"📝 <b>Report a discrepancy</b> · {e(zone)}\n\nWhich week is it about?"


def ask_report_note(zone: str, week: int) -> str:
    return (f"📝 <b>{e(zone)} · Week {week}</b>\n\nWhat did you find? Type it 👇\n"
            "<i>e.g. formwork on the east wall not started; the camera shows it done</i>")


def ask_report_photo(zone: str, week: int) -> str:
    return (f"📝 <b>{e(zone)} · Week {week}</b>\n\n📷 Send a photo as evidence, or save without one.")


def issue_saved(zone: str, week: int, comment: str) -> str:
    return (f"✅ <b>Issue saved</b> · {e(zone)} · Week {week}\n\u201c{e(comment)}\u201d\n\n"
            f"It's on the dashboard: Insights → Week {week} → <b>Raised by you</b>.\n"
            "To correct this week's progress %, use 📋 <b>Site check</b>.")


# ---- monthly claim (finance) ------------------------------------------------------------------

def sgd(n: float) -> str:
    return f"S${round(n):,}"


def month_name(month: str) -> str:
    return datetime.date.fromisoformat(month + "-01").strftime("%B %Y")


def month_short(month: str) -> str:
    return datetime.date.fromisoformat(month + "-01").strftime("%b %Y")


REVIEW = {"recommended": "✅ <b>Recommended</b>", "questioned": "❓ <b>Questioned</b>"}


def review_line(r: Optional[dict]) -> List[str]:
    if r is None:
        return ["⏳ Not reviewed yet"]
    where = "Telegram" if r["source"] == "telegram" else "dashboard"
    lines = [f"{REVIEW[r['decision']]} by {e(actor(r['actor_name'], r['source']))} ({where}), {day(r['created_at'])}"]
    if r.get("reason"):
        lines.append(f"     <i>“{e(r['reason'])}”</i>")
    return lines


def claim_card(site_name: str, c) -> str:
    """c: claim_service.Claim."""
    f = c.financials
    lines = [f"💰 <b>Finance · {month_name(c.month)} claim</b>", f"<b>{e(site_name)}</b>",
             f"{day(c.start.date)} → {day(c.end.date)} · week {c.start.week} to {c.end.week}"
             + (" · <i>month still running</i>" if c.in_progress else ""), ""]
    for t in f.tasks:
        done = f"{num(t.start_pct)}% → {num(t.end_pct)}%  ({signed(t.progress_pts)} pts)"
        lines += [f"<b>{e(t.label)}</b>", f"{done}  <b>{sgd(t.earned_sgd)}</b>"]
    lines += ["", f"💵 <b>{'Claim to date' if c.in_progress else 'Claim this month'}: {sgd(f.earned_this_month_sgd)}</b>",
              f"Earned so far {sgd(f.cumulative_earned_sgd)} of {sgd(f.contract_total_sgd)} ({num(f.cumulative_earned_pct)}%)"]
    if c.ai_total is not None:
        use = "camera reading" if c.basis == "camera" else "your site figure"
        lines.append(f"📋 You corrected a week on site: {sgd(c.total)} on your figure, {sgd(c.ai_total)} on the camera's. "
                     f"Decisions use <b>{use}</b> (switch on the dashboard).")
    dipped = [t.label for t in f.tasks if t.dipped]
    if dipped:
        lines.append(f"⚠️ {e(' and '.join(dipped))} measured lower than before, so valued at S$0. Check the scans.")
    if f.is_simulated:
        lines.append("⚠️ <i>Simulated prices: the real contract figures are not in yet.</i>")
    if not c.start_is_previous_month:
        lines.append("<i>No scan before this month, so progress counts from its first scan.</i>")
    lines += [""] + review_line(c.review)
    if c.changed_since_review:
        lines.append(f"⚠️ New scans changed the claim since then (it was {sgd(float(c.review['amount_sgd']))}).")
    lines += ["", "<i>You recommend; a QS certifies. Nothing here releases money.</i>"]
    return "\n".join(lines)


def ask_recommend(site_name: str, c) -> str:
    return (f"Recommend <b>{sgd(c.total_for(c.basis))}</b> for {month_name(c.month)} on {e(site_name)} for certification?\n"
            "<i>It goes to the dashboard for the QS; it does not release money.</i>")


def ask_claim_question(site_name: str, c) -> str:
    return (f"❓ What is wrong with the {month_name(c.month)} claim ({sgd(c.total_for(c.basis))}) on {e(site_name)}?\n"
            "Type it 👇 <i>e.g. slab not poured yet in the east bay</i>")


def claim_notice(site_name: str, c) -> str:
    """Telegram message to the site's other Lead RTOs when someone reviews a claim."""
    r = c.review
    where = "Telegram" if r["source"] == "telegram" else "dashboard"
    icon, word = REVIEW[r["decision"]].split(" ", 1)
    lines = [f"{icon} {word} by {e(actor(r['actor_name'], r['source']))} ({where})", f"<i>{e(site_name)}</i>", "",
             f"💰 {month_name(c.month)} claim: <b>{sgd(float(r['amount_sgd']))}</b>"]
    if r.get("reason"):
        lines.append(f"<i>“{e(r['reason'])}”</i>")
    return "\n".join(lines)


def flag_notice(site_name: str, f: dict, ev: dict) -> str:
    """Telegram message to the site's other Lead RTOs when someone acts on a flag."""
    if ev["action"] == "report":
        head = f"📍 <b>New report</b> from {e(ev['actor_name'])}"
    else:
        icon, words = DONE[ev["action"]].split(" ", 1)
        head = f"{icon} <b>{words}</b> by {e(actor(ev['actor_name'], ev['source']))} ({SOURCE_TEXT[ev['source']]})"
    lines = [head, f"<i>{e(site_name)}</i>", "", flag_short(f, with_id=True)]
    if ev.get("reason") and ev["action"] != "report":
        lines.append(f"<i>“{e(ev['reason'])}”</i>")
    return "\n".join(lines)


def compare(site_name: str, a: dict, b: dict, flags_between: Sequence[dict]) -> str:
    change = b["progress_percent"] - a["progress_percent"]
    lines = [
        f"<b>{e(site_name)}</b> · Week {a['week']} → {b['week']}",
        f"<i>{span(a['period_end'], b['period_end'])}</i>",
        "",
        f"📈 {num(a['progress_percent'])}% → <b>{num(b['progress_percent'])}%</b>  ({signed(change)})",
        f"🎯 {a['confidence']['score']}% → {b['confidence']['score']}% confident",
    ]
    if flags_between:
        lines.append(f"🚩 {len(flags_between)} flag{'s' if len(flags_between) != 1 else ''} in between")
    return "\n".join(lines)


def answer(site_name: str, text: str) -> str:
    return f"{e(text)}\n\n<i>— {e(site_name)}, from measured data</i>"


HELP = """<b>How to use this bot</b>

1️⃣ Pick from the menu (☰ next to the message box, or /start):
📊 <b>/status</b> · site progress
💰 <b>/finance</b> · monthly claim
🚩 <b>/flags</b> · issues on site

2️⃣ Pick the site.

3️⃣ Tap the buttons for more: weeks, months, or what to do with a flag or claim.

📷 Found a problem on site? Send a photo with a comment; the bot asks which zone and saves it to the dashboard.

🏠 <b>Menu</b> on any screen takes you back to the start.
You can also type a question, e.g. <i>how far is zone 4 this week?</i>"""
