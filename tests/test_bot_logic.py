"""Bot command logic on the in-memory store: whitelist access, queries, zones, flags, on-site reports."""
import datetime
from types import SimpleNamespace

import pytest

from backend.services.claim_service import ClaimService
from backend.services.issue_service import IssueService, week_for
from backend.services.site_check_service import SiteCheckService
from backend.services.summary_service import SummaryService
from backend.telegram_bot import formatting as fmt
from backend.telegram_bot.logic import BotLogic, Sender
from tests.fakes import demo_store

LEAD, RTO, STRANGER = 111, 333, 444
TODAY = datetime.date(2026, 12, 2)


def scan(week, date, clearance, scraped):
    """A weekly scan as /api/timeline gives it (what Emma's monthly claim is calculated from)."""
    return SimpleNamespace(week=week, date=date, clearance_percent=clearance, surface_scraped_pct=scraped)


SCANS = {"demo": [scan(1, "2026-11-24", 10, 5), scan(2, "2026-12-01", 30, 20), scan(3, "2026-12-08", 50, 25)]}
TIMELINE = {}       # site -> dashboard timeline dates; missing = timeline unknown, every flag shown


def dm(uid, name="User"):
    return Sender(user_id=uid, name=name, username=None, chat_id=uid, chat_type="private")


@pytest.fixture(autouse=True)
def real_dates(monkeypatch):
    """Tests do not depend on DEMO_TODAY in a developer's .env."""
    from backend.config import settings
    monkeypatch.setattr(settings, "DEMO_TODAY", "")
    monkeypatch.setattr(settings, "BOT_OPEN_ACCESS", False)


@pytest.fixture
def env():
    store = demo_store()
    store.sites["other"] = {**store.sites["demo"], "id": "other", "name": "Other Site"}
    bot = BotLogic(store, SummaryService(store), lead_ids=[LEAD], today=lambda: TODAY,
                   claims=ClaimService(store, scans=lambda site_id: SCANS.get(site_id, [])),
                   timeline=lambda site_id: TIMELINE.get(site_id),
                   checks=SiteCheckService(store, milestones=lambda site_id: SCANS.get(site_id, [])),
                   issues=IssueService(store, week_one=lambda site_id: datetime.date(2026, 10, 6)))
    bot.handle(dm(LEAD, "Lead"), "start", [])                    # env id: added to the whitelist on first use
    store.add_lead_rto(RTO, "Rita", site_ids=["demo"])           # whitelisted for one site only
    return bot, store, store.photos


def test_env_lead_is_added_to_whitelist(env):
    _, store, _ = env
    assert store.get_lead_rto(LEAD)["name"] == "Lead" and store.get_lead_rto(LEAD)["site_ids"] is None


def test_strangers_are_not_authorised_for_anything(env):
    bot, store, _ = env
    for cmd, args in (("start", []), ("status", []), ("flags", []), ("view", ["1"]), ("frobnicate", [])):
        r = bot.handle(dm(STRANGER), cmd, args)
        assert "Not authorised" in r.reply and str(STRANGER) in r.reply and not r.buttons and not r.notify
    assert store.get_lead_rto(STRANGER) is None
    assert "How this bot works" in bot.handle(dm(STRANGER), "help", []).reply


def test_inactive_lead_rto_loses_access(env):
    bot, store, _ = env
    store.lead_rtos[RTO]["active"] = False
    assert "Not authorised" in bot.handle(dm(RTO), "status", []).reply


def test_rto_cannot_see_other_sites(env):
    bot, _, _ = env
    assert "do not have access to 'other'" in bot.handle(dm(RTO), "status", ["other"]).reply
    assert "Other Site" not in bot.handle(dm(RTO), "sites", []).reply
    assert "Other Site" in bot.handle(dm(LEAD), "sites", []).reply


def test_site_is_remembered_between_queries(env):
    bot, _, _ = env
    assert "Demo Site" in bot.handle(dm(RTO), "status", []).reply           # only one site
    assert "which site?" in bot.handle(dm(LEAD), "status", []).reply        # lead sees two: picks one
    assert "Other Site" in bot.handle(dm(LEAD), "status", ["other"]).reply
    assert "of 'other'" in bot.handle(dm(LEAD), "week", ["2"]).reply       # remembered (no weeks there)
    assert "Demo Site" in bot.handle(dm(LEAD), "week", ["2", "demo"]).reply


def test_removed_workflow_commands_are_unknown(env):
    bot, _, _ = env
    for cmd in ("issue", "linkgroup", "payment", "approve", "pending"):
        assert "Unknown command" in bot.handle(dm(LEAD), cmd, ["2"]).reply


