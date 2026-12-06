from __future__ import annotations

import asyncio

import pytest

from config import settings
from providers.tinyfish import ProviderError
import providers.tinyagent as tinyagent


def test_standard_tinyagent_request_omits_beta_steps_and_returns_urls_only(monkeypatch):
    sent = []

    class Response:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            return None

        def json(self):
            return self.body

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["timeout"] >= 45

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, *, json, headers):
            sent.append(("post", url, json, headers))
            return Response({"run_id": "fpt-run-1", "status": "PENDING"})

        async def get(self, url, *, headers, params):
            sent.append(("get", url, params, headers))
            return Response({
                "run_id": "fpt-run-1", "status": "COMPLETED", "num_of_steps": 4,
                "result": {
                    "status": "complete", "coverage_note": "Two listing pages checked.",
                    "postings": [{
                        "posting_url": "https://career.fpt-software.com/jobs/ai-engineer-tier2-nt",
                        "title": "AI Engineer", "company": "FPT Software",
                        "location": "Ho Chi Minh City",
                    }],
                },
            })

    monkeypatch.setattr(settings, "tinyfish_api_key", "test-key")
    monkeypatch.setattr(settings, "live_validation_mode", False)
    monkeypatch.setattr(tinyagent, "validate_public_url", lambda value: value)
    monkeypatch.setattr(tinyagent.httpx, "AsyncClient", Client)

    result = asyncio.run(tinyagent.TinyAgentClient().discover(
        {"url": "https://career.fpt-software.com/jobs-search", "name": "FPT Software"},
        {"roles": ["AI Engineer", "Backend Engineer"], "location": ["Ho Chi Minh City"]},
    ))

    _, url, body, headers = sent[0]
    assert url == tinyagent.RUN_ASYNC_URL
    assert body["agent_config"] == {"max_duration_seconds": 300}
    assert "max_steps" not in body["agent_config"]
    assert body["output_schema"] == tinyagent._output_schema()
    assert "2 listing pages" in body["goal"]
    assert "no more than 5 relevant individual posting URLs" in body["goal"]
    assert "full job description" in body["goal"].casefold()
    assert headers["X-API-Key"] == "test-key"
    assert result["num_of_steps"] == 4
    assert result["run_id"] == "fpt-run-1"
    assert result["postings"] == [{
        "url": "https://career.fpt-software.com/jobs/ai-engineer-tier2-nt",
        "title": "AI Engineer", "company": "FPT Software", "location": "Ho Chi Minh City",
    }]
    assert len(sent) == 2
    assert sent[1][1].endswith("/v1/runs/fpt-run-1")


def test_tinyagent_run_budget_reserves_documented_default_and_wrap_up(monkeypatch, tmp_path):
    import validation_budget as budget

    monkeypatch.setattr(budget, "LEDGER", tmp_path / "usage.json")
    monkeypatch.setattr(budget, "COST_CEILING_USD", budget.BASELINE_COST_USD + 3.0)
    reservation = budget.begin_tinyagent_run()
    usage = budget.usage()
    assert usage["tinyagent_runs"] == budget.BASELINE_USAGE["tinyagent_runs"] + 1
    assert list(usage["reserved_costs"].values()) == [2.416]
    budget.settle_fixed_reservation(reservation, 4 * budget.TINYAGENT_USD_PER_STEP)
    usage = budget.usage()
    assert usage["estimated_cost_usd"] == pytest.approx(budget.BASELINE_COST_USD + 0.064)
    assert usage["reserved_costs"] == {}


def test_only_one_additional_tinyagent_run_is_authorized(monkeypatch, tmp_path):
    import validation_budget as budget

    monkeypatch.setattr(budget, "LEDGER", tmp_path / "usage.json")
    monkeypatch.setattr(budget, "COST_CEILING_USD", budget.BASELINE_COST_USD + 3.0)
    reservation = budget.begin_tinyagent_run()
    budget.settle_fixed_reservation(reservation, 40 * budget.TINYAGENT_USD_PER_STEP)

    assert budget.usage()["tinyagent_runs"] == 3
    with pytest.raises(RuntimeError, match="Approved live-validation cap reached for tinyagent_runs"):
        budget.begin_tinyagent_run()


def test_tinyagent_failed_run_is_not_retried(monkeypatch):
    calls = []

    class Response:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            return None

        def json(self):
            return self.body

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, **_kwargs):
            calls.append(url)
            return Response({"run_id": "failed-run"})

        async def get(self, url, **_kwargs):
            calls.append(url)
            return Response({"run_id": "failed-run", "status": "FAILED", "error": {"message": "public listing unavailable"}})

    monkeypatch.setattr(settings, "tinyfish_api_key", "test-key")
    monkeypatch.setattr(settings, "live_validation_mode", False)
    monkeypatch.setattr(tinyagent, "validate_public_url", lambda value: value)
    monkeypatch.setattr(tinyagent.httpx, "AsyncClient", Client)

    with pytest.raises(ProviderError, match="FAILED"):
        asyncio.run(tinyagent.TinyAgentClient().discover(
            {"url": "https://career.fpt-software.com/jobs-search", "name": "FPT Software"},
            {"roles": ["Software Engineer"]},
        ))
    assert calls == [tinyagent.RUN_ASYNC_URL, tinyagent.RUNS_URL + "/failed-run"]


def test_tinyagent_exposes_cancellation_for_an_async_run(monkeypatch):
    sent = []

    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"run_id": "fpt-run-2", "status": "CANCELLED"}

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, *, headers):
            sent.append((url, headers))
            return Response()

    monkeypatch.setattr(settings, "tinyfish_api_key", "test-key")
    monkeypatch.setattr(tinyagent.httpx, "AsyncClient", Client)
    result = asyncio.run(tinyagent.TinyAgentClient().cancel("fpt-run-2"))
    assert sent[0][0] == tinyagent.RUNS_URL + "/fpt-run-2/cancel"
    assert sent[0][1]["X-API-Key"] == "test-key"
    assert result["status"] == "CANCELLED"


def test_tinyagent_source_scope_is_limited_to_selected_public_careers():
    assert tinyagent.is_eligible_source({"url": "https://zalo.careers/job-list"})
    assert tinyagent.is_eligible_source({"url": "https://career.fpt-software.com/jobs-search"})
    assert tinyagent.is_eligible_source({"url": "https://careers.kms-technology.com/job/"})
    assert tinyagent.is_eligible_source({"url": "https://www.tma.vn/tuyen-dung/viec-lam"})
    assert tinyagent.is_eligible_source({"url": "https://careers.elca.vn/jobs"})
    assert tinyagent.is_eligible_source({"url": "https://www.vietnamworks.com/ai-kv"})
    assert not tinyagent.is_eligible_source({"url": "https://jobs.dover.com/tinyfish"})
    assert not tinyagent.is_eligible_source({"url": "https://jobs.smartrecruiters.com/BoschGroup"})
