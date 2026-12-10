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


def test_dashboard_workflow_tells_lead_rtos_and_keeps_history(client, store, sent):
    store.add_lead_rto(7, "Rita", site_ids=["demo"])
    fid = client.get("/api/sites/demo/flags").json()[0]["id"]
    r = client.post(f"/api/sites/demo/flags/{fid}/defer",
                    json={"author": "Emma", "reason": "excavator booked", "deferred_until": "2099-01-10"})
    assert r.status_code == 200 and r.json()["notified"] == 1 and sent == [7]
    assert r.json()["flag"]["status"] == "deferred" and r.json()["flag"]["deferred_until"] == "2099-01-10"
    up = client.post("/api/sites/demo/uploads", data={"author": "Emma", "flag_id": str(fid), "note": "DWG-9 after"},
                     files={"file": ("a.jpg", b"jpegdata", "image/jpeg")})
    assert up.status_code == 200 and up.json()["url"].startswith("https://signed") and up.json()["drawing_ref"] == "DWG-9"
    r = client.post(f"/api/sites/demo/flags/{fid}/resolve", json={"author": "Emma", "reason": "checked on site"})
    flag = r.json()["flag"]
    assert flag["status"] == "resolved" and flag["resolved"] and flag["status_changed_by"] == "Emma"
    assert flag["resolution_note"] == "checked on site" and flag["photo_count"] == 1
    assert fid not in [f["id"] for f in client.get("/api/sites/demo/flags").json()]
    assert fid in [f["id"] for f in client.get("/api/sites/demo/flags?include_resolved=true").json()]
    client.post("/api/sites/demo/flags/refresh")                              # stays closed after a recompute
    assert store.get_flag(fid)["status"] == "resolved"
    h = client.get(f"/api/sites/demo/flags/{fid}/history").json()
    assert [e["action"] for e in h["events"]] == ["defer", "resolve"] and h["events"][0]["source"] == "dashboard"
    assert len(h["uploads"]) == 1 and h["uploads"][0]["note"] == "after"
    assert client.get("/api/sites/demo/flag-events").json()[0]["action"] == "resolve"


def test_dashboard_flag_errors(client, sent):
    fid = client.get("/api/sites/demo/flags").json()[0]["id"]
    assert client.post(f"/api/sites/demo/flags/{fid}/reopen", json={"author": "Emma"}).status_code == 409
    assert client.post(f"/api/sites/demo/flags/{fid}/note", json={"author": "Emma"}).status_code == 400
    assert client.post(f"/api/sites/demo/flags/{fid}/dispute", json={"author": "E", "corrected_value": 150}).status_code == 422
    assert client.post(f"/api/sites/demo/flags/{fid}/defer",
                       json={"author": "E", "reason": "x", "deferred_until": "2000-01-01"}).status_code == 400
    assert client.post(f"/api/sites/demo/flags/{fid}/resolve", json={"author": ""}).status_code == 422
    assert client.post("/api/sites/demo/flags/999999/resolve", json={"author": "E"}).status_code == 404
    assert client.post(f"/api/sites/demo/flags/{fid}/delete", json={"author": "E"}).status_code == 422
    bad = client.post("/api/sites/demo/uploads", data={"author": "E"}, files={"file": ("a.gif", b"x", "image/gif")})
    assert bad.status_code == 400


def test_zones_and_site_uploads(client, store):
    assert [z["id"] for z in client.get("/api/sites/demo/zones").json()][:2] == ["demo-z1", "demo-z2"]
    store.add_upload({"site_id": "demo", "zone_id": "demo-z2", "note": "slab poured", "uploaded_by_name": "R",
                      "source": "telegram"})
    [u] = client.get("/api/sites/demo/uploads?zone_id=demo-z2&general_only=true").json()
    assert u["note"] == "slab poured" and u["url"] is None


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


# ---- monthly claim: GET it, recommend / question it from the dashboard ---------------------------