def test_week_summary_has_confidence_and_no_payment(env):
    bot, _, _ = env
    text = bot.handle(dm(RTO), "week", ["3"]).reply
    assert "<b>40%</b> done" in text and "+30 this week" in text and "<b>65%</b> confident" in text and "▰" in text
    assert "Camera 2: view blocked" in text and "S$" not in text and "payable" not in text.lower()
    assert len(text) < 400


def test_week_without_number_gives_latest(env):
    bot, store, _ = env
    latest = store.list_progress("demo")[-1]["week"]
    assert f"Week {latest}" in bot.handle(dm(RTO), "week", []).reply


def test_flags_hide_payment_checks(env):
    bot, store, _ = env
    SummaryService(store).refresh_flags("demo")
    assert any(f["type"] == "payment_mismatch" for f in store.flags)
    text = bot.handle(dm(RTO), "flags", []).reply
    assert "<b>Demo Site</b>" in text and "Payment" not in text and "payment" not in text


def test_status_has_no_sub_zones(env):
    """Each site (Zone 1-4) is one area: the zones table only holds unsurveyed placeholder splits."""
    bot, _, _ = env
    r = bot.handle(dm(RTO), "status", [])
    flat = [d for row in r.buttons for _, d in row]
    assert not any(d.startswith("zone") for d in flat) and "📍" not in str(r.buttons)
    assert flat == ["checkok demo", "checkno demo", "week demo 3", "compare demo 1 3", "menu"]   # site check first
    assert "Site check · Week 3</b> (camera 50%): not checked on site yet" in r.reply
    assert r.buttons[0] == [("✅ Week 3 is right", "checkok demo"), ("❌ Correct Week 3 📷", "checkno demo")]
    assert "Unknown command" in bot.handle(dm(RTO), "zone", ["2"]).reply


# ---- the flag workflow: resolve, defer, dispute only ----------------------------------------

def _open_flag(store):
    SummaryService(store).refresh_flags("demo")
    return next(f for f in store.flags if f["site_id"] == "demo" and f["status"] == "open"
                and f["type"] == "velocity")


def _labels(r):
    return [label for row in r.buttons for label, _ in row]


def test_card_offers_only_resolve_defer_dispute(env):
    bot, store, _ = env
    f = _open_flag(store)
    card = bot.handle(dm(RTO), "view", [str(f["id"])])
    assert "🔴 <b>Open</b>" in card.reply
    assert _labels(card) == ["✅ Resolve", "⏸ Defer", "❌ Dispute", "‹ Flags", "🏠 Menu"]
    assert "Acknowledge" not in str(card.buttons) and "Photo" not in str(card.buttons)


def test_resolve_is_one_confirmed_tap(env):
    bot, store, photos = env
    f = _open_flag(store)
    ask = bot.handle(dm(RTO), "resolve", [str(f["id"])])
    assert "as resolved?" in ask.reply and f["status"] == "open"
    assert ask.buttons == [[("✅ Yes, resolved", f"resolve {f['id']} yes")],
                           [("📝 Resolved, add a note", f"resolve {f['id']} note")], [("Cancel", f"view {f['id']}")]]
    r = bot.handle(dm(RTO, "Rita"), "resolve", [str(f["id"]), "yes"])
    assert f["status"] == "resolved" and f["resolved"] and f["resolved_by"] == RTO and f["status_changed_by"] == "Rita"
    assert "✅ <b>Resolved</b> by Lead RTO" in r.reply and "Saved to the dashboard, 1 other Lead RTO told" in r.reply
    assert [n.chat_id for n in r.notify] == [LEAD] and not store.uploads and not photos
    [ev] = store.flag_events
    assert (ev["action"], ev["from_status"], ev["to_status"], ev["source"]) == ("resolve", "open", "resolved", "telegram")
    assert not [b for b in _labels(r) if b.startswith(("✅", "⏸", "❌"))]          # nothing left to do
    SummaryService(store).refresh_flags("demo")                                     # stays resolved
    assert f["status"] == "resolved"
    assert f"#{f['id']}" in bot.handle(dm(LEAD), "flags", ["demo", "done"]).reply


def test_dispute_takes_a_short_reason(env):
    bot, store, _ = env
    f = _open_flag(store)
    assert "Why is the AI reading wrong?" in bot.handle(dm(RTO), "dispute", [str(f["id"])]).reply
    r = bot.take_text(dm(RTO), "truck hid the cleared area")
    assert f["status"] == "disputed" and f["dispute_reason"] == "truck hid the cleared area" and f["corrected_value"] is None
    assert "❌ <b>Disputed</b>" in r.reply and "truck hid the cleared area" in r.reply
    bot.handle(dm(RTO), "dispute", [])                               # usage error, no crash


