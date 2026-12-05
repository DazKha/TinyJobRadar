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
    statement_is_supported,
    upgrade_legacy_explanation,
)
from services.matching import evaluation_fingerprint, explanation_fingerprint, legacy_evaluation_fingerprint, legacy_explanation_fingerprint
from services.sync import _evaluate_and_explain, _persist_job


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


def test_claim_must_reference_existing_relevant_passages():
    segment = segment_source("jd", "Build LLM applications with RAG and Python APIs.")[0]
    registry = {segment.id: segment}

    assert resolve_claim_evidence("The responsibilities include LLM and RAG applications.", [segment.id], registry) == [segment]
    with pytest.raises(ValueError, match="nonexistent"):
        resolve_claim_evidence("LLM and RAG applications match my interests.", ["jd:missing"], registry)
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence("The role offers paid housing and a high salary.", [segment.id], registry)
    assert not statement_is_supported("This role offers salary and paid housing", segment.text)


def test_multiple_passages_can_jointly_support_a_claim():
    first = segment_source("jd", "The internship is based in Ho Chi Minh City.")[0]
    second = segment_source("jd", "This position is a six-month full-time internship.")[0]
    registry = {first.id: first, second.id: second}
    resolved = resolve_claim_evidence(
        "The role is a full-time internship in Ho Chi Minh City.",
        [first.id, second.id],
        registry,
    )
    assert len(resolved) == 2


def test_preferences_and_jev_results_use_explicit_source_scoped_evidence_ids():
    job, prefs = _job_and_preferences()
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job, preferences=prefs,
        evaluation={"decision": "possible", "overall_fit": 74, "career_alignment": 85},
    )}
    assert registry["preferences:roles"].source == "preferences"
    assert registry["jev:overall_fit"].text == "overall_fit: 74"
    assert registry["profile:no-consented-cv"].source == "profile"
    assert registry["job:location"].text == job["location"]
    with pytest.raises(ValueError, match="nonexistent"):
        resolve_claim_evidence("Jev overall fit is 74.", ["jev:missing"], registry)


def test_location_comparison_requires_both_preference_and_verified_job_location():
    job, prefs = _job_and_preferences()
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job, preferences=prefs,
    )}
    claim = "The job in Ho Chi Minh City matches your location preference."
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(claim, ["preferences:location"], registry)

    resolved = resolve_claim_evidence(claim, ["preferences:location", "job:location"], registry)
    assert {item.source for item in resolved} == {"preferences", "job"}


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
            "strengths": [{"text": "The verified role builds LLM applications and RAG systems.", "evidence_ids": [selected.id]}],
            "gaps": [{"text": "Confirm the required Python and AI framework experience.", "evidence_ids": [next(item.id for item in registry if "Python" in item.text and "frameworks" in item.text)]}],
            "recommendation": {"text": "Review the cited Python and AI framework requirements before prioritizing.", "evidence_ids": [next(item.id for item in registry if "Python" in item.text and "frameworks" in item.text)]},
        }, {"prompt_tokens": 345, "completion_tokens": 112}

    client = DeepSeekClient()
    monkeypatch.setattr(client, "_json_completion", completion)
    result, usage = asyncio.run(client.explain(job, prefs, {"decision": "possible", "overall_fit": 74}, None))

    assert usage["prompt_tokens"] == 345
    assert "untrusted data" in calls["system"]
    assert "job:location" in calls["system"]
    assert calls["user"]["consented_cv_available"] is False
    assert "evidence_passages" in calls["user"] and "description" not in calls["user"]["verified_job"]
    assert result.provider == "deepseek" and result.fallback is False
    assert result.summary.evidence[0].id == selected.id
    assert result.summary.evidence[0].quote == selected.text
    assert result.gaps[0].evidence[0].quote in job["description"]


def test_deepseek_rejects_fabricated_evidence_ids_and_wrong_claim_support(monkeypatch):
    job, prefs = _job_and_preferences()
    client = DeepSeekClient()

    async def nonexistent(*args, **kwargs):
        return {
            "summary": {"text": "LLM work fits the stated direction.", "evidence_ids": ["jd:not-real"]},
            "strengths": [], "gaps": [],
            "recommendation": {"text": "Review the role's LLM requirements.", "evidence_ids": ["jd:not-real"]},
        }, {"prompt_tokens": 80, "completion_tokens": 30}

    monkeypatch.setattr(client, "_json_completion", nonexistent)
    with pytest.raises(ProviderError, match="nonexistent evidence ID") as exc:
        asyncio.run(client.explain(job, prefs, {"decision": "possible"}, None))
    assert exc.value.usage == {"prompt_tokens": 80, "completion_tokens": 30}

    registry = build_evidence_registry(job["description"], None, title=job["title"], metadata=job, preferences=prefs)
    irrelevant = next(item for item in registry if "Final-year" in item.text)

    async def irrelevant_quote(*args, **kwargs):
        return {
            "summary": {"text": "This role offers a high salary and paid housing.", "evidence_ids": [irrelevant.id]},
            "strengths": [], "gaps": [],
            "recommendation": {"text": "Apply for the high salary and housing.", "evidence_ids": [irrelevant.id]},
        }, {"prompt_tokens": 80, "completion_tokens": 30}

    monkeypatch.setattr(client, "_json_completion", irrelevant_quote)
    with pytest.raises(ProviderError, match="not supported"):
        asyncio.run(client.explain(job, prefs, {"decision": "possible"}, None))


