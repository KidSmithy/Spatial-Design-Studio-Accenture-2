"""API tests against an in-memory store: no Supabase, no Google Cloud, no lifespan startup checks."""
import pytest
from fastapi.testclient import TestClient

from backend.config import settings
from backend.main import app
from backend.routers.sites import get_summary_service
from backend.services.summary_service import SummaryService
from tests.fakes import demo_store


@pytest.fixture
def store():
    return demo_store()


@pytest.fixture
def client(store):
    svc = SummaryService(store)
    svc.refresh_flags("demo")
    app.dependency_overrides[get_summary_service] = lambda: svc
    yield TestClient(app)          # not used as a context manager, so the cloud startup check does not run
    app.dependency_overrides.clear()


def test_list_sites(client):
    [site] = client.get("/api/sites").json()
    assert site["id"] == "demo" and site["weeks_measured"] == 3 and site["area_is_placeholder"] is True
    assert site["latest"]["confidence"]["score"] == 65
    assert site["latest"]["confidence"]["headline"].startswith("Camera 2: view obstructed")
    assert site["total_amount"] == 350_000.0
    assert site["open_flags"]["critical"] >= 1


def test_payments_table(client):
    body = client.get("/api/sites/demo/payments").json()
    w2, w3 = body["rows"][1], body["rows"][2]
    assert w3["formula"] == "3,000.00 m² × S$100.00 = S$300,000.00"
    assert w2["status"] == "issued" and w2["anomaly"] is True            # issued at 50k, measurements now give 100k
    assert any(f["type"] == "payment_mismatch" and f["severity"] == "critical" for f in w2["flags"])
    assert w3["anomaly"] is True                                          # +30 pt spike
    assert body["totals"]["amount"] == 350_000.0
    assert body["totals"]["by_status"] == {"draft": 300_000.0, "issued": 50_000.0}


def test_flags(client):
    flags = client.get("/api/sites/demo/flags").json()
    keys = {f["type"] for f in flags}
    assert {"velocity", "payment_mismatch", "obstruction"} <= keys


def test_week_summary(client):
    body = client.get("/api/sites/demo/weeks/3/summary").json()
    assert body["period_start"] == "2025-01-09" and body["period_end"] == "2025-01-15"
    assert body["confidence"]["score"] == 65 and len(body["confidence"]["reasons"]) == 2
    assert body["arbiter_reasoning"] == "cam2 hidden by a truck"
    assert [c["included"] for c in body["cameras"]] == [True, False]
    assert body["payment"]["amount"] == 300_000.0


def test_unknown_site_and_week_are_404(client):
    assert client.get("/api/sites/nope/payments").status_code == 404
    r = client.get("/api/sites/demo/weeks/99/summary")
    assert r.status_code == 404 and "not been measured" in r.json()["detail"]


def test_refresh_is_idempotent(client, store):
    before = len(store.flags)
    assert client.post("/api/sites/demo/flags/refresh").status_code == 200
    assert len(store.flags) == before


def test_person_resolved_flag_stays_resolved(store):
    svc = SummaryService(store)
    svc.refresh_flags("demo")
    f = next(f for f in store.flags if "spike" in f["dedupe_key"])
    f.update(resolved=True, resolved_by=42)
    svc.refresh_flags("demo")
    assert f["resolved"] is True


@pytest.fixture
def sent():
    from backend.routers.sites import get_notifier
    calls = []

    async def fake_push(store, notices):
        calls.extend(n.chat_id for n in notices)
        return [n.chat_id for n in notices]
    app.dependency_overrides[get_notifier] = lambda: fake_push
    yield calls


def test_dashboard_resolve_tells_rtos_and_shows_in_thread(client, store, sent):
    store.create_tg_user(7, "Rita", None)
    store.approve_tg_user(7, "rto", ["demo"], approved_by=None)
    fid = client.get("/api/sites/demo/flags").json()[0]["id"]
    r = client.post(f"/api/sites/demo/flags/{fid}/resolve", json={"author": "Emma", "note": "checked on site"})
    assert r.status_code == 200 and r.json()["notified"] == 1 and sent == [7]
    flag = r.json()["flag"]
    assert flag["resolved"] and flag["resolved_by_name"] == "Emma" and flag["resolution_note"] == "checked on site"
    assert fid not in [f["id"] for f in client.get("/api/sites/demo/flags").json()]
    assert fid in [f["id"] for f in client.get("/api/sites/demo/flags?include_resolved=true").json()]
    client.post("/api/sites/demo/flags/refresh")                              # stays closed after a recompute
    assert store.get_flag(fid)["resolved"]
    [u] = client.get(f"/api/sites/demo/flags/{fid}/updates").json()
    assert u["source"] == "dashboard" and u["author_name"] == "Emma"
    assert client.get("/api/sites/demo/flag-updates").json()[0]["id"] == u["id"]


def test_dashboard_flag_errors(client, sent):
    fid = client.get("/api/sites/demo/flags").json()[0]["id"]
    assert client.post(f"/api/sites/demo/flags/{fid}/reopen", json={"author": "Emma"}).status_code == 409
    assert client.post(f"/api/sites/demo/flags/{fid}/comment", json={"author": "Emma"}).status_code == 400
    assert client.post(f"/api/sites/demo/flags/{fid}/resolve", json={"author": ""}).status_code == 422
    assert client.post("/api/sites/demo/flags/999999/resolve", json={"author": "E"}).status_code == 404
    assert client.post(f"/api/sites/demo/flags/{fid}/delete", json={"author": "E"}).status_code == 422


def test_audit_trail(client, store):
    store.append_audit({"site_id": "demo", "direction": "in", "command": "/status", "text": "/status"})
    [entry] = client.get("/api/sites/demo/audit").json()
    assert entry["command"] == "/status" and entry["direction"] == "in"


# ---- Telegram webhook auth ----------------------------------------------------------------

@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "s3cret-value")
    return "s3cret-value"


def test_webhook_rejects_wrong_path_or_header(client, secret):
    assert client.post("/telegram/webhook/wrong", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": secret}).status_code == 404
    assert client.post(f"/telegram/webhook/{secret}", json={}).status_code == 404
    assert client.post(f"/telegram/webhook/{secret}", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "x"}).status_code == 404


def test_webhook_unconfigured_is_404(client, monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "")
    assert client.post("/telegram/webhook/", json={}).status_code in (404, 405)
    assert client.post("/telegram/webhook/anything", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": ""}).status_code == 404


def test_webhook_verified_but_bot_not_running_is_503(client, secret):
    app.state.telegram_app = None
    r = client.post(f"/telegram/webhook/{secret}", json={"update_id": 1}, headers={"X-Telegram-Bot-Api-Secret-Token": secret})
    assert r.status_code == 503
