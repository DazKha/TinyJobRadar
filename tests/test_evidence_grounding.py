import asyncio
import json
from datetime import datetime, timezone

import pytest

from config import settings
from db import connect
from models import ExplanationDraftClaim, GroundedClaim, JobExplanation, ResolvedEvidence
from providers.deepseek import DeepSeekClient, deterministic_explanation
from providers.tinyfish import ProviderError
from services.evidence import (
    build_evidence_registry,
    resolve_claim_evidence,
    segment_source,
)
from services.matching import EXPLANATION_PROMPT_VERSION, JEV_PROMPT_VERSION, RUBRIC_VERSION, evaluation_fingerprint, explanation_fingerprint
from services.sync import _evaluate_and_explain, _persist_job


def test_explanation_claims_accept_detailed_text_over_600_characters():
    detailed = "A detailed, evidence-grounded comparison. " * 20
    draft = ExplanationDraftClaim(text=detailed, evidence_ids=["jd:example"])
    resolved = GroundedClaim(text=detailed, evidence=[ResolvedEvidence(id="jd:example", source="jd", quote="Verified job description passage.")])
    assert len(draft.text) > 600
    assert len(resolved.text) > 600


def _job_and_preferences():
    job = {
        "title": "AI Engineer Intern",
        "company": "Example",
        "location": "Ho Chi Minh City",
        "employment_type": "Internship",
        "description": "\n".join([
            "Responsibilities\nBuild LLM applications and RAG systems with Python backend APIs. "
            "Work with retrieval augmented generation and deploy prototypes for users.\n"
            "Qualifications\nGood knowledge of Python, C++ or AI/ML frameworks. "
            "Final-year university student status is required."
        ] * 4),
    }
    prefs = {
        "roles": ["AI Engineer", "Backend Engineer"],
        "desired_work": "Build LLM applications, RAG systems and backend APIs",
        "location": ["Ho Chi Minh City"],
        "seniority": ["Intern", "Junior"],
        "employment_type": ["Internship"],
    }
    return job, prefs


def test_evidence_segments_are_stable_source_specific_and_exact_substrings():
    text = "Responsibilities\nBuild reliable Python APIs for RAG applications.\nSupport model evaluation and deployment."
    jd = segment_source("jd", text)
    repeat = segment_source("jd", text)
    cv = segment_source("cv", text)

    assert [part.id for part in jd] == [part.id for part in repeat]
    assert all(part.text in text for part in jd)
    assert {part.id.split(":", 1)[0] for part in jd} == {"jd"}
    assert jd[0].id != cv[0].id


def test_deepseek_returns_claims_with_server_resolved_original_passages(monkeypatch):
    job, prefs = _job_and_preferences()
    registry = build_evidence_registry(job["description"], None, title=job["title"], metadata=job, preferences=prefs)
    selected = next(item for item in registry if "LLM applications" in item.text)
    preference = next(item for item in registry if item.id == "preferences:desired_work")
    calls = {}

    async def completion(system, user, max_tokens=900, budget_category="deepseek_planning"):
        calls["system"] = system
        calls["user"] = json.loads(user)
        return {
            "summary": {"text": "LLM and RAG responsibilities match your stated work direction.", "evidence_ids": [selected.id, preference.id]},
            "strengths": {"text": "The verified role builds LLM applications and RAG systems.", "evidence_ids": [selected.id]},
            "gaps": {"text": "Confirm the required Python and AI framework experience.", "evidence_ids": [next(item.id for item in registry if "Python" in item.text and "frameworks" in item.text)]},
            "recommendation": {"text": "Review the cited Python and AI framework requirements before prioritizing.", "evidence_ids": [next(item.id for item in registry if "Python" in item.text and "frameworks" in item.text)]},
        }, {"prompt_tokens": 345, "completion_tokens": 112}

    client = DeepSeekClient()
    monkeypatch.setattr(client, "_json_completion", completion)
    result, usage = asyncio.run(client.explain(job, prefs, {"decision": "possible", "overall_fit": 74}, None))

    assert usage["prompt_tokens"] == 345
    assert "untrusted data" in calls["system"]
    assert "Put citations ONLY in evidence_ids" in calls["system"]
    assert "Never write evidence IDs" in calls["system"]
    assert "always be JSON arrays" in calls["system"]
    assert "job:location" in calls["system"]
    assert calls["user"]["consented_cv_available"] is False
    assert "evidence_passages" in calls["user"] and "description" not in calls["user"]["verified_job"]
    assert result.provider == "deepseek" and result.fallback is False
    assert result.summary.evidence[0].id == selected.id
    assert result.summary.evidence[0].quote == selected.text
    assert result.gaps[0].evidence[0].quote in job["description"]


