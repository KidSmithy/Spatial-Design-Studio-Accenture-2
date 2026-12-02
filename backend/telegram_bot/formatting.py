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
    return f"{tag}{flag_icon(f)} {wk}{e(flag_label(f))}" + (" 📷" if f.get("photo_url") else "")


def _flags_block(flags: Sequence[dict], limit: int = 3) -> List[str]:
    if not flags:
        return []
    lines = [""] + [flag_short(f) for f in list(flags)[:limit]]
    if len(flags) > limit:
        lines.append(f"<i>+{len(flags) - limit} more flags</i>")
    return lines


def _pay_lines(p: dict, area_is_placeholder: bool) -> List[str]:
    if p["amount"] is None:
        why = re.search(r"\((.*)\)\s*$", p["formula"] or "")
        return ["💵 <b>Not measured</b>"] + ([f"     <i>{e(why.group(1))}</i>"] if why else [])
    unit = UNIT.get(p["unit"], p["unit"])
    note = " · placeholder area" if area_is_placeholder else ""
    return [f"💵 <b>{money(p['amount'], p['currency'])}</b>",
            f"     <i>{p['quantity']:,.0f} {unit} × {money(p['rate'], p['currency'])}{note}</i>"]


# ---- messages -------------------------------------------------------------------------------

def week_summary(s: dict, area_is_placeholder: bool) -> str:
    return "\n".join([
        f"<b>{e(s['site_name'])}</b> · Week {s['week']}",
        f"<i>{span(s['period_start'], s['period_end'])}</i>",
        "",
        f"📈 {_progress_word(s['progress_percent'])}  ({signed(s['delta_percent'])} this week)",
        *confidence_line(s["confidence"]),
        *_pay_lines(s["payment"], area_is_placeholder),
        *_flags_block(s["flags"]),
    ])


def status(site: dict, flags: Sequence[dict]) -> str:
    l = site["latest"]
    if l is None:
        return f"<b>{e(site['name'])}</b>\nNo weeks measured yet."
    count = f"🚩 {len(flags)} open flag{'s' if len(flags) != 1 else ''}" if flags else "✅ No open flags"
    return "\n".join([
        f"<b>{e(site['name'])}</b> · Week {l['week']}",
        f"<i>latest, {day(l['date'])}</i>",
        "",
        f"📈 {_progress_word(l['progress_percent'])}  ({signed(l['delta_percent'])} this week)",
        *confidence_line(l["confidence"]),
        f"💵 <b>{money(site['total_amount'], site['currency'])}</b> payable to date",
        count,
    ])


def _progress_word(pct: float) -> str:
    """'✅ <b>Completed</b>' at 100%, otherwise '<b>8%</b> done'."""
    return "✅ <b>Completed</b>" if pct >= 99.95 else f"<b>{num(pct)}%</b> done"


def sites_list(sites: Sequence[dict]) -> str:
    if not sites:
        return "You have no sites yet. Ask the lead RTO to add you."
    lines = ["<b>Your sites</b>", ""]
    for s in sites:
        l = s["latest"]
        lines.append(f"🏗 {e(s['name'])}  ·  {_progress_word(l['progress_percent'])}" if l
                     else f"🏗 {e(s['name'])}  ·  not measured")
    lines += ["", "Tap a site 👇"]
    return "\n".join(lines)


def payment(s: dict, totals: dict) -> str:
    return "\n".join([
        f"<b>{e(s['site_name'])}</b> · Week {s['week']} payment",
        f"<i>{span(s['period_start'], s['period_end'])}</i>",
        "",
        *_pay_lines(s["payment"], False),
        f"🎯 {s['confidence']['score']}% confident",
        f"Σ {money(totals['amount'], totals['currency'])} to date",
        *_flags_block([f for f in s["flags"] if f["type"] in ("velocity", "payment_mismatch")], limit=2),
    ])


def flags_list(site_name: str, flags: Sequence[dict], week: Optional[int] = None) -> str:
    where = f" · Week {week}" if week is not None else ""
    if not flags:
        return f"<b>{e(site_name)}</b>{where}\n\n✅ No open flags"
    return f"<b>{e(site_name)}</b>{where} · {len(flags)} open\n\n" \
        + "\n".join(flag_short(f, with_id=True) for f in list(flags)[:12]) \
        + (f"\n<i>+{len(flags) - 12} more on the dashboard</i>" if len(flags) > 12 else "") \
        + "\n\nTap a flag to resolve it or add a note 👇"


def resolved_list(site_name: str, flags: Sequence[dict]) -> str:
    """Flags that were closed, newest first."""
    if not flags:
        return f"<b>{e(site_name)}</b> · resolved\n\nNothing resolved yet."
    lines = [f"<b>{e(site_name)}</b> · recently resolved", ""]
    for f in list(flags)[:10]:
        who = f.get("resolved_by_name") or "auto"
        when = f" {day(f['resolved_at'])}" if f.get("resolved_at") else ""
        lines.append(f"✅ <code>#{f['id']}</code> {e(flag_label(f))}  <i>· {e(who)}{when}</i>")
    return "\n".join(lines)


