from datetime import datetime, timedelta, timezone
import asyncio
import json

from models import ExplanationDraftClaim
from providers.deepseek import DeepSeekClient
from providers.smartrecruiters import Posting, country_scope_for, metadata_candidate
from providers.tinyagent import ELIGIBLE_ROOTS, _output_schema, is_eligible_source
from services.evidence import build_evidence_registry, resolve_claim_evidence, statement_is_supported
from services.matching import recommendation_group, select_cv_evidence
from services.sync import _partition_candidate_queue, _select_candidate_budget, _tinyagent_runs_today
from services.search_planner import get_search_plan


def _posting(*, title="Financial Analyst", location="Singapore", employment="Full-time", level="Junior", days_ago=1):
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    return Posting.model_validate({
        "id": "REQ-123", "name": title, "company": {"identifier": "acme", "name": "Acme"},
        "releasedDate": (now - timedelta(days=days_ago)).isoformat(),
        "location": {"fullLocation": location}, "typeOfEmployment": {"label": employment},
        "experienceLevel": {"label": level}, "postingUrl": "https://jobs.smartrecruiters.com/acme/REQ-123",
        "jobAd": {"sections": {"jobDescription": {"text": "Model business performance and deliver budget analysis."}}},
    })


def test_smartrecruiters_metadata_uses_nontechnical_user_preferences_without_title_allowlist():
    prefs = {"roles": ["Financial Analyst"], "desired_work": "Model business performance and budgets", "location": ["Singapore"], "seniority": ["Junior"], "employment_type": ["Full-time"]}
    candidate = metadata_candidate(_posting(), {"id": "acme", "url": "https://jobs.smartrecruiters.com/acme"}, prefs, datetime(2026, 12, 5, tzinfo=timezone.utc), 30)
    assert candidate is not None
    assert candidate["priority_score"] > 0
    assert country_scope_for({"url": "https://jobs.smartrecruiters.com/acme"}, prefs) == "SG"


def test_smartrecruiters_scope_is_unrestricted_when_preferences_are_ambiguous():
    source = {"url": "https://jobs.smartrecruiters.com/acme"}
    assert country_scope_for(source, {"location": ["Remote", "Worldwide"]}) is None
    assert country_scope_for({**source, "country_scope": "us"}, {"location": ["Singapore"]}) == "US"


def test_smartrecruiters_only_applies_explicit_metadata_hard_filters():
    source = {"id": "acme", "url": "https://jobs.smartrecruiters.com/acme"}
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    base = {"roles": ["Financial Analyst"], "location": ["Singapore"], "seniority": ["Junior"], "employment_type": ["Full-time"]}
    assert metadata_candidate(_posting(title="Senior Financial Analyst", level="Senior"), source, base, now, 30) is None
    assert metadata_candidate(_posting(location="London"), source, base, now, 30) is None
    assert metadata_candidate(_posting(employment="Internship"), source, base, now, 30) is None
    assert metadata_candidate(_posting(days_ago=45), source, base, now, 30) is None
    # Adjacent titles without a known mismatch remain eligible for JD-level matching.
    adjacent = metadata_candidate(_posting(title="Business Analyst"), source, base, now, 30)
    assert adjacent is not None