def test_defer_takes_a_date_then_a_reason(env):
    bot, store, _ = env
    f = _open_flag(store)
    ask = bot.handle(dm(RTO), "defer", [str(f["id"])])
    assert ("+10 days", f"deferdate {f['id']} 2026-12-12") in [b for row in ask.buttons for b in row]
    assert "couldn't read that date" in bot.take_text(dm(RTO), "soonish").reply
    assert "Why can't it be fixed yet?" in bot.take_text(dm(RTO), "10 days").reply
    r = bot.take_text(dm(RTO), "waiting for the excavator")
    assert f["status"] == "deferred" and f["deferred_until"] == "2026-12-12" and f["defer_reason"] == "waiting for the excavator"
    assert "until <b>12 Dec</b>" in r.reply
    assert "⏸ till 12 Dec" in bot.handle(dm(RTO), "flags", []).reply
    bot.handle(dm(RTO), "defer", [])                                 # usage error, no crash
    assert bot.handle(dm(RTO), "deferdate", [str(f["id"]), "2026-12-20"]).reply.startswith("⚠️")   # nothing pending


def test_defer_by_button_and_past_dates_refused(env):
    bot, store, _ = env
    f = _open_flag(store)
    bot.handle(dm(RTO), "defer", [str(f["id"])])
    assert "Why can't" in bot.handle(dm(RTO), "deferdate", [str(f["id"]), "2026-12-05"]).reply
    bot.take_text(dm(RTO), "rain")
    assert f["deferred_until"] == "2026-12-05"
    bot.handle(dm(RTO), "dispute", [str(f["id"]), "reading", "is", "wrong"])   # deferred -> disputed
    bot.handle(dm(RTO), "defer", [str(f["id"])])
    assert "cannot be in the past" in bot.take_text(dm(RTO), "2026-11-01").reply


def test_status_rules_are_enforced(env):
    bot, store, _ = env
    f = _open_flag(store)
    bot.handle(dm(RTO), "dispute", [str(f["id"]), "wrong"])
    assert "cannot be disputed now" in bot.handle(dm(RTO), "dispute", [str(f["id"])]).reply
    bot.handle(dm(RTO), "resolve", [str(f["id"]), "yes"])
    assert f["status"] == "resolved"
    for cmd in ("dispute", "defer", "resolve"):
        assert "cannot be" in bot.handle(dm(RTO), cmd, [str(f["id"])]).reply


def test_removed_actions_are_unknown(env):
    bot, store, _ = env
    f = _open_flag(store)
    for cmd in ("ack", "acknowledge", "note", "addto", "nodval", "flag", "update"):
        assert "Unknown command" in bot.handle(dm(RTO), cmd, [str(f["id"]), "x"]).reply
    assert f["status"] == "open" and not store.flag_events


def test_prompt_is_cancelled_by_a_command(env):
    bot, store, _ = env
    f = _open_flag(store)
    bot.handle(dm(RTO), "dispute", [str(f["id"])])
    bot.handle(dm(RTO), "status", [])
    assert bot.take_text(dm(RTO), "hello") is None and not store.flag_events


def test_cannot_see_or_act_on_other_sites_flags(env):
    bot, store, _ = env
    other = store.add_flag({"site_id": "other", "type": "obstruction", "severity": "info",
                            "source": "system", "message": "x"})
    for cmd in ("view", "resolve", "dispute", "defer"):
        assert "There is no flag" in bot.handle(dm(RTO), cmd, [str(other["id"]), "yes"]).reply
    assert other["status"] == "open"


# ---- photos are not used ----------------------------------------------------------------------

def test_photos_are_not_stored(env):
    bot, store, photos = env
    r = bot.take_photo(dm(RTO, "Rita"))
    assert "doesn't take photos" in r.reply and not store.uploads and not photos


# ---- progress summary: sites still in progress only -----------------------------------------

def test_finished_sites_are_left_out_of_site_status(env):
    bot, store, _ = env
    pick = bot.handle(dm(LEAD), "status", [])
    assert "Site status</b> · which site?" in pick.reply and "<b>40%</b> done" in pick.reply
    assert [d for row in pick.buttons for _, d in row] == ["status demo", "status other", "menu"]
    store.progress.append({**store.progress[-1], "site_id": "other", "week": 1, "progress_percent": 100, "delta_percent": 100})
    r = bot.handle(dm(LEAD), "status", [])                       # one site left in progress: straight to it
    assert "Demo Site</b> · Week 3" in r.reply and "Other Site" not in r.reply
    fin = bot.handle(dm(LEAD), "finance", [])                    # finance and flags still list every site
    assert "Other Site" in fin.reply and "finance other" in str(fin.buttons)


