"""Bot command logic on the in-memory store: roles, onboarding, payment workflow, reports."""
import pytest

from backend.services.summary_service import SummaryService
from backend.telegram_bot import formatting as fmt
from backend.telegram_bot.logic import BotLogic, Sender
from tests.fakes import demo_store

LEAD, CONTRACTOR, RTO, STRANGER = 111, 222, 333, 444
GROUP = -1001


def dm(uid, name="User"):
    return Sender(user_id=uid, name=name, username=None, chat_id=uid, chat_type="private")


def in_group(uid, name="User"):
    return Sender(user_id=uid, name=name, username=None, chat_id=GROUP, chat_type="supergroup")


@pytest.fixture
def env():
    store = demo_store()
    store.sites["other"] = {**store.sites["demo"], "id": "other", "name": "Other Site"}
    photos = []
    bot = BotLogic(store, SummaryService(store), lead_ids=[LEAD],
                   photo_saver=lambda site, name, data: photos.append((site, name, data)) or f"/media/reports/{site}/{name}")
    bot.handle(dm(LEAD, "Lead"), "start", [])
    for uid, name in ((CONTRACTOR, "Con"), (RTO, "Rita")):
        bot.handle(dm(uid, name), "start", [])
    bot.handle(dm(LEAD), "approve", [str(CONTRACTOR), "contractor", "demo"])
    bot.handle(dm(LEAD), "approve", [str(RTO), "rto", "demo"])
    bot.handle(in_group(LEAD), "linkgroup", ["demo"])
    store.payments[1]["status"] = "draft"          # make week 2 issuable
    return bot, store, photos


def test_env_lead_is_bootstrapped_and_others_wait(env):
    bot, store, _ = env
    assert store.get_tg_user(LEAD)["role"] == "lead_rto"
    r = bot.handle(dm(STRANGER, "Sam"), "start", [])
    assert "with the lead RTO" in r.reply and r.notify[0].chat_id == LEAD and f"/approve {STRANGER}" in r.notify[0].text
    assert "waiting for the lead RTO" in bot.handle(dm(STRANGER), "status", []).reply


def test_only_lead_can_approve_and_issue(env):
    bot, _, _ = env
    assert "Only the lead RTO" in bot.handle(dm(RTO), "approve", [str(STRANGER), "rto", "demo"]).reply
    assert "Only the lead RTO" in bot.handle(dm(CONTRACTOR), "issue", ["2"]).reply


def test_contractor_cannot_see_other_sites(env):
    bot, _, _ = env
    assert "do not have access to 'other'" in bot.handle(dm(CONTRACTOR), "status", ["other"]).reply
    assert "Other Site" not in bot.handle(dm(CONTRACTOR), "sites", []).reply
    assert "Other Site" in bot.handle(dm(LEAD), "sites", []).reply


def test_site_is_inferred_from_group_or_single_site(env):
    bot, _, _ = env
    assert "Demo Site" in bot.handle(dm(CONTRACTOR), "status", []).reply           # only one site
    assert "Which site?" in bot.handle(dm(LEAD), "status", []).reply                # lead sees two
    assert "Demo Site" in bot.handle(in_group(LEAD), "status", []).reply           # group is linked


def test_week_summary_has_confidence_bar_and_reasons(env):
    bot, _, _ = env
    text = bot.handle(dm(CONTRACTOR), "week", ["3"]).reply
    assert "40.0%" in text and "+30.0 pts" in text and "65%" in text and "▰" in text
    assert "Camera 2: view obstructed" in text and "S$300,000.00" in text and "placeholder" in text


def test_issue_ack_flow(env):
    bot, store, _ = env
    r = bot.handle(dm(LEAD), "issue", ["2", "demo"])
    assert r.notify[0].chat_id == GROUP and "Payment issued" in r.notify[0].text
    assert store.get_payment("demo", 2)["status"] == "issued"
    assert "already issued" in bot.handle(dm(LEAD), "issue", ["2", "demo"]).reply
    r = bot.handle(dm(CONTRACTOR, "Con"), "ack", ["2"])
    assert store.get_payment("demo", 2)["status"] == "acknowledged"
    assert store.get_payment("demo", 2)["acknowledged_by"] == CONTRACTOR
    assert r.notify and r.notify[0].chat_id == GROUP
    assert "acknowledged by Con" in bot.handle(dm(CONTRACTOR), "payment", ["2"]).reply


def test_ack_needs_issued_payment(env):
    bot, _, _ = env
    assert "only an issued payment" in bot.handle(dm(CONTRACTOR), "ack", ["3"]).reply


def test_dispute_opens_flag_and_notifies_rtos(env):
    bot, store, _ = env
    bot.handle(dm(LEAD), "issue", ["2", "demo"])
    r = bot.handle(dm(CONTRACTOR, "Con"), "dispute", ["2", "the", "north", "strip", "is", "not", "cleared"])
    assert store.get_payment("demo", 2)["status"] == "disputed"
    flag = next(f for f in store.flags if f["type"] == "dispute")
    assert flag["severity"] == "critical" and "north strip" in flag["message"] and flag["created_by"] == CONTRACTOR
    chats = {o.chat_id for o in r.notify}
    assert {GROUP, LEAD, RTO} <= chats


def test_rto_flag_with_photo(env):
    bot, store, photos = env
    r = bot.handle(dm(RTO, "Rita"), "flag", ["z3", "stockpile", "blocking", "drain"], photo=b"jpegbytes")
    flag = next(f for f in store.flags if f["type"] == "site_report")
    assert flag["zone_id"] == "demo-z3" and flag["photo_url"].startswith("/media/reports/demo/")
    assert photos[0][2] == b"jpegbytes" and "Site report" in r.reply and r.notify[0].chat_id == GROUP


def test_flag_unknown_zone_and_contractor_refused(env):
    bot, _, _ = env
    assert "Unknown zone" in bot.handle(dm(RTO), "flag", ["9", "x", "y"]).reply
    assert "Only the lead RTO or RTOs" in bot.handle(dm(CONTRACTOR), "flag", ["1", "x"]).reply


def test_photo_failure_saves_nothing(env):
    bot, store, _ = env
    def broken(*a):
        raise RuntimeError("bucket down")
    bot.save_photo = broken
    r = bot.handle(dm(RTO), "flag", ["1", "hello"], photo=b"x")
    assert "could not be stored" in r.reply and not [f for f in store.flags if f["type"] == "site_report"]


def test_compare(env):
    bot, _, _ = env
    text = bot.handle(dm(CONTRACTOR), "compare", ["1", "3"]).reply
    assert "0.0% → <b>40.0%</b> (+40.0 pts)" in text and "S$350,000.00" in text


def test_bad_input_is_explained(env):
    bot, _, _ = env
    assert "must be a number" in bot.handle(dm(CONTRACTOR), "week", ["three"]).reply
    assert "not been measured" in bot.handle(dm(CONTRACTOR), "week", ["99"]).reply
    assert "Unknown command" in bot.handle(dm(CONTRACTOR), "frobnicate", []).reply


def test_html_is_escaped():
    assert fmt.e("<b>x</b> & y") == "&lt;b&gt;x&lt;/b&gt; &amp; y"
    assert fmt.bar(65) == "▰▰▰▰▰▰▰▱▱▱" and fmt.bar(0) == "▱" * 10 and fmt.bar(100) == "▰" * 10