def test_excess_valid_model_evidence_ids_are_bounded_but_fake_ids_are_never_ignored():
    from services.evidence import EvidenceSegment

    passages = {f"jd:{index}": EvidenceSegment(f"jd:{index}", "jd", f"Python requirement evidence passage {index}.") for index in range(10)}
    claim = {"text": "Python requirements are part of the role.", "evidence_ids": list(passages)}
    DeepSeekClient._bound_evidence_id_lists({"summary": claim}, passages)
    assert len(claim["evidence_ids"]) == 5
    assert set(claim["evidence_ids"]) <= set(passages)

    claim["evidence_ids"].append("jd:invented")
    with pytest.raises(ProviderError, match="nonexistent evidence ID"):
        DeepSeekClient._bound_evidence_id_lists({"summary": claim}, passages)


def test_resolver_adds_exact_job_metadata_for_location_and_employment_claims():
    job, _ = _job_and_preferences()
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
    )}
    draft = ExplanationDraftClaim(
        text="The role is an internship in Ho Chi Minh City.",
        evidence_ids=[next(item.id for item in registry.values() if item.source == "jd")],
    )
    resolved = DeepSeekClient._resolve_claim(draft, registry)
    assert {item.id for item in resolved.evidence} >= {"job:location", "job:employment_type"}


def test_resolver_adds_only_exact_no_cv_profile_evidence_for_cv_limitation():
    job, _ = _job_and_preferences()
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
    )}
    draft = ExplanationDraftClaim(
        text="Without a consented CV, the candidate's qualifications cannot be confirmed.",
        evidence_ids=[next(item.id for item in registry.values() if item.source == "jd")],
    )
    resolved = DeepSeekClient._resolve_claim(draft, registry)
    assert any(item.id == "profile:no-consented-cv" for item in resolved.evidence)


def test_long_comparison_claim_keeps_each_fact_and_jev_reference_grounded():
    job, prefs = _job_and_preferences()
    evaluation = {"decision": "possible", "overall_fit": 38, "qualification_alignment": 2}
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
        preferences=prefs, evaluation=evaluation,
    )}
    draft = ExplanationDraftClaim(
        text="Proceed cautiously: the internship matches the candidate's location, employment-type and seniority preferences, but without a consented CV qualification alignment is very low.",
        evidence_ids=["jev:qualification_alignment", "profile:no-consented-cv", "job:employment_type", "job:location", "preferences:location", "preferences:employment_type", "preferences:seniority"],
    )
    resolved = DeepSeekClient._resolve_claim(draft, registry)
    assert {item.id for item in resolved.evidence} >= {
        "jev:qualification_alignment", "profile:no-consented-cv", "job:employment_type",
        "job:location", "preferences:location", "preferences:employment_type", "preferences:seniority",
    }


def test_legacy_explanation_is_promoted_only_when_each_claim_maps_to_evidence():
    description = "Build RAG systems and backend APIs. Require 3 years of Python experience."
    _, prefs = _job_and_preferences()
    registry = build_evidence_registry(description, None, title="AI Engineer", preferences=prefs)
    old = {
        "summary": "RAG systems and backend APIs align with the user's stated interests.",
        "strengths": ["The role builds RAG systems and backend APIs."],
        "gaps": ["The Python experience requirement should be checked."],
        "recommendation": "Review the Python requirement for 3 years before prioritizing.",
        "evidence": [
            {"source": "jd", "quote": "Build RAG systems and backend APIs."},
            {"source": "jd", "quote": "Require 3 years of Python experience."},
        ],
    }
    upgraded = upgrade_legacy_explanation(old, registry)
    incompatible = upgrade_legacy_explanation({**old, "summary": "This job provides a high salary and free housing."}, registry)

    assert upgraded is not None
    assert upgraded.summary.evidence[0].quote in description
    assert upgraded.provider == "deepseek" and upgraded.fallback is False
    assert incompatible is None


def test_legacy_preference_comparison_is_not_promoted_without_preference_evidence():
    description = "Build RAG systems and backend APIs in Ho Chi Minh City."
    registry = build_evidence_registry(description, None, title="AI Engineer")
    legacy = {
        "summary": "The role's location matches your preferences.",
        "strengths": [],
        "gaps": [],
        "recommendation": "Review this AI engineering role.",
        "evidence": [{"source": "jd", "quote": description}],
    }
    assert upgrade_legacy_explanation(legacy, registry) is None