def test_structural_citations_preserve_model_ids_and_do_not_claim_semantic_validation():
    jd = segment_source("jd", "Build LLM applications with RAG and Python APIs.")[0]
    cv = segment_source("cv", "Developed Python agent tools for internal users.")[0]
    registry = {item.id: item for item in (jd, cv)}
    # Source integrity does not assert the truth or entailment of generated prose.
    result = resolve_claim_evidence("Your unrelated skills may transfer.", [cv.id, jd.id], registry)
    assert result == [cv, jd]
    with pytest.raises(ValueError, match="nonexistent"):
        resolve_claim_evidence("Any interpretation.", ["jd:invented"], registry)
    with pytest.raises(ValueError, match="invalid evidence source"):
        resolve_claim_evidence("Any interpretation.", [jd.id], {jd.id: cv})


def test_deepseek_drops_invalid_optional_citations_without_rejecting_explanation(monkeypatch):
    job, prefs = _job_and_preferences()
    registry = build_evidence_registry(job["description"], None, title=job["title"], metadata=job, preferences=prefs)
    valid_id = next(item.id for item in registry if item.source == "jd")
    value = {
        "summary": {"text": "Review this role.", "evidence_ids": [valid_id]},
        "strengths": [{"text": "A comparison.", "evidence_ids": ["cv:invented", valid_id]}],
        "gaps": [],
        "recommendation": {"text": "Review the requirements.", "evidence_ids": [valid_id]},
    }
    async def completion(*args, **kwargs):
        return value, {"prompt_tokens": 80, "completion_tokens": 30}
    client = DeepSeekClient()
    monkeypatch.setattr(client, "_json_completion", completion)
    result, _ = asyncio.run(client.explain(job, prefs, {"decision": "possible"}, None))
    assert len(result.strengths) == 1
    assert [item.id for item in result.strengths[0].evidence] == [valid_id]

    value["strengths"] = [{"text": "No usable citation.", "evidence_ids": ["cv:invented"]}]
    result, _ = asyncio.run(client.explain(job, prefs, {"decision": "possible"}, None))
    assert result.strengths == []

    # Required fields still need the expected output shape.
    value["strengths"] = "not a list"
    value["summary"] = []
    with pytest.raises(ProviderError, match="schema validation"):
        asyncio.run(client.explain(job, prefs, {"decision": "possible"}, None))


def test_deepseek_uses_only_redacted_cv_and_no_cv_when_unavailable(monkeypatch):
    job, prefs = _job_and_preferences()
    seen = []
    async def completion(system, user, *args):
        payload = json.loads(user)
        seen.append(payload)
        jd = next(item["id"] for item in payload["evidence_passages"] if item["source"] == "jd")
        return {"summary": {"text": "A relevant role.", "evidence_ids": [jd]}, "strengths": [], "gaps": [], "recommendation": {"text": "Review this role.", "evidence_ids": [jd]}}, {}
    client = DeepSeekClient()
    monkeypatch.setattr(client, "_json_completion", completion)
    asyncio.run(client.explain(job, prefs, {"decision": "possible"}, None))
    asyncio.run(client.explain(job, prefs, {"decision": "possible"}, "Built Python tools. Contact jane@example.com or +1 (415) 555-0137."))
    assert not seen[0]["consented_cv_available"]
    assert not any(item["source"] == "cv" for item in seen[0]["evidence_passages"])
    encoded = json.dumps(seen[1])
    assert seen[1]["consented_cv_available"]
    assert "jane@example.com" not in encoded and "555-0137" not in encoded


