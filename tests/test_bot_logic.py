"""Bot command logic on the in-memory store: whitelist access, queries, zones, flags, on-site reports."""
import datetime
from types import SimpleNamespace

import pytest

from backend.services.claim_service import ClaimService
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


@pytest.fixture
def env():
    store = demo_store()
    store.sites["other"] = {**store.sites["demo"], "id": "other", "name": "Other Site"}
    bot = BotLogic(store, SummaryService(store), lead_ids=[LEAD], today=lambda: TODAY,
                   claims=ClaimService(store, scans=lambda site_id: SCANS.get(site_id, [])),
                   timeline=lambda site_id: TIMELINE.get(site_id))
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
    assert "/status" in bot.handle(dm(STRANGER), "help", []).reply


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
    assert flat == ["week demo 3", "compare demo 1 3", "menu"]
    assert "Unknown command" in bot.handle(dm(RTO), "zone", ["2"]).reply


def test_rto_report_with_photo_is_stored_and_other_rtos_are_told(env):
    bot, store, photos = env
    r = bot.handle(dm(RTO, "Rita"), "flag", ["stockpile", "blocking", "drain"], photo=b"jpegbytes", photo_id="u1")
    flag = next(f for f in store.flags if f["type"] == "site_report")
    [up] = store.uploads
    assert flag["message"] == "stockpile blocking drain" and not flag.get("zone_id") and up["flag_id"] == flag["id"]
    assert photos[up["storage_path"]] == b"jpegbytes" and up["storage_path"].startswith("demo/")
    assert "Report #" in r.reply and "📷" in r.reply
    assert [n.chat_id for n in r.notify] == [LEAD] and "New report" in r.notify[0].text   # not back to Rita
    assert r.notify[0].buttons == [[("Open flag", f"view {flag['id']}")]]


# ---- the flag workflow ----------------------------------------------------------------------

def _open_flag(store):
    SummaryService(store).refresh_flags("demo")
    return next(f for f in store.flags if f["site_id"] == "demo" and f["status"] == "open"
                and f["type"] == "velocity")


def _labels(r):
    return [label for row in r.buttons for label, _ in row]


def test_card_offers_the_actions_for_its_status(env):
    bot, store, _ = env
    f = _open_flag(store)
    card = bot.handle(dm(RTO), "view", [str(f["id"])])
    assert "🔴 <b>Open</b>" in card.reply
    assert _labels(card)[:4] == ["👍 Acknowledge", "❌ Dispute", "⏸ Defer", "✅ Resolve"]
    r = bot.handle(dm(RTO, "Rita"), "ack", [str(f["id"])])
    assert f["status"] == "acknowledged" and "👍 <b>Acknowledged</b>" in r.reply and "Acknowledge" not in _labels(r)
    assert [n.chat_id for n in r.notify] == [LEAD] and "Acknowledged</b> by Rita" in r.notify[0].text
    [ev] = store.flag_events
    assert (ev["action"], ev["from_status"], ev["to_status"], ev["actor_name"], ev["source"]) == \
        ("acknowledge", "open", "acknowledged", "Rita", "telegram")


def test_dispute_asks_reason_then_corrected_value(env):
    bot, store, _ = env
    f = _open_flag(store)
    assert "Why is the AI reading wrong?" in bot.handle(dm(RTO), "dispute", [str(f["id"])]).reply
    ask = bot.take_text(dm(RTO), "truck hid the cleared area")
    assert "correct figure" in ask.reply and ("No corrected value", f"nodval {f['id']}") in ask.buttons[0]
    assert "number between 0 and 100" in bot.take_text(dm(RTO), "about half").reply      # asks again
    r = bot.take_text(dm(RTO), "35%")
    assert f["status"] == "disputed" and f["dispute_reason"] == "truck hid the cleared area" and f["corrected_value"] == 35
    assert "RTO's figure: <b>35%</b>" in r.reply and "the AI reading is kept" in r.reply
    assert store.flag_events[-1]["corrected_value"] == 35


def test_dispute_without_value_by_button(env):
    bot, store, _ = env
    f = _open_flag(store)
    bot.handle(dm(RTO), "dispute", [str(f["id"]), "camera", "was", "moved"])
    bot.handle(dm(RTO), "nodval", [str(f["id"])])
    assert f["status"] == "disputed" and f["corrected_value"] is None and f["dispute_reason"] == "camera was moved"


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
    bot.handle(dm(RTO), "ack", [str(f["id"])])                       # back to acknowledged
    bot.handle(dm(RTO), "defer", [str(f["id"])])
    assert "cannot be in the past" in bot.take_text(dm(RTO), "2026-11-01").reply


def test_resolve_needs_a_photo_and_a_note(env):
    bot, store, photos = env
    f = _open_flag(store)
    ask = bot.handle(dm(RTO), "resolve", [str(f["id"])])
    assert "Send a photo of the fixed area" in ask.reply
    assert "Send a photo of the fixed area first" in bot.take_text(dm(RTO), "all done").reply
    assert f["status"] == "open"
    saved = bot.take_photo(dm(RTO), b"after.jpg", None, "p1")
    assert "Photo saved (1 on" in saved.reply and f["status"] == "open"
    r = bot.take_text(dm(RTO, "Rita"), "stockpile removed, DWG-12 area clear")
    assert f["status"] == "resolved" and f["resolved"] and f["resolution_note"] == "stockpile removed, DWG-12 area clear"
    assert f["resolved_by"] == RTO and "✅ <b>Resolved</b>" in r.reply and "📷 1 photo" in r.reply
    [up] = store.uploads
    assert up["flag_id"] == f["id"] and up["zone_id"] == f.get("zone_id") and len(photos) == 1
    assert not [b for b in _labels(r) if "Resolve" in b or "Defer" in b]          # nothing left but notes
    SummaryService(store).refresh_flags("demo")                                     # stays resolved
    assert f["status"] == "resolved"
    assert f"#{f['id']}" in bot.handle(dm(LEAD), "flags", ["demo", "done"]).reply