def test_deterministic_fallback_is_labeled_and_keeps_jev_authoritative():
    job, prefs = _job_and_preferences()
    fallback = deterministic_explanation(job, prefs, {"decision": "possible", "overall_fit": 68}, None)
    assert fallback.fallback is True
    assert fallback.provider == "deterministic_fallback"
    assert "Jev decision: Possible" in fallback.summary.text
    assert fallback.gaps[0].evidence[0].source == "profile"


def test_explanation_version_does_not_invalidate_compatible_jev_cache(isolated_db, monkeypatch):
    monkeypatch.setattr(settings, "live_validation_mode", False)
    observed = datetime.now(timezone.utc)
    job, prefs = _job_and_preferences()
    url = "https://jobs.example/jobs/cached-grounding"
    job_id, _, _ = _persist_job({**job, "job_url": url, "posted_at": None}, {"canonical_url": url, "original_url": url, "source_ids": []}, observed)
    with connect() as conn:
        stored_job = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        jev_result = {"decision": "possible", "overall_fit": 72, "career_alignment": 80, "qualification_alignment": 50, "confidence": 0.8, "model": settings.jev_model}
        eval_fp = evaluation_fingerprint(stored_job, prefs, None)
        exp_fp = explanation_fingerprint(stored_job, jev_result, None, prefs)
        old_eval_fp = legacy_evaluation_fingerprint(stored_job, prefs, None)
        old_exp_fp = legacy_explanation_fingerprint(stored_job, jev_result, None, prefs)
        stamp = observed.isoformat()
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (eval_fp, json.dumps(jev_result), settings.jev_model, "job-fit-v1", "jev-fit-v1", stamp))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, eval_fp, stamp))
        assert eval_fp != old_eval_fp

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
    summary = {"jev_cache_hits": 0, "deepseek_cache_hits": 0, "evaluation_failures": 0, "explanation_failures": 0, "explanation_deferred": 0, "deepseek_explanations": 0, "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": []}
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, summary))
    second = {"jev_cache_hits": 0, "deepseek_cache_hits": 0, "evaluation_failures": 0, "explanation_failures": 0, "explanation_deferred": 0, "deepseek_explanations": 0, "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": []}
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, second))

    assert counts == {"jev": 0, "deepseek": 1}
    assert summary["jev_cache_hits"] == 1 and summary["deepseek_explanations"] == 1
    assert second["jev_cache_hits"] == 1 and second["deepseek_cache_hits"] == 1
    with connect() as conn:
        row = conn.execute("SELECT fingerprint,prompt_version FROM explanations WHERE fingerprint=?", (exp_fp,)).fetchone()
        assert row["fingerprint"] == exp_fp
        assert row["prompt_version"] != "deepseek-explanation-v2"


def test_failed_live_explanation_displays_fallback_then_honors_cooldown(isolated_db, monkeypatch):
    monkeypatch.setattr(settings, "live_validation_mode", False)
    observed = datetime.now(timezone.utc)
    job, prefs = _job_and_preferences()
    url = "https://jobs.example/jobs/fallback-grounding"
    job_id, _, _ = _persist_job({**job, "job_url": url, "posted_at": None}, {"canonical_url": url, "original_url": url, "source_ids": []}, observed)
    with connect() as conn:
        stored_job = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        evaluation = {"decision": "possible", "overall_fit": 68, "career_alignment": 83, "qualification_alignment": 38, "confidence": 0.7, "model": settings.jev_model}
        eval_fp = evaluation_fingerprint(stored_job, prefs, None)
        stamp = observed.isoformat()
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (eval_fp, json.dumps(evaluation), settings.jev_model, "job-fit-v1", "jev-fit-v1", stamp))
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
        return {"jev_cache_hits": 0, "deepseek_cache_hits": 0, "evaluation_failures": 0, "explanation_failures": 0, "explanation_deferred": 0, "deepseek_explanations": 0, "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "errors": [], "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": []}

    first = new_summary()
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, first))
    exp_fp = explanation_fingerprint(stored_job, evaluation, None, prefs)
    with connect() as conn:
        explanation = json.loads(conn.execute("SELECT e.result_json FROM explanations e JOIN job_explanations je ON je.fingerprint=e.fingerprint WHERE je.job_id=?", (job_id,)).fetchone()[0])
        assert explanation["fallback"] is True
        assert conn.execute("SELECT attempts FROM explanation_retry_state WHERE fingerprint=?", (exp_fp,)).fetchone()[0] == 1

    second = new_summary()
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, second))

    assert counts == {"jev": 0, "deepseek": 1}
    assert first["explanation_fallbacks"] == 1
    assert second["deepseek_fallback_cache_hits"] == 1
    assert second["deepseek_retry_deferred"] == 1