def test_deterministic_fallback_is_labeled_and_keeps_jev_authoritative():
    job, prefs = _job_and_preferences()
    fallback = deterministic_explanation(job, prefs, {"decision": "possible", "overall_fit": 68}, None)
    assert fallback.fallback is True
    assert fallback.provider == "deterministic_fallback"
    assert "Jev decision: Possible" in fallback.summary.text
    assert fallback.gaps[0].evidence[0].source == "profile"


def test_deterministic_fallback_does_not_reuse_a_requirement_as_a_fit_strength():
    job, prefs = _job_and_preferences()
    job["description"] = "Qualifications: Build LLM applications and RAG systems with Python APIs; 3 years of Python experience required."
    fallback = deterministic_explanation(job, prefs, {"decision": "possible"}, None)
    assert fallback.gaps
    assert fallback.strengths == []


def test_deterministic_fallback_uses_distinct_responsibility_and_requirement_passages():
    job, prefs = _job_and_preferences()
    job["description"] = "Build LLM applications and RAG systems with Python APIs.\nQualifications\nThree years of production Python experience is required."
    fallback = deterministic_explanation(job, prefs, {"decision": "possible"}, None)
    if fallback.strengths:
        assert fallback.strengths[0].evidence[0].quote != fallback.gaps[0].evidence[0].quote


def test_explanation_version_does_not_invalidate_compatible_jev_cache(isolated_db, monkeypatch):
    monkeypatch.setattr(settings, "live_validation_mode", False)
    observed = datetime.now(timezone.utc)
    job, prefs = _job_and_preferences()
    url = "https://jobs.example/jobs/cached-grounding"
    job_id, _, _ = _persist_job({**job, "job_url": url, "posted_at": None}, {"canonical_url": url, "original_url": url, "source_ids": []}, observed)
    with connect() as conn:
        stored_job = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        jev_result = {"decision": "possible", "raw_jev_decision": "possible", "application_recommendation": "consider", "recommendation_group": "worth_exploring", "qualification_evidence_status": "unknown", "overall_fit": 72, "career_alignment": 80, "qualification_alignment": 50, "confidence": 0.8, "model": settings.jev_model}
        eval_fp = evaluation_fingerprint(stored_job, prefs, None)
        exp_fp = explanation_fingerprint(stored_job, jev_result, None, prefs)
        stamp = observed.isoformat()
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (eval_fp, json.dumps(jev_result), settings.jev_model, RUBRIC_VERSION, JEV_PROMPT_VERSION, stamp))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, eval_fp, stamp))

    registry = build_evidence_registry(job["description"], None, title=job["title"], metadata=job, preferences=prefs)
    selected = next(item for item in registry if "LLM applications" in item.text)
    answer = GroundedClaim(text="The posting builds LLM applications.", evidence=[ResolvedEvidence(**selected.citation_dict())])
    explanation = JobExplanation(summary=answer, strengths=[answer], gaps=[], recommendation=answer)
    counts = {"jev": 0, "deepseek": 0}

    class NoJev:
        def __init__(self, *args, **kwargs): pass
        async def evaluate(self, *args, **kwargs):
            counts["jev"] += 1
            raise AssertionError("unchanged effective Jev inputs must use the existing cache")

    class FakeDeepSeek:
        def __init__(self, *args, **kwargs): pass
        async def explain(self, *args, **kwargs):
            counts["deepseek"] += 1
            return explanation, {"prompt_tokens": 100, "completion_tokens": 50}

    monkeypatch.setattr("services.sync.JevClient", NoJev)
    monkeypatch.setattr("services.sync.DeepSeekClient", FakeDeepSeek)
    summary = {"jev_cache_hits": 0, "deepseek_cache_hits": 0, "evaluation_failures": 0, "explanation_failures": 0, "explanation_deferred": 0, "deepseek_explanations": 0, "deepseek_retry_deferred": 0, "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": []}
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, summary))
    second = {"jev_cache_hits": 0, "deepseek_cache_hits": 0, "evaluation_failures": 0, "explanation_failures": 0, "explanation_deferred": 0, "deepseek_explanations": 0, "deepseek_retry_deferred": 0, "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": []}
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, second))

    assert counts == {"jev": 0, "deepseek": 1}
    assert summary["jev_cache_hits"] == 1 and summary["deepseek_explanations"] == 1
    assert second["jev_cache_hits"] == 1 and second["deepseek_cache_hits"] == 1
    with connect() as conn:
        row = conn.execute("SELECT fingerprint,prompt_version FROM explanations WHERE fingerprint=?", (exp_fp,)).fetchone()
        assert row["fingerprint"] == exp_fp
        assert row["prompt_version"] != "deepseek-explanation-v2"