def test_recommendation_policy_separates_career_relevance_from_unknown_qualifications():
    preferences = {"roles": ["AI Engineer"], "desired_work": "Build AI agents"}
    job = {"title": "AI Engineer Intern", "description": "Build AI agents and deploy LLM systems."}
    unknown = recommendation_group({"decision": "strong", "career_alignment": 80, "qualification_alignment": 50, "qualification_evidence_status": "unknown"}, job, preferences)
    assert unknown["recommendation_group"] == "worth_exploring"
    assert unknown["raw_jev_decision"] == "strong"
    missing_cv = recommendation_group({"decision": "insufficient_evidence", "career_alignment": 67, "qualification_alignment": 50, "qualification_evidence_status": "unknown"}, job, preferences)
    assert missing_cv["recommendation_group"] == "worth_exploring"
    relevant_with_gaps = recommendation_group({"decision": "strong", "career_alignment": 70, "qualification_alignment": 20, "qualification_evidence_status": "explicit_gaps"}, job, preferences)
    assert relevant_with_gaps["recommendation_group"] == "worth_exploring"
    generic_backend = recommendation_group({"decision": "possible", "career_alignment": 49, "qualification_alignment": 68, "qualification_evidence_status": "mixed"}, {"title": "Software Developer Intern", "description": "Build Python backend APIs and maintain CI/CD pipelines."}, preferences)
    assert generic_backend["recommendation_group"] == "worth_exploring"
    adjacent_product = recommendation_group({"decision": "possible", "career_alignment": 40, "qualification_alignment": 50, "qualification_evidence_status": "unknown"}, {"title": "JavaScript Product Intern", "description": "Build workflow applications with JavaScript."}, preferences)
    assert adjacent_product["recommendation_group"] == "adjacent"
    relevant = recommendation_group({"decision": "strong", "career_alignment": 80, "qualification_alignment": 75, "qualification_evidence_status": "confirmed"}, job, preferences)
    assert relevant["recommendation_group"] == "priority"
    hardware = recommendation_group({"decision": "strong", "career_alignment": 25, "qualification_alignment": 100, "qualification_evidence_status": "confirmed"}, {"title": "Software Engineer", "description": "Design PCB hardware and embedded firmware."}, preferences)
    assert hardware["recommendation_group"] == "not_relevant"
    vietnamese_location = recommendation_group({"decision": "possible", "career_alignment": 80, "qualification_alignment": 50, "qualification_evidence_status": "unknown"}, {"title": "AI Engineer", "location": "Hồ Chí Minh", "description": "Build LLM applications."}, {**preferences, "location": ["Ho Chi Minh City"]})
    assert vietnamese_location["hard_constraint_status"] == "none"


def test_cv_selection_retains_relevant_later_evidence_and_sanitizes_personal_contacts():
    cv = (
        "General sales operations. Managed retail accounts and quarterly bookings. "
        "Project experience: built a climate policy dashboard to analyze carbon reporting requirements. "
        "Contact jane@example.com or +1 (415) 555-0137."
    )
    selected = select_cv_evidence(cv, {"title": "Climate Policy Analyst", "description": "Analyze climate policy and carbon reporting."}, {"roles": ["Climate Policy Analyst"], "desired_work": "Analyze carbon reporting policy"}, max_characters=400)
    assert selected
    assert "climate policy dashboard" in selected.casefold()
    assert "jane@example.com" not in selected
    assert "555-0137" not in selected


def test_evidence_validation_preserves_negation_and_required_vs_preferred():
    assert not statement_is_supported("Python is not required for the role.", "Python is required for the role.")
    assert not statement_is_supported("AWS is a mandatory qualification.", "AWS is preferred but not required.")
    assert not statement_is_supported("AWS is preferred.", "AWS is required for deployment.")
    assert statement_is_supported("AWS is preferred.", "AWS is preferred for cloud deployment.")


def test_evidence_validation_preserves_experience_and_candidate_evidence_sources():
    assert not statement_is_supported("This role requires five years of experience.", "The role requires three to five years of experience.")
    registry = {item.id: item for item in build_evidence_registry(
        "Kubernetes is required. Candidates must operate production clusters.", None,
        preferences={"roles": ["Platform Engineer"]},
    )}
    jd_id = next(item.id for item in registry.values() if item.source == "jd" and "Kubernetes" in item.text)
    try:
        resolve_claim_evidence("You have Kubernetes experience.", [jd_id], registry)
    except ValueError:
        pass
    else:
        raise AssertionError("JD requirements cannot establish a candidate skill")


def test_tinyagent_is_limited_to_supported_public_domains_and_nullable_schema():
    assert is_eligible_source({"url": "https://jobs.dover.com/tinyfish"})
    assert is_eligible_source({"url": "https://career.vng.com.vn/"})
    assert not is_eligible_source({"url": "https://example.com/careers"})
    assert ELIGIBLE_ROOTS == ("jobs.dover.com", "app.dover.com", "vng.com.vn")
    nullable = _output_schema()["properties"]["postings"]["items"]["properties"]["description"]
    assert nullable["type"] == "string" and nullable["nullable"] is True