@pytest.fixture
def claim_client(store, client):
    from types import SimpleNamespace
    from backend.routers.sites import get_claim_notifier, get_claim_service
    from backend.services.claim_service import ClaimService
    s = lambda w, d, c, x: SimpleNamespace(week=w, date=d, clearance_percent=c, surface_scraped_pct=x)
    scans = [s(1, "2026-11-24", 10, 5), s(2, "2026-12-01", 30, 20), s(3, "2026-12-08", 50, 25)]
    sent = []

    async def notifier(store_, site, claim):
        sent.append((site["id"], claim.review["decision"]))
        return [1, 2]
    app.dependency_overrides[get_claim_service] = lambda: ClaimService(store, scans=lambda _: scans)
    app.dependency_overrides[get_claim_notifier] = lambda: notifier
    return client, sent


def test_claim_matches_the_monthly_payment_panel(claim_client):
    client, _ = claim_client
    c = client.get("/api/sites/demo/claim").json()
    assert (c["month"], c["months"], c["period_start"], c["period_end"]) == \
        ("2026-12", ["2026-11", "2026-12"], "2026-11-24", "2026-12-08")
    assert c["total_sgd"] == 384_000 and c["in_progress"] is True and c["review"] is None
    assert [(t["id"], t["progress_pts"], t["earned_sgd"]) for t in c["tasks"]] == \
        [("structure", 40.0, 288_000), ("debris", 20.0, 96_000)]
    assert client.get("/api/sites/demo/claim?month=2026-11").json()["total_sgd"] == 0
    assert client.get("/api/sites/demo/claim?month=2025-01").status_code == 404
    assert client.get("/api/sites/nowhere/claim").status_code == 404


def test_dashboard_review_is_saved_and_sent_to_telegram(claim_client, store):
    client, sent = claim_client
    r = client.post("/api/sites/demo/claim/2026-12/review", json={"author": "Emma", "decision": "recommended"})
    assert r.status_code == 200 and r.json()["notified"] == 2 and sent == [("demo", "recommended")]
    review = r.json()["claim"]["review"]
    assert (review["decision"], review["amount_sgd"], review["actor_name"], review["source"]) == \
        ("recommended", 384_000, "Emma", "dashboard")
    bad = client.post("/api/sites/demo/claim/2026-12/review", json={"author": "Emma", "decision": "questioned"})
    assert bad.status_code == 400 and "what is wrong" in bad.json()["detail"].lower()
    assert len(store.claim_reviews) == 1


def test_flags_carry_their_week_date_for_the_dashboard_timeline(client):
    flags = client.get("/api/sites/demo/flags?include_resolved=true").json()
    dates = {"1": "2025-01-01", "2": "2025-01-08", "3": "2025-01-15"}
    assert flags and all(f["week_date"] == dates[str(f["week"])] for f in flags if f["week"] is not None)


def test_issues_for_a_week_with_signed_photo_links_only(client, store):
    store.add_upload({"site_id": "demo", "note": "Slab edge not poured", "storage_path": "demo/issues/a.jpg",
                      "source": "telegram", "week": 11, "week_date": "2026-12-15", "uploaded_by_name": "Lead RTO",
                      "telegram_file_id": "AgAC-secret"})
    store.add_upload({"site_id": "demo", "note": "Older", "storage_path": "demo/issues/b.jpg", "source": "telegram",
                      "week": 10, "week_date": "2026-12-08", "uploaded_by_name": "Lead RTO"})
    store.add_upload({"site_id": "demo", "note": "Flag photo", "storage_path": "demo/x.jpg", "source": "telegram",
                      "flag_id": 1, "uploaded_by_name": "Lead RTO"})
    [issue] = client.get("/api/sites/demo/issues?week=11").json()
    assert issue["comment"] == "Slab edge not poured" and issue["week"] == 11 and issue["zone_id"] == "demo"
    assert issue["image_url"] == "https://signed.example/demo/issues/a.jpg" and "telegram_file_id" not in issue
    assert len(client.get("/api/sites/demo/issues?week=10&week=11").json()) == 2
    assert client.get("/api/sites/nope/issues").status_code == 404
