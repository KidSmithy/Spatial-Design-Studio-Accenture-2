"""
Telegram message text (HTML parse mode) built from summary_service views. Pure functions.
Every number shown comes from the stored data; anything missing is written as "not measured".
"""
import datetime
from html import escape
from typing import List, Optional, Sequence

SEVERITY_ICON = {"critical": "🔴", "warning": "🟠", "info": "🔵"}


def e(x) -> str:
    return escape(str(x), quote=False)


def bar(score: int, width: int = 10) -> str:
    filled = max(0, min(width, int(score / 100 * width + 0.5)))  # half rounds up (round() would give 65% six blocks)
    return "▰" * filled + "▱" * (width - filled)


def day(iso: str) -> str:
    return datetime.date.fromisoformat(iso[:10]).strftime("%d %b %Y")


def money(amount: Optional[float], currency: str) -> str:
    if amount is None:
        return "not measured"
    sym = "S$" if currency == "SGD" else f"{currency} "
    return f"{sym}{amount:,.2f}"


def confidence_lines(conf: dict, indent: str = "   ") -> List[str]:
    lines = [f"🎯 Confidence: {bar(conf['score'])} <b>{conf['score']}%</b>"]
    lines += [f"{indent}• {e(r['message'])} (−{r['penalty']})" for r in conf["reasons"]]
    if not conf["reasons"]:
        lines.append(f"{indent}• All cameras clear and in agreement")
    return lines


def flag_lines(flags: Sequence[dict], limit: int = 6) -> List[str]:
    if not flags:
        return ["✅ Flags: none open"]
    lines = [f"⚠️ Flags ({len(flags)} open):"]
    for f in list(flags)[:limit]:
        wk = f"wk {f['week']}: " if f.get("week") else ""
        photo = " 📷" if f.get("photo_url") else ""
        lines.append(f"   {SEVERITY_ICON.get(f['severity'], '•')} {wk}{e(f['message'])}{photo}")
    if len(flags) > limit:
        lines.append(f"   … and {len(flags) - limit} more on the dashboard")
    return lines


def week_summary(s: dict, area_is_placeholder: bool) -> str:
    """The answer to /week."""
    p = s["payment"]
    lines = [
        f"🏗 <b>{e(s['site_name'])}</b> · Week {s['week']}",
        f"📅 {day(s['period_start'])} – {day(s['period_end'])}",
        f"📈 Progress: <b>{s['progress_percent']:.1f}%</b> ({s['delta_percent']:+.1f} pts)",
        *confidence_lines(s["confidence"]),
        f"📐 Quantity: {e(_qty(p))}" + (" <i>(placeholder site area)</i>" if area_is_placeholder and p["quantity"] is not None else ""),
        f"💵 {e(p['formula'])}",
        *flag_lines(s["flags"]),
    ]
    return "\n".join(lines)


def _qty(p: dict) -> str:
    unit = {"m2": "m²", "m3": "m³"}.get(p["unit"], p["unit"])
    return "not measured" if p["quantity"] is None else f"{p['quantity']:,.2f} {unit}"


def status(site: dict, flags: Sequence[dict]) -> str:
    l = site["latest"]
    if l is None:
        return f"🏗 <b>{e(site['name'])}</b>\nNo weeks measured yet."
    return "\n".join([
        f"🏗 <b>{e(site['name'])}</b> · latest: Week {l['week']} ({day(l['date'])})",
        f"📈 Progress: <b>{l['progress_percent']:.1f}%</b> ({l['delta_percent']:+.1f} pts this week)",
        *confidence_lines(l["confidence"]),
        f"💵 Total payable to date: {money(site['total_amount'], site['currency'])}",
        *flag_lines(flags),
    ])


def sites_list(sites: Sequence[dict]) -> str:
    if not sites:
        return "You have no sites yet. Ask the lead RTO to add you."
    lines = ["<b>Your sites</b>"]
    for s in sites:
        l = s["latest"]
        prog = f"{l['progress_percent']:.1f}% · wk {l['week']} · confidence {l['confidence']['score']}%" if l else "not measured"
        lines.append(f"• <code>{e(s['id'])}</code> {e(s['name'])}: {prog}")
    lines.append("\nUse the code in commands, e.g. <code>/status {}</code>".format(e(sites[0]["id"])))
    return "\n".join(lines)


def payment(s: dict, totals: dict) -> str:
    p = s["payment"]
    lines = [
        f"💵 <b>{e(s['site_name'])}</b> · Week {s['week']} ({day(s['period_start'])} – {day(s['period_end'])})",
        f"{e(p['formula'])}",
        f"🎯 Measured with {s['confidence']['score']}% confidence",
        f"Σ Site total to date: {money(totals['amount'], totals['currency'])}",
    ]
    anomalies = [f for f in s["flags"] if f["type"] in ("velocity", "payment_mismatch")]
    if anomalies:
        lines += flag_lines(anomalies)
    return "\n".join(lines)


def flags_list(site_name: str, flags: Sequence[dict], week: Optional[int] = None) -> str:
    where = f" · Week {week}" if week is not None else ""
    return f"🚩 <b>{e(site_name)}</b>{where}\n" + "\n".join(flag_lines(flags, limit=15))


def compare(site_name: str, a: dict, b: dict, payable_between: Optional[float], currency: str,
            flags_between: Sequence[dict]) -> str:
    change = b["progress_percent"] - a["progress_percent"]
    lines = [
        f"🔍 <b>{e(site_name)}</b> · Week {a['week']} → Week {b['week']}",
        f"📅 {day(a['period_end'])} → {day(b['period_end'])}",
        f"📈 Progress: {a['progress_percent']:.1f}% → <b>{b['progress_percent']:.1f}%</b> ({change:+.1f} pts)",
        f"🎯 Confidence: {a['confidence']['score']}% → {b['confidence']['score']}%",
        f"💵 Payable for weeks {a['week'] + 1}–{b['week']}: {money(payable_between, currency)}",
    ]
    seen = [c for c in b["cameras"] if c.get("change_since_previous_week")]
    if seen:
        lines.append(f"🛰 Week {b['week']} camera notes:")
        lines += [f"   • {e(c['camera_label'])}: {e(c['change_since_previous_week'])}" for c in seen[:3]]
    lines += flag_lines(flags_between)
    return "\n".join(lines)


HELP = """<b>Site query bot</b>
Ask me about site progress, confidence, payments and flags. Answers come only from the stored
camera measurements; if something was not measured, I say so.

<b>Ask in plain words</b>, e.g. <i>how much did spidle progress in week 4?</i>

<b>Commands</b>
/sites · your sites
/status [site] · latest progress, confidence, open flags
/week [n] [site] · one week's summary (latest if no n)
/compare &lt;a&gt; &lt;b&gt; [site] · what changed between two weeks
/payment [week] [site] · quantity × rate = amount
/flags [week] [site] · open flags
/flag &lt;zone&gt; &lt;message&gt; · file an on-site report (attach a photo with this as its caption)

<b>Lead RTO</b>
/pending · users waiting for approval
/approve &lt;user_id&gt; &lt;rto|lead_rto&gt; &lt;site,site|all&gt;

[site] can be left out: I use the site you last asked about, or your only site."""