def test_candidate_reserve_gives_unseen_jobs_priority_and_older_backlog_a_slot():
    now = "2026-12-05T00:00:00+00:00"
    current = [{"canonical_url": "new", "first_seen_at": now, "priority_score": 10, "rank": 0}]
    old = [{"canonical_url": "old", "first_seen_at": "2026-11-01T00:00:00+00:00", "priority_score": 0, "rank": 0}]
    selected, reserve = _select_candidate_budget(current, old, 4, 4)
    assert reserve == 1
    assert [item["canonical_url"] for item in selected] == ["new", "old"]


def test_detail_budget_gives_each_source_a_slot_before_a_dominant_inventory():
    high = [
        {"canonical_url": f"bosch-{i}", "source_ids": ["bosch"], "priority_score": 100 - i}
        for i in range(12)
    ]
    high.extend([
        {"canonical_url": "dover-1", "source_ids": ["dover"], "priority_score": 1},
        {"canonical_url": "vng-1", "source_ids": ["vng"], "priority_score": 1},
    ])
    older = [{"canonical_url": "vietnamworks-old", "source_ids": ["vietnamworks"], "priority_score": 0}]
    selected, reserve = _select_candidate_budget(high, older, 8, 1)
    ids = {source for item in selected for source in item["source_ids"]}
    assert reserve == 1
    assert ids == {"bosch", "dover", "vng", "vietnamworks"}
    assert len({item["canonical_url"] for item in selected}) == len(selected)


def test_live_search_planner_uses_deterministic_fallback_when_no_planner_budget(isolated_db, monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "live_validation_mode", True)
    monkeypatch.setattr(settings, "deepseek_api_key", "test-key-present")
    monkeypatch.setattr("services.search_planner.remaining_incremental", lambda _category: 0)

    class ForbiddenProvider:
        async def plan(self, _preferences):
            raise AssertionError("no unauthorized planner request should be made")

    plan, cache_hit, error, usage = asyncio.run(get_search_plan(
        {"roles": ["Financial Analyst"], "desired_work": "Model budgets"}, ForbiddenProvider()
    ))
    assert plan.role_groups[0].keywords == ["Financial Analyst", "Model budgets"]
    assert not cache_hit
    assert "budget exhausted" in error
    assert usage == {}


def test_tinyagent_request_is_bounded_and_filters_returned_urls(monkeypatch):
    from config import settings
    import providers.tinyagent as tinyagent

    description = ("Responsibilities: build public AI assistant features and maintain APIs. "
                   "Qualifications: Python experience and knowledge of language models. ") * 8
    sent = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "status": "COMPLETED", "num_of_steps": 5,
                "result": {
                    "status": "partial", "coverage_note": "Inspected first public result page.",
                    "postings": [
                        {"posting_url": "https://career.vng.com.vn/jobs/123", "title": "AI Engineer",
                         "company": "VNG", "location": "Ho Chi Minh City", "employment_type": "Full-time",
                         "visible_posting_date_raw": "Posted yesterday", "visible_posting_date_iso": "2026-12-04",
                         "description": description, "apply_url": None},
                        {"posting_url": "http://127.0.0.1/admin", "title": "AI Engineer",
                         "company": "VNG", "location": None, "employment_type": None,
                         "visible_posting_date_raw": None, "visible_posting_date_iso": None,
                         "description": description, "apply_url": None},
                    ],
                },
            }

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, *, json, headers):
            sent.update({"url": url, "body": json, "headers": headers})
            return Response()

    monkeypatch.setattr(settings, "live_validation_mode", False)
    monkeypatch.setattr(settings, "tinyfish_api_key", "test-key")
    monkeypatch.setattr(settings, "tinyagent_max_steps", 10)
    monkeypatch.setattr(settings, "tinyagent_step_budget_enabled", True)
    monkeypatch.setattr(tinyagent.httpx, "AsyncClient", Client)
    result = asyncio.run(tinyagent.TinyAgentClient().discover(
        {"url": "https://career.vng.com.vn/", "name": "VNG Careers"},
        {"roles": ["AI Engineer"], "location": ["Ho Chi Minh City"]},
    ))
    assert sent["url"] == tinyagent.RUN_URL
    assert sent["body"]["agent_config"]["max_steps"] == 10
    assert sent["body"]["agent_config"]["max_duration_seconds"] == 300
    assert len(result["postings"]) == 1
    assert result["postings"][0]["visible_posting_date_raw"] == "Posted yesterday"