def test_resolve_in_one_go_with_photo_caption(env):
    bot, store, _ = env
    f = _open_flag(store)
    bot.handle(dm(RTO), "resolve", [str(f["id"])])
    r = bot.take_photo(dm(RTO), b"img", "debris cleared by contractor", "p2")
    assert f["status"] == "resolved" and f["resolution_note"] == "debris cleared by contractor" and "✅ <b>Resolved</b>" in r.reply


def test_status_rules_are_enforced(env):
    bot, store, _ = env
    f = _open_flag(store)
    bot.handle(dm(RTO), "dispute", [str(f["id"]), "wrong"])
    bot.handle(dm(RTO), "nodval", [str(f["id"])])
    assert "cannot be disputed now" in bot.handle(dm(RTO), "dispute", [str(f["id"])]).reply
    store.add_upload({"site_id": "demo", "flag_id": f["id"], "storage_path": "demo/x.jpg", "uploaded_by_name": "R",
                      "source": "telegram"})
    bot.handle(dm(RTO), "resolve", [str(f["id"]), "fixed"])
    assert f["status"] == "resolved"
    for cmd in ("ack", "dispute", "defer", "resolve"):
        assert "cannot be" in bot.handle(dm(RTO), cmd, [str(f["id"])]).reply


def test_notes_and_photos_on_a_flag(env):
    bot, store, _ = env
    f = _open_flag(store)
    bot.handle(dm(LEAD, "Lead"), "note", [str(f["id"]), "contractor", "says", "Friday"])
    assert bot.handle(dm(RTO), "addto", [str(f["id"])]).reply.startswith("📷 Adding to")
    assert "Saved to #" in bot.take_photo(dm(RTO), b"a", "DWG-104 crack at slab edge", "p3").reply
    [up] = store.uploads
    assert up["drawing_ref"] == "DWG-104" and up["note"] == "crack at slab edge" and up["flag_id"] == f["id"]
    card = bot.handle(dm(RTO), "view", [str(f["id"])]).reply
    assert "Lead 💬 “contractor says Friday”" in card and "📷 1 photo" in card and f["status"] == "open"


def test_prompt_is_cancelled_by_a_command(env):
    bot, store, _ = env
    f = _open_flag(store)
    bot.handle(dm(RTO), "addto", [str(f["id"])])
    bot.handle(dm(RTO), "status", [])
    assert bot.take_text(dm(RTO), "hello") is None and not store.flag_events


def test_cannot_see_or_act_on_other_sites_flags(env):
    bot, store, _ = env
    other = store.add_flag({"site_id": "other", "type": "site_report", "severity": "warning",
                            "source": "telegram", "message": "x"})
    for cmd in ("view", "ack", "resolve", "dispute"):
        assert "There is no flag" in bot.handle(dm(RTO), cmd, [str(other["id"]), "done"]).reply
    assert other["status"] == "open"


# ---- photos only go on flags (no general site updates) ----------------------------------------

def test_photo_without_a_flag_is_not_saved_and_explains_how(env):
    bot, store, photos = env
    r = bot.take_photo(dm(RTO, "Rita"), b"p1", "slab poured", "a1")
    assert "open a flag" in r.reply and "/flag" in r.reply
    assert not store.uploads and not photos
    assert "Unknown command" in bot.handle(dm(RTO), "update", ["z1", "hoarding"]).reply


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
    assert r.buttons == [[("📊 1. Site status", "status")], [("💰 2. Finance", "finance")], [("🚩 3. Flags", "flags")]]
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
    assert "Saved to the dashboard, 1 other Lead RTO told" in r.reply and "✅ <b>Recommended</b> by Rita" in r.reply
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


def test_strangers_photos_are_refused(env):
    bot, store, _ = env
    assert "Not authorised" in bot.take_photo(dm(STRANGER), b"x", None, "s1").reply and not store.uploads


def test_flags_on_weeks_missing_from_the_dashboard_timeline_are_hidden(env):
    """Like Civil: weekly_progress has weeks the dashboard timeline does not, so their flags are hidden."""
    bot, store, _ = env
    SummaryService(store).refresh_flags("demo")
    week3 = [f for f in store.flags if f["site_id"] == "demo" and f["week"] == 3 and f["type"] != "payment_mismatch"]
    assert week3                                                   # demo week 3 (2025-01-15) has flags
    report = bot.handle(dm(RTO), "flag", ["stockpile", "at", "gate"])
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


def test_flag_needs_a_message(env):
    bot, _, _ = env
    assert "Usage: /flag" in bot.handle(dm(RTO), "flag", []).reply


def test_photo_failure_is_reported(env):
    bot, store, _ = env
    def broken(*a):
        raise RuntimeError("bucket down")
    store.put_photo = broken
    r = bot.handle(dm(RTO), "flag", ["1", "hello"], photo=b"x")
    assert "could not be stored" in r.reply and not store.uploads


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
    assert [d for row in r.buttons for _, d in row] == ["status", "finance", "flags"]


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