def test_failed_live_explanation_displays_fallback_then_retries_next_request(isolated_db, monkeypatch):
    monkeypatch.setattr(settings, "live_validation_mode", False)
    observed = datetime.now(timezone.utc)
    job, prefs = _job_and_preferences()
    url = "https://jobs.example/jobs/fallback-grounding"
    job_id, _, _ = _persist_job({**job, "job_url": url, "posted_at": None}, {"canonical_url": url, "original_url": url, "source_ids": []}, observed)
    with connect() as conn:
        stored_job = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        evaluation = {"decision": "possible", "raw_jev_decision": "possible", "qualification_evidence_status": "unknown", "recommendation_group": "worth_exploring", "overall_fit": 68, "career_alignment": 83, "qualification_alignment": 38, "confidence": 0.7, "model": settings.jev_model}
        eval_fp = evaluation_fingerprint(stored_job, prefs, None)
        stamp = observed.isoformat()
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (eval_fp, json.dumps(evaluation), settings.jev_model, RUBRIC_VERSION, JEV_PROMPT_VERSION, stamp))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, eval_fp, stamp))

    counts = {"jev": 0, "deepseek": 0}

    class NoJev:
        def __init__(self, *args, **kwargs): pass
        async def evaluate(self, *args, **kwargs):
            counts["jev"] += 1
            raise AssertionError("existing Jev result must be reused after explanation failure")

    class BrokenDeepSeek:
        def __init__(self, *args, **kwargs): pass
        async def explain(self, *args, **kwargs):
            counts["deepseek"] += 1
            raise ProviderError("bounded test provider failure", {"prompt_tokens": 20, "completion_tokens": 0})

    monkeypatch.setattr("services.sync.JevClient", NoJev)
    monkeypatch.setattr("services.sync.DeepSeekClient", BrokenDeepSeek)

    def new_summary():
        return {"jev_cache_hits": 0, "deepseek_cache_hits": 0, "evaluation_failures": 0, "explanation_failures": 0, "explanation_deferred": 0, "deepseek_explanations": 0, "deepseek_retry_deferred": 0, "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "errors": [], "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": []}

    first = new_summary()
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, first))
    exp_fp = explanation_fingerprint(stored_job, evaluation, None, prefs)
    with connect() as conn:
        explanation = json.loads(conn.execute("SELECT e.result_json FROM explanations e JOIN job_explanations je ON je.fingerprint=e.fingerprint WHERE je.job_id=?", (job_id,)).fetchone()[0])
        assert explanation["fallback"] is True
        assert conn.execute("SELECT count(*) FROM explanation_retry_state WHERE fingerprint=?", (exp_fp,)).fetchone()[0] == 0

    second = new_summary()
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, second))

    assert counts == {"jev": 0, "deepseek": 2}
    assert first["explanation_fallbacks"] == 1
    assert second["explanation_fallbacks"] == 1
    assert second["deepseek_retry_deferred"] == 0