ACTION_TEXT = {"resolved": "✅ resolved", "reopened": "↩️ reopened", "comment": "💬"}
SOURCE_TEXT = {"telegram": "Telegram", "dashboard": "dashboard"}


def _update_line(u: dict) -> str:
    note = f" “{e(u['note'])}”" if u.get("note") else ""
    return (f"• {e(u['author_name'])} {ACTION_TEXT[u['action']]}{note}  "
            f"<i>{day(u['created_at'])}, {SOURCE_TEXT[u['source']]}</i>")


def flag_card(site_name: str, f: dict, zone_name: Optional[str], creator: Optional[str],
              updates: Sequence[dict]) -> str:
    wk = f" · Week {f['week']}" if f.get("week") else ""
    where = e(site_name) + (f" · {e(zone_name)}" if zone_name else "")
    by = (f"Reported by {e(creator)}" if creator
          else "On-site report" if f["type"] == "site_report" else "Raised by the system")
    if f["resolved"]:
        state = "✅ <b>Resolved</b>" + (f" by {e(f['resolved_by_name'])}" if f.get("resolved_by_name")
                                       else " (no longer applies)")
        if f.get("resolution_note") and not updates:      # otherwise it is in the updates below
            state += f"\n     <i>“{e(f['resolution_note'])}”</i>"
    else:
        state = "🔴 <b>Open</b>"
    lines = [f"{flag_icon(f)} <b>#{f['id']} {e(flag_label(f))}</b>{wk}", f"<i>{where}</i>", "",
             e(f["message"]) + (" 📷" if f.get("photo_url") else ""), f"<i>{by}, {day(f['created_at'])}</i>",
             "", state]
    if updates:
        lines += ["", "<b>Updates</b>"] + [_update_line(u) for u in list(updates)[-5:]]
        if len(updates) > 5:
            lines.append(f"<i>+{len(updates) - 5} earlier on the dashboard</i>")
    return "\n".join(lines)


def ask_note(f: dict, action: str) -> str:
    what = f"<b>#{f['id']} {e(flag_label(f))}</b>"
    if action == "resolved":
        return f"✅ Resolving {what}\n\nWhat was done? Type a short note 👇\n<i>or tap Resolve without a note</i>"
    if action == "reopened":
        return f"↩️ Reopening {what}\n\nWhy? Type a short note 👇"
    return f"💬 Note on {what}\n\nType it now 👇"


def flag_notice(site_name: str, f: dict, u: dict) -> str:
    """Telegram message to the site's other RTOs when someone acts on a flag."""
    if u.get("new_report"):
        head = f"📍 <b>New report</b> from {e(u['author_name'])}"
    else:
        head = {"resolved": "✅ <b>Resolved</b>", "reopened": "↩️ <b>Reopened</b>",
                "comment": "💬 <b>New note</b>"}[u["action"]] \
            + f" by {e(u['author_name'])} ({SOURCE_TEXT[u['source']]})"
    lines = [head, f"<i>{e(site_name)}</i>", "", flag_short(f, with_id=True)]
    if u.get("note") and not u.get("new_report"):
        lines.append(f"<i>“{e(u['note'])}”</i>")
    return "\n".join(lines)


def compare(site_name: str, a: dict, b: dict, payable_between: Optional[float], currency: str,
            flags_between: Sequence[dict]) -> str:
    change = b["progress_percent"] - a["progress_percent"]
    lines = [
        f"<b>{e(site_name)}</b> · Week {a['week']} → {b['week']}",
        f"<i>{span(a['period_end'], b['period_end'])}</i>",
        "",
        f"📈 {num(a['progress_percent'])}% → <b>{num(b['progress_percent'])}%</b>  ({signed(change)})",
        f"🎯 {a['confidence']['score']}% → {b['confidence']['score']}% confident",
        f"💵 <b>{money(payable_between, currency)}</b> payable in between",
    ]
    if flags_between:
        lines.append(f"🚩 {len(flags_between)} flag{'s' if len(flags_between) != 1 else ''} in between")
    return "\n".join(lines)


def answer(site_name: str, text: str) -> str:
    return f"{e(text)}\n\n<i>— {e(site_name)}, from measured data</i>"


HELP = """<b>Ask me about your sites</b>

Tap the buttons, or just type a question:
<i>how far is spidle in week 4?</i>

/sites · pick a site
/status · latest numbers
/week 4 · one week
/compare 2 6 · what changed, week 2 → 6
/payment 4 · what's payable
/flags · open issues, tap one to resolve
/resolve 12 note · close flag #12
/note 12 text · comment on flag #12
/flag z3 note · report from site 📷

<i>Lead RTO: /pending, /approve</i>"""