def test_tinyagent_skips_without_account_step_budget_capability(monkeypatch):
    import providers.tinyagent as tinyagent
    from config import settings
    from providers.tinyfish import ProviderError

    called = False

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, *_args, **_kwargs):
            nonlocal called
            called = True
            raise AssertionError("unbounded paid run must not be sent")

    monkeypatch.setattr(settings, "tinyfish_api_key", "test-key")
    monkeypatch.setattr(settings, "tinyagent_step_budget_enabled", False)
    monkeypatch.setattr(tinyagent.httpx, "AsyncClient", Client)
    try:
        asyncio.run(tinyagent.TinyAgentClient().discover(
            {"url": "https://career.vng.com.vn/", "name": "VNG Careers"},
            {"roles": ["AI Engineer"]},
        ))
    except ProviderError as exc:
        assert "unbounded paid run" in str(exc)
    else:
        raise AssertionError("TinyAgent must require an explicit step-budget capability")
    assert called is False


def test_tinyagent_daily_cap_counts_incomplete_and_interrupted_attempts(isolated_db):
    from db import connect
    from services.sync import now_iso

    prefs = {"timezone": "Asia/Ho_Chi_Minh"}
    with connect() as conn:
        conn.execute(
            "INSERT INTO sync_runs(id,status,started_at,summary_json,trigger_type) VALUES(?,?,?,?,?)",
            ("interrupted-agent", "interrupted", now_iso(), '{"tinyagent_attempts":1}', "manual"),
        )
    assert _tinyagent_runs_today(prefs) == 1


def test_validation_budget_uses_current_deepseek_peak_output_rate_and_reprices_old_ledger(tmp_path, monkeypatch):
    import validation_budget as budget

    path = tmp_path / "usage.json"
    path.write_text(json.dumps({
        "tinysearch": 49, "tinyfetch_urls": 151, "jev_evaluations": 42,
        "deepseek_planning": 7, "deepseek_explanations": 81, "tinyagent_runs": 0,
        "deepseek_input_tokens": 98_869, "deepseek_output_tokens": 22_547,
        "jev_input_tokens": 42_860, "jev_output_tokens": 2_872,
        "estimated_cost_usd": 0.05851721, "reserved_costs": {},
    }))
    monkeypatch.setattr(budget, "LEDGER", path)
    current = budget.usage()
    expected = (
        98_869 * 0.30 + 22_547 * 3.96 + 42_860 * 0.042
    ) / 1_000_000

    assert budget.DEEPSEEK_PEAK_OUTPUT_USD_PER_M == 3.96
    assert current["estimated_cost_usd"] == expected
    assert json.loads(path.read_text())["estimated_cost_usd"] == expected
    assert budget.COST_CEILING_USD == budget.BASELINE_COST_USD + 2.0