def test_all_sites_finished():
    assert "All your sites are finished" in fmt.site_picker("status", [], completed=2)


def test_menu_is_three_steps(env):
    bot, _, _ = env
    r = bot.handle(dm(LEAD), "menu", [])
    assert r.buttons == [[("📊 1. Site status", "status")], [("💰 2. Finance", "finance")], [("🚩 3. Flags", "flags")],
                         [("📋 4. Site check", "check")], [("📝 5. Report a discrepancy", "report")],
                         [("❓ How this bot works", "help")]]
    flags = bot.handle(dm(LEAD), "flags", [])
    assert "Flags</b> · which site?" in flags.reply and ("🏗 Demo Site (0)", "flags demo") in [b for row in flags.buttons for b in row]
    for screen in (bot.handle(dm(RTO), "status", []), bot.handle(dm(RTO), "finance", []), bot.handle(dm(RTO), "flags", []),
                   bot.handle(dm(RTO), "week", ["2"])):
        assert screen.buttons[-1][-1] == ("🏠 Menu", "menu")      # every screen ends with the menu


# ---- finance: the monthly claim, recommended or questioned ----------------------------------

def test_claim_shows_emmas_monthly_numbers(env):
    bot, _, _ = env
    r = bot.handle(dm(RTO), "finance", [])
    # December: start = last scan before December (24 Nov), end = last December scan (8 Dec)
    assert "Finance · December 2026 claim" in r.reply and "24 Nov → 08 Dec" in r.reply and "month still running" in r.reply
    assert "Structure clearance" in r.reply and "10% → 50%  (+40 pts)  <b>S$288,000</b>" in r.reply
    assert "Debris / scraping" in r.reply and "S$96,000" in r.reply
    assert "Claim to date: S$384,000" in r.reply and "Not reviewed yet" in r.reply and "releases money" in r.reply
    flat = [d for row in r.buttons for _, d in row]
    assert "claimok demo 2026-12" in flat and "claimq demo 2026-12" in flat and "finance demo 2026-11" in flat
    assert all(len(d.encode()) <= 64 for d in flat)
    nov = bot.handle(dm(RTO), "finance", ["2026-11"])
    assert "November 2026" in nov.reply and "Claim this month: S$0" in nov.reply and "counts from its first scan" in nov.reply


def test_recommend_asks_to_confirm_then_saves_and_tells_the_other_rtos(env):
    bot, store, _ = env
    ask = bot.handle(dm(RTO), "claimok", ["demo", "2026-12"])
    assert "Recommend <b>S$384,000</b>" in ask.reply and not getattr(store, "claim_reviews", [])
    r = bot.handle(dm(RTO, "Rita"), "claimok", ["demo", "2026-12", "yes"])
    [rev] = store.claim_reviews
    assert (rev["decision"], rev["amount_sgd"], rev["actor_name"], rev["source"], rev["period_end"]) == \
        ("recommended", 384_000, "Rita", "telegram", "2026-12-08")
    assert "Saved to the dashboard, 1 other Lead RTO told" in r.reply and "✅ <b>Recommended</b> by Lead RTO" in r.reply
    assert "claimok" not in str(r.buttons) and "claimq demo 2026-12" in str(r.buttons)   # can still change their mind
    assert [n.chat_id for n in r.notify] == [LEAD] and "S$384,000" in r.notify[0].text


def test_question_needs_a_reason(env):
    bot, store, _ = env
    ask = bot.handle(dm(RTO), "claimq", ["demo", "2026-12"])
    assert "What is wrong" in ask.reply
    r = bot.take_text(dm(RTO, "Rita"), "slab not poured in the east bay")
    [rev] = store.claim_reviews
    assert rev["decision"] == "questioned" and rev["reason"] == "slab not poured in the east bay"
    assert "❓ <b>Questioned</b>" in r.reply and "east bay" in r.reply


def test_new_scans_after_a_review_are_pointed_out(env):
    bot, store, _ = env
    bot.handle(dm(RTO), "claimok", ["demo", "2026-12", "yes"])
    SCANS["demo"].append(scan(4, "2026-12-15", 60, 30))
    try:
        r = bot.handle(dm(RTO), "finance", ["2026-12"])
        assert "New scans changed the claim since then (it was S$384,000)" in r.reply
        assert "claimok demo 2026-12" in str(r.buttons)               # can recommend the new amount
    finally:
        SCANS["demo"].pop()


