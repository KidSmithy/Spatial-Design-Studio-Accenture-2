"""Gemini questions: one site's data only, a small context, capped answers, token usage logged."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from backend.config import settings
from backend.services.summary_service import SummaryService
from backend.telegram_bot import qa
from tests.fakes import demo_store


@pytest.fixture
def svc():
    store = demo_store()
    store.sites["other"] = {**store.sites["demo"], "id": "other", "name": "Other Site"}
    store.add_flag({"site_id": "other", "type": "site_report", "severity": "warning", "source": "telegram",
                    "message": "OTHER SITE SECRET"})
    store.add_flag({"site_id": "demo", "zone_id": "demo-z2", "type": "debris", "severity": "warning",
                    "source": "system", "message": "debris not cleared"})
    return SummaryService(store)


def test_context_holds_one_site_only(svc):
    ctx = qa.site_context(svc, "demo", "what changed in zone 2 between week 2 and week 3?")
    text = json.dumps(ctx)
    assert ctx["site"]["id"] == "demo" and "OTHER SITE SECRET" not in text and "Other Site" not in text
    assert "debris not cleared" in text and "rate" not in text and "S$" not in text
    z2 = next(z for z in ctx["zones"] if z["id"] == "demo-z2")
    assert z2["readings"] == [{"week": 3, "progress_percent": 0.0, "counted_in_site_figure": False}]
    assert "no camera" in next(z for z in ctx["zones"] if z["id"] == "demo-z3")["readings"]


def test_context_is_limited_to_recent_and_named_weeks(svc, monkeypatch):
    monkeypatch.setattr(settings, "BOT_QA_MAX_WEEKS", 1)
    ctx = qa.site_context(svc, "demo", "how far was it in wk 1?")
    assert [w["week"] for w in ctx["weeks"]] == [1, 3] and "plus weeks [1]" in ctx["weeks_included"]


class FakeModels:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail or []

    async def generate_content(self, model, contents, config):
        self.calls.append((model, contents, config))
        if model in self.fail:
            raise RuntimeError("402 Your prepayment credits are depleted")
        return SimpleNamespace(text="40%. Week 3 rests on 65% confidence (camera 2 blocked).",
                               usage_metadata=SimpleNamespace(prompt_token_count=900, candidates_token_count=20,
                                                              total_token_count=920))


def _client(monkeypatch, models):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(qa.genai, "Client", lambda **kw: SimpleNamespace(aio=SimpleNamespace(models=models)))


def test_answer_uses_cheap_model_caps_length_and_logs_tokens(svc, monkeypatch):
    models = FakeModels()
    _client(monkeypatch, models)
    text = asyncio.run(qa.answer(svc, "demo", "how far is it?", user_id=42))
    assert text.startswith("40%")
    [(model, contents, config)] = models.calls
    assert model == settings.BOT_QA_MODEL and "lite" in model
    assert config.max_output_tokens == settings.BOT_QA_MAX_OUTPUT_TOKENS and "Demo Site" in config.system_instruction
    assert "SITE DATA for Demo Site" in contents and "OTHER SITE SECRET" not in contents
    [row] = svc.store.ai_queries
    assert (row["site_id"], row["telegram_user_id"], row["prompt_tokens"], row["output_tokens"], row["ok"]) == \
        ("demo", 42, 900, 20, True)


def test_failed_calls_are_logged_and_explained(svc, monkeypatch):
    _client(monkeypatch, FakeModels(fail=[settings.BOT_QA_MODEL]))
    monkeypatch.setattr(settings, "BOT_QA_FALLBACK_MODELS", [])
    text = asyncio.run(qa.answer(svc, "demo", "how far?"))
    assert "run out of credit" in text and svc.store.ai_queries[0]["ok"] is False