def test_stale_jev_link_is_not_explained_when_current_profile_evaluation_is_deferred(isolated_db, monkeypatch):
    import json
    from config import settings
    from db import connect
    from services.matching import evaluation_fingerprint
    from services.sync import _evaluate_and_explain, _persist_job, now_iso

    prefs = {"roles": ["Financial Analyst"], "desired_work": "Model budgets", "location": [], "seniority": [], "employment_type": []}
    stamp = now_iso()
    job = {
        "title": "Financial Analyst", "company": "Acme", "location": None, "employment_type": None,
        "description": ("Responsibilities: model business performance and deliver budget analysis. "
                        "Qualifications: accounting degree and financial planning experience. ") * 10,
    }
    url = "https://careers.acme.example/jobs/financial-analyst"
    job_id, _, _ = _persist_job({**job, "job_url": url}, {"canonical_url": url, "original_url": url, "source_ids": []}, datetime.now(timezone.utc))
    with connect() as conn:
        stored = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        stale = {"decision": "strong", "overall_fit": 90, "career_alignment": 90, "qualification_alignment": 90, "qualification_evidence_status": "confirmed", "recommendation_group": "priority"}
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", ("old-profile-fingerprint", json.dumps(stale), "jev-latest", "old", "old", stamp))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, "old-profile-fingerprint", stamp))
        assert evaluation_fingerprint(stored, prefs, None) != "old-profile-fingerprint"

    monkeypatch.setattr(settings, "live_validation_mode", True)
    monkeypatch.setattr(settings, "jev_evaluation_budget", 0)
    monkeypatch.setattr("services.sync.remaining", lambda _key: 0)
    calls = {"jev": 0, "deepseek": 0}

    class NoJev:
        def __init__(self, *args, **kwargs): pass
        async def evaluate(self, *args, **kwargs):
            calls["jev"] += 1
            raise AssertionError("the controlled test has no Jev budget")

    class NoDeepSeek:
        def __init__(self, *args, **kwargs): pass
        async def explain(self, *args, **kwargs):
            calls["deepseek"] += 1
            raise AssertionError("a stale assessment must not be explained")

    monkeypatch.setattr("services.sync.JevClient", NoJev)
    monkeypatch.setattr("services.sync.DeepSeekClient", NoDeepSeek)
    summary = {"jev_cache_hits": 0, "deepseek_cache_hits": 0, "evaluation_failures": 0,
               "explanation_failures": 0, "explanation_deferred": 0, "deepseek_explanations": 0,
               "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "evaluation_deferred": 0,
               "errors": [], "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": []}
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, summary))
    assert calls == {"jev": 0, "deepseek": 0}
    assert summary["evaluation_deferred"] == 1
    assert summary["explanation_skipped_pending_evaluation"] == 1


def test_api_hides_recommendations_with_a_stale_preference_fingerprint(isolated_db):
    import json
    from db import connect
    from main import list_jobs
    from services.sync import _persist_job, now_iso

    stamp = now_iso()
    prefs = {"roles": ["Analyst"], "desired_work": "Model budgets", "location": [], "seniority": [], "employment_type": []}
    with connect() as conn:
        conn.execute("INSERT INTO preferences(id,data_json,updated_at) VALUES(1,?,?)", (json.dumps(prefs), stamp))
    job = {
        "title": "Financial Analyst", "company": "Acme", "location": None, "employment_type": None,
        "description": ("Responsibilities: model business performance and deliver budget analysis. "
                        "Qualifications: accounting degree and financial planning experience. ") * 10,
    }
    url = "https://careers.acme.example/jobs/financial-analyst"
    job_id, _, _ = _persist_job({**job, "job_url": url}, {"canonical_url": url, "original_url": url, "source_ids": []}, datetime.now(timezone.utc))
    with connect() as conn:
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", ("stale-evaluation", json.dumps({"recommendation_group": "priority", "career_alignment": 99}), "jev-latest", "old", "old", stamp))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, "stale-evaluation", stamp))

    all_jobs = list_jobs(tab="all")
    assert all_jobs[0]["evaluation"] is None
    assert all_jobs[0]["evaluation_pending"] is True
    assert list_jobs(tab="for_you") == []


def test_default_for_you_feed_includes_priority_and_worth_exploring_only(isolated_db):
    import json
    from db import connect
    from main import list_jobs
    from services.matching import evaluation_fingerprint
    from services.sync import _persist_job, now_iso

    stamp = now_iso()
    prefs = {"roles": ["AI Engineer"], "desired_work": "Build LLM applications", "location": [], "seniority": [], "employment_type": []}
    with connect() as conn:
        conn.execute("INSERT INTO preferences(id,data_json,updated_at) VALUES(1,?,?)", (json.dumps(prefs), stamp))
    job_ids = {}
    for group in ("priority", "worth_exploring", "adjacent"):
        description = (f"Responsibilities: build LLM applications for {group} roles. Qualifications: Python experience. ") * 8
        url = f"https://careers.acme.example/jobs/{group}"
        job_id, _, _ = _persist_job({"title": "AI Engineer", "company": "Acme", "location": None, "employment_type": None, "description": description, "job_url": url}, {"canonical_url": url, "original_url": url, "source_ids": []}, datetime.now(timezone.utc))
        job_ids[group] = job_id
        with connect() as conn:
            stored = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
            fingerprint = evaluation_fingerprint(stored, prefs, None)
            result = {"decision": "strong" if group == "priority" else "possible", "overall_fit": 75, "career_alignment": 80, "qualification_alignment": 70, "qualification_evidence_status": "confirmed", "recommendation_group": group}
            conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (fingerprint, json.dumps(result), "jev-latest", "current", "current", stamp))
            conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, fingerprint, stamp))

    for_you = {job["id"] for job in list_jobs(tab="for_you")}
    exploration = {job["id"] for job in list_jobs(tab="worth_exploring")}
    assert for_you == {job_ids["priority"], job_ids["worth_exploring"]}
    assert exploration == {job_ids["worth_exploring"]}