def test_claim_for_a_month_without_scans(env):
    bot, _, _ = env
    assert "No scans in 2025-01" in bot.handle(dm(RTO), "finance", ["2025-01"]).reply
    assert "no weekly scans yet" in bot.handle(dm(LEAD), "finance", ["other"]).reply




def test_flags_on_weeks_missing_from_the_dashboard_timeline_are_hidden(env):
    """Like Civil: weekly_progress has weeks the dashboard timeline does not, so their flags are hidden."""
    bot, store, _ = env
    SummaryService(store).refresh_flags("demo")
    week3 = [f for f in store.flags if f["site_id"] == "demo" and f["week"] == 3 and f["type"] != "payment_mismatch"]
    assert week3                                                   # demo week 3 (2025-01-15) has flags
    store.add_flag({"site_id": "demo", "type": "site_report", "severity": "warning", "source": "telegram",
                    "message": "stockpile at gate"})                # an earlier on-site report: no week
    TIMELINE["demo"] = {"2025-01-01", "2025-01-08"}                # the dashboard only has weeks 1 and 2
    try:
        r = bot.handle(dm(RTO), "flags", [])
        assert not any(f"view {f['id']}" in str(r.buttons) for f in week3)
        rid = next(f["id"] for f in store.flags if f["type"] == "site_report")
        assert f"view {rid}" in str(r.buttons)                     # on-site reports have no week: always shown
    finally:
        TIMELINE.pop("demo")
    assert all(f"view {f['id']}" in str(bot.handle(dm(RTO), "flags", []).buttons) for f in week3[:9])


def test_leftover_demo_flags_are_never_shown(env):
    bot, store, _ = env
    demo = store.add_flag({"site_id": "demo", "week": 2, "type": "debris", "severity": "warning", "source": "system",
                           "message": "Debris not cleared (demo)", "dedupe_key": "demo:demo:1"})
    assert f"view {demo['id']}" not in str(bot.handle(dm(RTO), "flags", []).buttons)
    assert "There is no flag" in bot.handle(dm(RTO), "view", [str(demo["id"])]).reply






def test_compare(env):
    bot, _, _ = env
    text = bot.handle(dm(RTO), "compare", ["1", "3"]).reply
    assert "0% → <b>40%</b>  (+40)" in text and "S$" not in text


def test_compare_without_weeks_uses_first_and_latest(env):
    bot, store, _ = env
    weeks = [p["week"] for p in store.list_progress("demo")]
    assert f"Week {weeks[0]} → {weeks[-1]}" in bot.handle(dm(RTO), "compare", []).reply
    assert f"Week 2 → {weeks[-1]}" in bot.handle(dm(RTO), "compare", ["2"]).reply
    assert "Pick two different weeks" in bot.handle(dm(RTO), "compare", ["2", "2"]).reply


def test_bad_input_is_explained(env):
    bot, _, _ = env
    assert "must be a number" in bot.handle(dm(RTO), "week", ["three"]).reply
    assert "not been measured" in bot.handle(dm(RTO), "week", ["99"]).reply
    assert "Unknown command" in bot.handle(dm(RTO), "frobnicate", []).reply


def test_buttons_navigate_weeks_and_views(env):
    bot, _, _ = env
    r = bot.handle(dm(RTO), "week", ["2"])
    flat = [d for row in r.buttons for _, d in row]
    assert flat == ["week demo 1", "week demo 3", "status demo", "menu"]   # weeks, back to the site, menu
    assert all(len(d.encode()) <= 64 for d in flat)             # Telegram's callback data limit
    first = bot.handle(dm(RTO), "week", ["1"])
    assert not any(d.startswith("week demo 0") for row in first.buttons for _, d in row)
    lead = [d for row in bot.handle(dm(LEAD), "sites", []).buttons for _, d in row]
    assert lead == ["status demo", "status other", "menu"]


def test_start_shows_sites_with_buttons(env):
    bot, _, _ = env
    r = bot.handle(dm(RTO, "Rita"), "start", [])
    assert "Hi Rita" in r.reply and "What do you want to do?" in r.reply
    assert [d for row in r.buttons for _, d in row] == ["status", "finance", "flags", "check", "report", "help"]


def test_short_flag_lines():
    f = {"type": "velocity", "severity": "warning", "week": 4,
         "message": "Progress jumped +43.0 pts in one week (S$129,000.00 payable). Check the frames before issuing payment."}
    assert fmt.flag_short(f) == "🟠 Wk 4 · Big jump +43 pts"
    stall = {"type": "velocity", "severity": "warning", "week": 5,
             "message": "No measurable progress for 52 weeks (weeks 5-56, 2025-01-01 to 2025-12-31); still at 8.0%."}
    assert fmt.flag_short(stall) == "🟠 Wk 5 · No progress for 52 weeks, stuck at 8%"
    assert fmt.money(129000.0) == "S$129,000" and fmt.money(12.5) == "S$12.50" and fmt.money(None) == "not measured"


