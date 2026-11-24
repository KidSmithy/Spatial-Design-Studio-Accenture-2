"""Query-bot command logic on the in-memory store: access, onboarding, queries, on-site reports."""
import pytest

from backend.services.summary_service import SummaryService
from backend.telegram_bot import formatting as fmt
from backend.telegram_bot.logic import BotLogic, Sender
from tests.fakes import demo_store

LEAD, RTO, STRANGER = 111, 333, 444


def dm(uid, name="User"):
    return Sender(user_id=uid, name=name, username=None, chat_id=uid, chat_type="private")


@pytest.fixture
def env():
    store = demo_store()
    store.sites["other"] = {**store.sites["demo"], "id": "other", "name": "Other Site"}
    photos = []
    bot = BotLogic(store, SummaryService(store), lead_ids=[LEAD],
                   photo_saver=lambda site, name, data: photos.append((site, name, data)) or f"/media/reports/{site}/{name}")
    bot.handle(dm(LEAD, "Lead"), "start", [])
    bot.handle(dm(RTO, "Rita"), "start", [])
    bot.handle(dm(LEAD), "approve", [str(RTO), "rto", "demo"])
    return bot, store, photos


def test_env_lead_is_bootstrapped_and_others_wait(env):
    bot, store, _ = env
    assert store.get_tg_user(LEAD)["role"] == "lead_rto"
    r = bot.handle(dm(STRANGER, "Sam"), "start", [])
    assert "with the lead RTO" in r.reply and r.notify[0].chat_id == LEAD
    assert f"/approve {STRANGER} rto" in r.notify[0].text
    assert "waiting for the lead RTO" in bot.handle(dm(STRANGER), "status", []).reply


def test_approval_notifies_user_and_contractor_role_is_gone(env):
    bot, _, _ = env
    bot.handle(dm(STRANGER, "Sam"), "start", [])
    assert "Role must be one of: lead_rto, rto" in bot.handle(dm(LEAD), "approve", [str(STRANGER), "contractor", "demo"]).reply
    r = bot.handle(dm(LEAD), "approve", [str(STRANGER), "rto", "demo"])
    assert "approved as <b>rto</b>" in r.reply and r.notify[0].chat_id == STRANGER


def test_only_lead_can_approve(env):
    bot, _, _ = env
    assert "Only the lead RTO" in bot.handle(dm(RTO), "approve", [str(STRANGER), "rto", "demo"]).reply
    assert "Only the lead RTO" in bot.handle(dm(RTO), "pending", []).reply


def test_old_contractor_rows_lose_access(env):
    bot, store, _ = env
    bot.handle(dm(STRANGER, "Sam"), "start", [])
    store.approve_tg_user(STRANGER, "contractor", ["demo"], approved_by=LEAD)
    assert "no longer has access" in bot.handle(dm(STRANGER), "status", []).reply


def test_rto_cannot_see_other_sites(env):
    bot, _, _ = env
    assert "do not have access to 'other'" in bot.handle(dm(RTO), "status", ["other"]).reply
    assert "Other Site" not in bot.handle(dm(RTO), "sites", []).reply
    assert "Other Site" in bot.handle(dm(LEAD), "sites", []).reply


def test_site_is_remembered_between_queries(env):
    bot, _, _ = env
    assert "Demo Site" in bot.handle(dm(RTO), "status", []).reply           # only one site
    assert "Which site?" in bot.handle(dm(LEAD), "status", []).reply        # lead sees two
    assert "Other Site" in bot.handle(dm(LEAD), "status", ["other"]).reply
    assert "of 'other'" in bot.handle(dm(LEAD), "week", ["2"]).reply       # remembered (no weeks there)
    assert "Demo Site" in bot.handle(dm(LEAD), "week", ["2", "demo"]).reply


def test_removed_workflow_commands_are_unknown(env):
    bot, _, _ = env
    for cmd in ("issue", "ack", "dispute", "linkgroup"):
        assert "Unknown command" in bot.handle(dm(LEAD), cmd, ["2"]).reply


def test_week_summary_has_confidence_bar_and_reasons(env):
    bot, _, _ = env
    text = bot.handle(dm(RTO), "week", ["3"]).reply
    assert "40.0%" in text and "+30.0 pts" in text and "65%" in text and "▰" in text
    assert "Camera 2: view obstructed" in text and "S$300,000.00" in text and "placeholder" in text
    assert "Status" not in text and "audit trail" not in text


def test_week_without_number_gives_latest(env):
    bot, store, _ = env
    latest = store.list_progress("demo")[-1]["week"]
    assert f"Week {latest}" in bot.handle(dm(RTO), "week", []).reply


def test_payment_and_flags(env):
    bot, _, _ = env
    text = bot.handle(dm(RTO), "payment", ["3"]).reply
    assert "S$300,000.00" in text and "confidence" in text and "acknowledged" not in text
    assert "🚩 <b>Demo Site</b>" in bot.handle(dm(RTO), "flags", []).reply


def test_rto_report_with_photo_is_stored_not_broadcast(env):
    bot, store, photos = env
    r = bot.handle(dm(RTO, "Rita"), "flag", ["z3", "stockpile", "blocking", "drain"], photo=b"jpegbytes")
    flag = next(f for f in store.flags if f["type"] == "site_report")
    assert flag["zone_id"] == "demo-z3" and flag["photo_url"].startswith("/media/reports/demo/")
    assert photos[0][2] == b"jpegbytes" and "Site report" in r.reply and not r.notify


def test_flag_unknown_zone(env):
    bot, _, _ = env
    assert "Unknown zone" in bot.handle(dm(RTO), "flag", ["9", "x", "y"]).reply


def test_photo_failure_saves_nothing(env):
    bot, store, _ = env
    def broken(*a):
        raise RuntimeError("bucket down")
    bot.save_photo = broken
    r = bot.handle(dm(RTO), "flag", ["1", "hello"], photo=b"x")
    assert "could not be stored" in r.reply and not [f for f in store.flags if f["type"] == "site_report"]


def test_compare(env):
    bot, _, _ = env
    text = bot.handle(dm(RTO), "compare", ["1", "3"]).reply
    assert "0.0% → <b>40.0%</b> (+40.0 pts)" in text and "S$350,000.00" in text


def test_bad_input_is_explained(env):
    bot, _, _ = env
    assert "must be a number" in bot.handle(dm(RTO), "week", ["three"]).reply
    assert "not been measured" in bot.handle(dm(RTO), "week", ["99"]).reply
    assert "Unknown command" in bot.handle(dm(RTO), "frobnicate", []).reply


def test_html_is_escaped():
    assert fmt.e("<b>x</b> & y") == "&lt;b&gt;x&lt;/b&gt; &amp; y"
    assert fmt.bar(65) == "▰▰▰▰▰▰▰▱▱▱" and fmt.bar(0) == "▱" * 10 and fmt.bar(100) == "▰" * 10