def test_tinyfish_live_requests_are_quota_counted_but_costed_as_free(monkeypatch):
    from config import settings
    import providers.tinyfish as tinyfish

    reserved = []
    settled = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"results": []}

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            return Response()

        async def post(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(settings, "live_validation_mode", True)
    monkeypatch.setattr(settings, "tinyfish_api_key", "test-key")
    monkeypatch.setattr(tinyfish.httpx, "AsyncClient", Client)
    monkeypatch.setattr(tinyfish, "begin_tinyfish_request", lambda category, units=1: reserved.append((category, units)) or "reservation")
    monkeypatch.setattr(tinyfish, "settle_fixed_reservation", lambda _reservation, cost: settled.append(cost))
    client = tinyfish.TinyFishClient()
    asyncio.run(client.search("site:example.com jobs"))
    asyncio.run(client.fetch(["https://example.com/jobs/1", "https://example.com/jobs/2"], format="html"))
    assert reserved == [("tinysearch", 1), ("tinyfetch_urls", 2)]
    assert settled == [0.0, 0.0]


def test_jev_only_benchmark_mode_persists_match_without_touching_deepseek(isolated_db, monkeypatch):
    from db import connect
    from services.sync import _evaluate_and_explain, now_iso

    stamp = now_iso()
    description = "Responsibilities: Build Python backend APIs and maintain data services. Qualifications: Python and SQL project experience. " * 6
    with connect() as conn:
        conn.execute(
            "INSERT INTO jobs(id,title,company,description,content_fingerprint,job_url,first_seen_at,last_seen_at,last_verified_at) VALUES(?,?,?,?,?,?,?,?,?)",
            ("job-1", "Backend Intern", "Example", description, "content-fp", "https://example.com/jobs/1", stamp, stamp, stamp),
        )

    class OneJev:
        async def evaluate(self, *_args):
            return {"decision": "strong", "qualification_evidence_status": "unknown", "overall_fit": 55, "career_alignment": 75, "qualification_alignment": 50, "confidence": 0.7, "model": "jev-test", "usage": {"input_tokens": 100, "output_tokens": 10}}

    class ForbiddenDeepSeek:
        async def explain(self, *_args):
            raise AssertionError("Jev-only benchmark mode must not call DeepSeek")

    monkeypatch.setattr("services.sync.JevClient", OneJev)
    monkeypatch.setattr("services.sync.DeepSeekClient", ForbiddenDeepSeek)
    summary = {
        "jev_cache_hits": 0, "evaluation_failures": 0, "evaluation_deferred": 0,
        "deepseek_cache_hits": 0, "deepseek_fallback_cache_hits": 0,
        "deepseek_retry_deferred": 0, "explanation_deferred": 0,
        "jev_evaluations": 0, "deepseek_explanations": 0,
        "jev_input_tokens": 0, "jev_output_tokens": 0,
        "deepseek_input_tokens": 0, "deepseek_output_tokens": 0,
        "errors": [], "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": [],
    }
    asyncio.run(_evaluate_and_explain(
        {"job-1"}, {"roles": ["Backend Engineer"], "desired_work": "Build APIs"}, None,
        summary, include_explanations=False,
    ))
    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM job_evaluations WHERE job_id='job-1'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM job_explanations WHERE job_id='job-1'").fetchone()[0] == 0
    assert summary["jev_evaluations"] == 1
    assert summary["deepseek_explanations"] == 0