def test_html_is_escaped():
    assert fmt.e("<b>x</b> & y") == "&lt;b&gt;x&lt;/b&gt; &amp; y"
    assert fmt.bar(65) == "▰▰▰▰▰▰▰▱▱▱" and fmt.bar(0) == "▱" * 10 and fmt.bar(100) == "▰" * 10


# ---- site check: the Lead RTO checks this week's AI reading on site --------------------------

def test_site_check_shows_this_weeks_ai_reading(env):
    bot, _, _ = env
    r = bot.handle(dm(RTO), "check", [])
    assert "Site check" in r.reply and "Week 3" in r.reply and "camera reads <b>50%</b>" in r.reply and "last week 30%" in r.reply
    assert "Is 50% right?" in r.reply and r.buttons[0] == [("✅ Yes, it matches", "checkok demo"), ("❌ No, correct it", "checkno demo")]
    assert "Not checked on site yet" in r.reply
    assert r.buttons[0] == [("✅ Yes, it matches", "checkok demo"), ("❌ No, correct it", "checkno demo")]


def test_site_check_verified_in_one_tap(env):
    bot, store, _ = env
    r = bot.handle(dm(RTO, "Rita"), "checkok", ["demo"])
    [c] = store.site_checks
    assert (c["decision"], c["week"], c["week_date"], c["ai_value"], c["rto_value"]) == ("verified", 3, "2026-12-08", 50.0, None)
    assert "Confirmed</b>" in r.reply and "50% matches the site" in r.reply and [n.chat_id for n in r.notify] == [LEAD]


def test_site_check_dispute_needs_figure_reason_and_photo(env):
    bot, store, photos = env
    ask = bot.handle(dm(RTO), "checkno", ["demo"])
    assert ask.buttons[0] == [("49%", "checkval demo 49"), ("48%", "checkval demo 48"), ("44%", "checkval demo 44"),
                              ("30%", "checkval demo 30")]                       # AI 50%, last week 30%
    assert "between 0 and 100" in bot.take_text(dm(RTO), "about half").reply      # asks again
    assert "What did you see?" in bot.handle(dm(RTO), "checkval", ["demo", "45"]).reply
    assert "Send one photo" in bot.take_text(dm(RTO), "east bay slab not poured").reply
    assert "Send a photo (not text)" in bot.take_text(dm(RTO), "no photo").reply
    confirm = bot.take_photo(dm(RTO), b"jpegbytes")
    assert "camera 50% → your figure <b>45%</b>" in confirm.reply and confirm.buttons[0] == [("✅ Submit", "checksave demo")]
    assert not getattr(store, "site_checks", [])                                   # nothing saved before Submit
    r = bot.handle(dm(RTO, "Rita"), "checksave", ["demo"])
    [c] = store.site_checks
    assert (c["decision"], c["ai_value"], c["rto_value"], c["reason"]) == ("disputed", 50.0, 45.0, "east bay slab not poured")
    assert photos[c["photo_path"]] == b"jpegbytes" and c["photo_path"].startswith("demo/site-checks/")
    assert "Correction saved" in r.reply and "camera <s>50%</s> → your figure <b>45%</b>" in r.reply
    assert "The dashboard shows <b>45%</b> for Week 3" in r.reply and [n.chat_id for n in r.notify] == [LEAD]
    assert "Check it again?" not in r.reply                                       # no second question after saving
    # The correction puts that month's claim up for questioning, with the figures as the reason
    [review] = store.list_claim_reviews("demo", "2026-12")
    assert review["decision"] == "questioned" and review["source"] == "telegram"
    assert review["reason"] == "Week 3 corrected on site: 45% (camera said 50%). east bay slab not poured"
    assert "December claim marked ❓ <b>Questioned</b>" in r.reply


def test_site_check_below_last_week_is_warned(env):
    bot, _, _ = env
    bot.handle(dm(RTO), "checkno", ["demo"])
    bot.handle(dm(RTO), "checkval", ["demo", "25"])
    bot.take_text(dm(RTO), "rework")
    assert "below last week's 30%" in bot.take_photo(dm(RTO), b"x").reply


SENT = datetime.datetime(2026, 12, 15, 2, 42, tzinfo=datetime.timezone.utc)      # 15 Dec 2026, 10:42 in Singapore


def test_photo_with_a_caption_raises_an_issue_for_the_zone_and_week_it_was_sent(env):
    bot, store, photos = env
    r = bot.take_photo(dm(RTO), b"jpeg", "Slab edge not poured", "f1", "image/jpeg", SENT)
    assert "Which zone" in r.reply and ["issuezone demo"] == [d for row in r.buttons for _, d in row if d != "cancel"]
    done = bot.handle(dm(RTO), "issuezone", ["demo"])
    assert "Issue saved" in done.reply and "Week 11" in done.reply
    (issue,) = store.list_issues("demo", [11])
    assert issue["note"] == "Slab edge not poured" and issue["week_date"] == "2026-12-15"
    assert issue["source"] == "telegram" and issue["storage_path"].startswith("demo/issues/")
    assert photos[issue["storage_path"]] == b"jpeg" and "demo" not in bot.awaiting


def test_photo_without_a_caption_asks_for_a_comment_after_the_zone(env):
    bot, store, photos = env
    bot.take_photo(dm(RTO), b"jpeg", None, "f2", "image/jpeg", SENT)
    assert "Type a short comment" in bot.handle(dm(RTO), "issuezone", ["demo"]).reply
    assert "Issue saved" in bot.take_text(dm(RTO), "Rebar exposed at grid C").reply
    assert store.list_issues("demo")[0]["note"] == "Rebar exposed at grid C"


def test_strangers_cannot_raise_issues(env):
    bot, store, photos = env
    assert "Not authorised" in bot.take_photo(dm(STRANGER), b"x").reply and not photos


def test_week_is_counted_from_week_one():
    one = datetime.date(2026, 10, 6)
    assert week_for(datetime.date(2026, 10, 6), one) == (1, one)
    assert week_for(datetime.date(2026, 12, 10), one) == (10, datetime.date(2026, 12, 8))
    assert week_for(datetime.date(2026, 12, 15), one) == (11, datetime.date(2026, 12, 15))
    assert week_for(datetime.date(2026, 9, 1), one)[0] == 1


def test_dispute_replaces_only_that_weeks_figure_on_the_timeline():
    from backend.models.schemas import MilestoneItem, TimelineResponse
    from backend.services.site_check_service import apply_site_checks
    from tests.fakes import demo_store
    store = demo_store()
    mk = lambda w, d, p: MilestoneItem(week=w, date=d, clearance_percent=p, clearance_min_pct=p, clearance_max_pct=p,
                                       spread_pct=0, surface_scraped_pct=0, trees_boxed=0, verdict="SINGLE_SOURCE",
                                       notes="", cameras=[])
    tl = TimelineResponse(total_weeks=2, start_date="2026-12-01", end_date="2026-12-15",
                          milestones=[mk(10, "2026-12-08", 93.0), mk(11, "2026-12-15", 96.0)])
    assert apply_site_checks("demo", tl, store) is tl                              # no checks: unchanged
    store.add_site_check({"site_id": "demo", "week": 11, "week_date": "2026-12-15", "decision": "disputed",
                          "ai_value": 96.0, "rto_value": 90.0, "reason": "east bay", "photo_path": "demo/x.jpg",
                          "actor_name": "Lead RTO"})
    out = apply_site_checks("demo", tl, store)
    w10, w11 = out.milestones
    assert (w11.clearance_percent, w11.ai_clearance_percent, w11.site_check["decision"]) == (90.0, 96.0, "disputed")
    assert w11.site_check["photo_url"].startswith("https://signed")
    assert (w10.clearance_percent, w10.ai_clearance_percent, w10.site_check) == (93.0, None, None)   # earlier weeks untouched
    assert tl.milestones[1].clearance_percent == 96.0                              # the source is never changed


def test_claim_keeps_the_ai_total_when_a_site_check_disputed_a_scan():
    """A disputed site check replaces the end scan's progress; the claim also gives the total on the AI's reading."""
    store = demo_store()
    end = SimpleNamespace(week=3, date="2026-12-08", clearance_percent=40, ai_clearance_percent=50,
                          surface_scraped_pct=25)
    scans = [scan(2, "2026-11-30", 30, 20), end]
    c = ClaimService(store, scans=lambda site_id: scans).claim("demo")
    assert c.ai_total is not None and c.ai_total > c.total
    plain = ClaimService(store, scans=lambda site_id: [scan(2, "2026-11-30", 30, 20), scan(3, "2026-12-08", 50, 25)])
    assert plain.claim("demo").ai_total is None
    assert plain.claim("demo").total == c.ai_total


def test_claim_decision_can_use_the_camera_figure_instead_of_the_site_correction():
    store = demo_store()
    end = SimpleNamespace(week=3, date="2026-12-08", clearance_percent=40, ai_clearance_percent=50,
                          surface_scraped_pct=25)
    svc = ClaimService(store, scans=lambda site_id: [scan(2, "2026-11-30", 30, 20), end])
    assert svc.claim("demo").basis == "site"
    c = svc.review("demo", "2026-12", "recommended", "Lead RTO", "dashboard", basis="camera")
    assert c.basis == "camera" and float(c.review["amount_sgd"]) == c.ai_total > c.total
    assert not c.changed_since_review                       # compared on the basis the decision used
    c = svc.review("demo", "2026-12", "questioned", "Lead RTO", "telegram", reason="check slab")
    assert c.review["basis"] == "camera"                    # no basis given: keeps the latest decision's


def test_report_a_discrepancy_for_a_chosen_week_without_a_percentage(env):
    bot, store, photos = env
    TIMELINE["demo"] = {"2026-12-01", "2026-12-08", "2026-12-15"}
    try:
        weeks = bot.handle(dm(RTO), "report", ["demo"])
        assert "Which week" in weeks.reply and weeks.buttons[0] == [("Week 11 · 15 Dec", "report demo 11")]
        assert "What did you find?" in bot.handle(dm(RTO), "report", ["demo", "11"]).reply
        ask = bot.take_text(dm(RTO), "East wall formwork not started; camera shows it done")
        assert "Send a photo" in ask.reply and ask.buttons[0] == [("💾 Save without photo", "reportsave demo")]
        done = bot.handle(dm(RTO), "reportsave", ["demo"])
        assert "Issue saved" in done.reply and "Week 11" in done.reply
        (issue,) = store.list_issues("demo", [11])
        assert issue["storage_path"] is None and issue["week_date"] == "2026-12-15" and not photos
    finally:
        TIMELINE.pop("demo", None)


def test_report_a_discrepancy_with_a_photo(env):
    bot, store, photos = env
    bot.handle(dm(RTO), "report", ["demo", "10"])
    bot.take_text(dm(RTO), "Rebar exposed")
    assert "Issue saved" in bot.take_photo(dm(RTO), b"jpeg", None, "f9").reply
    (issue,) = store.list_issues("demo", [10])
    assert photos[issue["storage_path"]] == b"jpeg" and issue["note"] == "Rebar exposed"


def test_site_check_offers_a_report_without_a_percentage(env):
    bot, _, _ = env
    rows = bot.handle(dm(RTO), "checkno", ["demo"]).buttons
    assert ("📝 Report without a %", "report demo 3") in [b for row in rows for b in row]


def test_demo_today_dates_a_photo_issue_to_that_day(env, monkeypatch):
    from backend.config import settings
    bot, store, _ = env
    monkeypatch.setattr(settings, "DEMO_TODAY", "2026-12-15")
    sent = datetime.datetime(2026, 12, 10, 2, 0, tzinfo=datetime.timezone.utc)      # really sent on 10 Dec (Week 10)
    bot.take_photo(dm(RTO), b"jpeg", "Slab edge not poured", "f5", "image/jpeg", sent)
    bot.handle(dm(RTO), "issuezone", ["demo"])
    (issue,) = store.list_issues("demo")
    assert issue["week"] == 11 and issue["created_at"].startswith("2026-12-15T10:00")


def test_resolve_with_a_note(env):
    bot, store, _ = env
    f = _open_flag(store)
    assert "Type a short note" in bot.handle(dm(RTO), "resolve", [str(f["id"]), "note"]).reply
    assert f["status"] == "open"                                                   # nothing saved before the note
    r = bot.take_text(dm(RTO, "Rita"), "Hoarding moved, camera view clear again")
    assert f["status"] == "resolved" and f["resolution_note"] == "Hoarding moved, camera view clear again"
    assert "resolved" in r.reply.lower()


def test_open_access_lets_anyone_in_but_a_switched_off_user_stays_out(env, monkeypatch):
    from backend.config import settings
    bot, store, _ = env
    assert "Not authorised" in bot.handle(dm(STRANGER), "start", []).reply
    monkeypatch.setattr(settings, "BOT_OPEN_ACCESS", True)
    assert "What do you want to do?" in bot.handle(dm(STRANGER, "Guest"), "start", []).reply
    assert store.get_lead_rto(STRANGER)["added_by"] == "BOT_OPEN_ACCESS"
    store.get_lead_rto(STRANGER)["active"] = False                     # removed by hand in Supabase
    assert "Not authorised" in bot.handle(dm(STRANGER), "start", []).reply
