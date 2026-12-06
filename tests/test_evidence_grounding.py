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
from services.matching import EXPLANATION_PROMPT_VERSION, JEV_PROMPT_VERSION, RUBRIC_VERSION, evaluation_fingerprint, explanation_fingerprint, legacy_evaluation_fingerprint, legacy_explanation_fingerprint
from services.sync import _evaluate_and_explain, _persist_job, _promote_compatible_explanation_cache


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


def test_candidate_comparison_requires_both_jd_and_cv_evidence():
    jd = segment_source("jd", "Develop LLM agent tools for internal engineering teams.")[0]
    cv = segment_source("cv", "Developed LLM agent projects using Python.")[0]
    registry = {part.id: part for part in (jd, cv)}
    claim = "Your LLM agent projects provide a foundation for developing LLM agent tools."
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(claim, [jd.id], registry)
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(claim, [cv.id], registry)
    assert {part.source for part in resolve_claim_evidence(claim, [jd.id, cv.id], registry)} == {"jd", "cv"}


def test_senior_professional_requirement_and_junior_preference_remain_distinct():
    jd = segment_source("jd", "Requires five years of professional software engineering experience.")[0]
    registry = {part.id: part for part in build_evidence_registry(
        jd.text, "Developed personal RAG applications and academic NLP research.",
        preferences={"seniority": ["Intern", "Junior"]},
    )}
    claim = "The role requires five years of professional software engineering experience, while your seniority preference is Junior."
    resolved = resolve_claim_evidence(claim, [jd.id, "preferences:seniority"], registry)
    assert {part.source for part in resolved} == {"jd", "preferences"}
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence("The role requires two years of professional software engineering experience.", [jd.id], registry)


def test_no_cv_cannot_infer_qualifications_from_job_requirements():
    jd = segment_source("jd", "Requires Python, FastAPI and PostgreSQL experience.")[0]
    registry = {part.id: part for part in build_evidence_registry(jd.text, None)}
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence("Your Python experience aligns with the Python requirement.", [jd.id], registry)
    unknown = "Qualification evidence is unknown because no consented CV was supplied."
    assert resolve_claim_evidence(unknown, ["profile:no-consented-cv"], registry)


def test_jev_cannot_substitute_for_sources_in_cv_or_jd_comparisons():
    jd = segment_source("jd", "Use SQL for dataset preparation and validation.")[0]
    cv = segment_source("cv", "Technical skills include Python and SQL.")[0]
    registry = {part.id: part for part in build_evidence_registry(
        jd.text, cv.text, evaluation={"qualification_evidence_status": "confirmed"},
    )}
    gap = "The role names SQL for dataset preparation and validation, while your CV lists SQL as a skill."
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(gap, ["jev:qualification_evidence_status"], registry)
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(gap, [cv.id], registry)
    assert {part.source for part in resolve_claim_evidence(gap, [jd.id, cv.id], registry)} == {"jd", "cv"}
    recommendation = "In your cover letter, highlight SQL experience for the JD's dataset preparation work."
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(recommendation, [cv.id], registry)


def test_cv_employer_reference_needs_cv_evidence_not_current_employer():
    jd = segment_source("jd", "Build Python automation for internal tools.")[0]
    cv = segment_source("cv", "At Bosch, built Python automation for internal tools.")[0]
    registry = {part.id: part for part in build_evidence_registry(jd.text, cv.text, metadata={"company": "GeoComply"})}
    claim = "Your Python automation at Bosch aligns with internal tools work."
    assert {part.source for part in resolve_claim_evidence(claim, [jd.id, cv.id], registry)} == {"jd", "cv"}
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(claim, [jd.id], registry)


def test_internship_metadata_augmentation_preserves_model_citations():
    job, prefs = _job_and_preferences()
    registry = {part.id: part for part in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job, preferences=prefs,
    )}
    jd = next(part for part in registry.values() if part.source == "jd" and "LLM applications" in part.text)
    claim = ExplanationDraftClaim(text="The internship builds LLM applications.", evidence_ids=[jd.id])
    resolved = DeepSeekClient._resolve_claim(claim, registry)
    assert {part.id for part in resolved.evidence} == {jd.id, "job:employment_type"}
    registry["job:employment_type"] = type(jd)("job:employment_type", "job", "Full-time")
    with pytest.raises(ProviderError, match="not supported"):
        DeepSeekClient._resolve_claim(claim, registry)


def test_internship_can_compare_career_preference_without_inventing_employment_preference():
    description = "The infrastructure team builds cloud infrastructure, platform automation and developer tools."
    prefs = {"desired_work": "Build AI agents and LLM features"}
    registry = {part.id: part for part in build_evidence_registry(
        description, None, metadata={"employment_type": "Internship"}, preferences=prefs,
    )}
    jd = next(part for part in registry.values() if part.source == "jd")
    claim = ExplanationDraftClaim(
        text="The internship centers on cloud infrastructure and platform automation, which only partly matches the candidate's preference for building AI agents and LLM features.",
        evidence_ids=[jd.id, "preferences:desired_work"],
    )
    resolved = DeepSeekClient._resolve_claim(claim, registry)
    assert {part.id for part in resolved.evidence} == {jd.id, "preferences:desired_work", "job:employment_type"}


def test_comparison_cannot_attribute_job_technologies_to_unrelated_cv_evidence():
    jd = segment_source("jd", "Build Python and FastAPI applications, and write testing documentation.")[0]
    cv = segment_source("cv", "Developed Python agent API tools and technical documentation.")[0]
    registry = {part.id: part for part in (jd, cv)}
    for text in (
        "Python and FastAPI work aligns with your FastAPI agent API experience.",
        "The testing and documentation requirement aligns with your technical documentation skills.",
    ):
        with pytest.raises(ValueError, match="not supported"):
            resolve_claim_evidence(text, [jd.id, cv.id], registry)


def test_skills_list_does_not_establish_deployment_experience():
    jd = segment_source("jd", "Backend development and deployment with Docker is a nice-to-have.")[0]
    cv = segment_source("cv", "Backend and Deployment: FastAPI, Docker, SQLite.")[0]
    registry = {part.id: part for part in (jd, cv)}
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence("Your FastAPI and Docker deployment experience aligns with the backend deployment work.", [jd.id, cv.id], registry)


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
    with pytest.raises(ProviderError, match="more than eight"):
        DeepSeekClient._bound_evidence_id_lists({"summary": claim}, passages)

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
        evidence_ids=["job:location", "job:employment_type"],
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
        evidence_ids=["profile:no-consented-cv"],
    )
    resolved = DeepSeekClient._resolve_claim(draft, registry)
    assert any(item.id == "profile:no-consented-cv" for item in resolved.evidence)


def test_long_comparison_claim_keeps_each_fact_and_jev_reference_grounded():
    job, prefs = _job_and_preferences()
    evaluation = {"decision": "possible", "overall_fit": 38, "qualification_alignment": 2, "qualification_evidence_status": "unknown"}
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
        preferences=prefs, evaluation=evaluation,
    )}
    draft = ExplanationDraftClaim(
        text="The internship in Ho Chi Minh City matches your location and internship preferences; qualification evidence is unknown without a consented CV, and Jev qualification alignment is 2.",
        evidence_ids=["jev:qualification_alignment", "jev:qualification_evidence_status", "profile:no-consented-cv", "job:employment_type", "job:location", "preferences:location", "preferences:employment_type"],
    )
    resolved = DeepSeekClient._resolve_claim(draft, registry)
    assert {item.id for item in resolved.evidence} >= {
        "jev:qualification_alignment", "jev:qualification_evidence_status", "profile:no-consented-cv", "job:employment_type",
        "job:location", "preferences:location", "preferences:employment_type",
    }


def test_typed_jev_and_profile_claims_are_value_grounded():
    job, prefs = _job_and_preferences()
    evaluation = {
        "decision": "possible", "career_alignment": 82,
        "qualification_alignment": 48, "qualification_evidence_status": "unknown",
    }
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
        preferences=prefs, evaluation=evaluation,
    )}
    valid = resolve_claim_evidence(
        "Jev marked this as Possible; career alignment is 82 and qualification evidence is unknown without a consented CV.",
        ["jev:decision", "jev:career_alignment", "jev:qualification_evidence_status", "profile:no-consented-cv"],
        registry,
    )
    assert {item.id for item in valid} == {
        "jev:decision", "jev:career_alignment", "jev:qualification_evidence_status", "profile:no-consented-cv",
    }
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(
            "Jev marked this as Strong and qualification evidence is confirmed.",
            ["jev:decision", "jev:qualification_evidence_status"], registry,
        )


def test_resolver_removes_redundant_metadata_and_adds_exact_jev_score_ids():
    job, prefs = _job_and_preferences()
    evaluation = {
        "decision": "strong", "overall_fit": 52, "career_alignment": 98,
        "qualification_alignment": 50, "qualification_evidence_status": "unknown",
    }
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
        preferences=prefs, evaluation=evaluation,
    )}
    role_preference = DeepSeekClient._resolve_claim(
        ExplanationDraftClaim(
            text="The candidate's stated role preferences include Backend Engineer.",
            evidence_ids=["preferences:roles"],
        ),
        registry,
    )
    assert [item.id for item in role_preference.evidence] == ["preferences:roles"]

    score_claim = DeepSeekClient._resolve_claim(
        ExplanationDraftClaim(
            text="Jev rates overall fit at 52; qualification alignment is 50 and remains unverified without a consented CV.",
            evidence_ids=["jev:overall_fit", "jev:qualification_alignment", "profile:no-consented-cv", "jev:qualification_evidence_status"],
        ),
        registry,
    )
    assert {item.id for item in score_claim.evidence} >= {
        "jev:overall_fit", "jev:qualification_alignment", "jev:qualification_evidence_status", "profile:no-consented-cv",
    }


def test_metadata_citations_cannot_support_conflicting_location_or_employment_claims():
    job, prefs = _job_and_preferences()
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job, preferences=prefs,
    )}
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(
            "The role is full-time and located in Hanoi.",
            ["job:employment_type", "job:location"], registry,
        )


def test_intern_seniority_preference_does_not_imply_internship_employment_type():
    job, prefs = _job_and_preferences()
    job["employment_type"] = None
    job["description"] = "The role requires 2 years (Middle) to 4+ years (Senior) NLP/ML Engineering experience."
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
        preferences={**prefs, "seniority": ["Intern", "Fresher", "Junior"]},
    )}
    claim = "The candidate's stated seniority preferences are Intern, Fresher, and Junior, while the role requires from 2 years (Middle) to 4+ years (Senior) NLP/ML Engineering experience."
    resolved = resolve_claim_evidence(
        claim,
        ["preferences:seniority", next(key for key, item in registry.items() if key.startswith("jd:") and "2 years" in item.text)],
        registry,
    )
    assert {item.id for item in resolved} == {
        "preferences:seniority", next(key for key, item in registry.items() if key.startswith("jd:") and "2 years" in item.text),
    }


def test_role_title_match_alone_cannot_support_career_preference_fit():
    job = {
        "title": "AI Engineer, GreenNode", "company": "VNG Careers",
        "location": "Hồ Chí Minh", "employment_type": None,
        "description": "Develop NLP and ML systems for text moderation and LLM safety.",
    }
    prefs = {"roles": ["AI Engineer"], "desired_work": "Build AI agents and RAG applications", "location": ["Ho Chi Minh City"]}
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job, preferences=prefs,
    )}
    claim = "The role title AI Engineer, GreenNode matches your stated AI Engineer role preference."
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(claim, ["job:title", "preferences:roles"], registry)


def test_deepseek_drops_unsupported_optional_title_match_and_keeps_grounded_claims(monkeypatch):
    job = {
        "title": "AI Engineer, GreenNode", "company": "VNG Careers",
        "location": "Hồ Chí Minh", "employment_type": None,
        "description": "Develop NLP and ML systems for text moderation and LLM safety.\nThe role requires 2 years (Middle) to 4+ years (Senior) NLP/ML Engineering experience.",
    }
    prefs = {
        "roles": ["AI Engineer"], "desired_work": "Build AI agents and RAG applications",
        "location": ["Ho Chi Minh City"], "seniority": ["Intern", "Fresher", "Junior"],
    }
    result = {
        "decision": "strong", "overall_fit": 44, "career_alignment": 73,
        "qualification_alignment": 49, "qualification_evidence_status": "unknown",
    }
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
        preferences=prefs, evaluation=result,
    )}
    duty = next(item.id for item in registry.values() if item.source == "jd" and "NLP and ML systems" in item.text)
    requirement = next(item.id for item in registry.values() if item.source == "jd" and "2 years" in item.text)

    async def completion(*args, **kwargs):
        return {
            "summary": {"text": "Jev marked this AI Engineer role as Strong with an overall fit score of 44.", "evidence_ids": ["jev:decision", "jev:overall_fit"]},
            "strengths": [
                {"text": "The role title AI Engineer, GreenNode matches your stated AI Engineer role preference.", "evidence_ids": ["job:title", "preferences:roles"]},
                {"text": "The location Hồ Chí Minh matches your location preference.", "evidence_ids": ["job:location", "preferences:location"]},
            ],
            "gaps": [
                {"text": "The candidate's stated seniority preferences are Intern, Fresher, and Junior, while the role requires from 2 years (Middle) to 4+ years (Senior) NLP/ML Engineering experience.", "evidence_ids": ["preferences:seniority", requirement]},
            ],
            "recommendation": {"text": "Review this strong Jev result while treating qualification evidence as unknown.", "evidence_ids": ["jev:decision", "profile:no-consented-cv", "jev:qualification_evidence_status"]},
        }, {"prompt_tokens": 500, "completion_tokens": 100}

    client = DeepSeekClient()
    monkeypatch.setattr(client, "_json_completion", completion)
    explanation, _ = asyncio.run(client.explain(job, prefs, result, None))
    assert explanation.fallback is False
    assert len(explanation.strengths) == 1
    assert "location" in explanation.strengths[0].text
    assert explanation.gaps[0].text.startswith("The candidate's stated seniority preferences")
    assert explanation.gaps[1].evidence[0].id == "profile:no-consented-cv"
    assert client.last_explanation_diagnostic["dropped_optional_claim_count"] == 1


def test_hcm_location_alias_is_supported_but_vietnam_employer_is_not_location():
    job, prefs = _job_and_preferences()
    job["company"] = "VIETNAM Investments Group"
    job["location"] = "Hồ Chí Minh"
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
        preferences=prefs, evaluation={"decision": "strong"},
    )}

    company_claim = "The AI Engineer role at VIETNAM Investments Group has a strong Jev decision."
    company_evidence = resolve_claim_evidence(
        company_claim, ["jev:decision", "job:company"], registry,
    )
    assert {item.id for item in company_evidence} == {"jev:decision", "job:company"}

    location_claim = "The role is in Ho Chi Minh City."
    assert resolve_claim_evidence(location_claim, ["job:location"], registry)[0].text == "Hồ Chí Minh"
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence("The role is in Vietnam.", ["job:company"], registry)


def test_employer_claim_requires_exact_employer_evidence():
    job, prefs = _job_and_preferences()
    job["company"] = "VIETNAM Investments Group"
    registry = {item.id: item for item in build_evidence_registry(
        job["description"], None, title=job["title"], metadata=job,
        preferences=prefs, evaluation={"decision": "strong"},
    )}
    claim = "Jev marked the role at VIETNAM Investments Group as Strong."
    with pytest.raises(ValueError, match="not supported"):
        resolve_claim_evidence(claim, ["jev:decision"], registry)
    resolved = resolve_claim_evidence(claim, ["jev:decision", "job:company"], registry)
    assert {item.id for item in resolved} == {"jev:decision", "job:company"}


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
        jev_result = {"decision": "possible", "raw_jev_decision": "possible", "qualification_evidence_status": "unknown", "recommendation_group": "worth_exploring", "overall_fit": 72, "career_alignment": 80, "qualification_alignment": 50, "confidence": 0.8, "model": settings.jev_model}
        eval_fp = evaluation_fingerprint(stored_job, prefs, None)
        exp_fp = explanation_fingerprint(stored_job, jev_result, None, prefs)
        old_eval_fp = legacy_evaluation_fingerprint(stored_job, prefs, None)
        old_exp_fp = legacy_explanation_fingerprint(stored_job, jev_result, None, prefs)
        stamp = observed.isoformat()
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (eval_fp, json.dumps(jev_result), settings.jev_model, RUBRIC_VERSION, JEV_PROMPT_VERSION, stamp))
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


def test_explanation_policy_upgrade_promotes_only_claims_valid_under_new_evidence_rules(isolated_db):
    observed = datetime.now(timezone.utc)
    job, prefs = _job_and_preferences()
    job["description"] = "Build LLM applications and RAG systems with Python APIs. Require three years of production experience."
    url = "https://jobs.example/jobs/policy-upgrade"
    job_id, _, _ = _persist_job({**job, "job_url": url, "posted_at": None}, {"canonical_url": url, "original_url": url, "source_ids": []}, observed)
    with connect() as conn:
        stored_job = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        evaluation = {
            "decision": "possible", "overall_fit": 72, "career_alignment": 80,
            "qualification_alignment": 50, "qualification_evidence_status": "unknown",
            "recommendation_group": "worth_exploring",
        }
        evaluation_fp = evaluation_fingerprint(stored_job, prefs, None)
        new_exp_fp = explanation_fingerprint(stored_job, evaluation, None, prefs)
        old_exp_fp = "previous-explanation-policy-v6"
        stamp = observed.isoformat()
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (evaluation_fp, json.dumps(evaluation), settings.jev_model, RUBRIC_VERSION, JEV_PROMPT_VERSION, stamp))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, evaluation_fp, stamp))
        registry = {item.id: item for item in build_evidence_registry(
            stored_job["description"], None, title=stored_job["title"], metadata=stored_job,
            preferences=prefs, evaluation=evaluation,
        )}
        duty = next(item for item in registry.values() if item.source == "jd" and "Build LLM" in item.text)
        requirement = next(item for item in registry.values() if item.source == "jd" and "three years" in item.text)
        title = registry["job:title"]
        role_pref = registry["preferences:roles"]
        jev_decision = registry["jev:decision"]
        no_cv = registry["profile:no-consented-cv"]
        good_strength = GroundedClaim(
            text="The responsibilities build LLM applications, aligning with your desired work.",
            evidence=[ResolvedEvidence(**duty.citation_dict()), ResolvedEvidence(**registry["preferences:desired_work"].citation_dict())],
        )
        bad_title_strength = GroundedClaim(
            text="The role title matches your AI Engineer role preference.",
            evidence=[ResolvedEvidence(**title.citation_dict()), ResolvedEvidence(**role_pref.citation_dict())],
        )
        summary = GroundedClaim(text="Jev marked this as Possible.", evidence=[ResolvedEvidence(**jev_decision.citation_dict())])
        gap = GroundedClaim(text="Qualification evidence is unknown without a consented CV.", evidence=[ResolvedEvidence(**no_cv.citation_dict())])
        recommendation = GroundedClaim(text="The posting requires three years of production experience.", evidence=[ResolvedEvidence(**requirement.citation_dict())])
        previous = JobExplanation(summary=summary, strengths=[good_strength, bad_title_strength], gaps=[gap], recommendation=recommendation)
        conn.execute("INSERT INTO explanations(fingerprint,evaluation_fingerprint,result_json,model,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,NULL)", (old_exp_fp, evaluation_fp, previous.model_dump_json(), settings.deepseek_model, "deepseek-explanation-evidence-id-v3-typed-claims", 400, 80, stamp))
        conn.execute("INSERT INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, old_exp_fp, stamp))

        promoted, rejected = _promote_compatible_explanation_cache(
            conn, job_id, stored_job, evaluation, prefs, None, new_exp_fp, evaluation_fp,
        )
        assert (promoted, rejected) == (False, 0)
        assert conn.execute("SELECT fingerprint FROM job_explanations WHERE job_id=?", (job_id,)).fetchone()[0] == old_exp_fp
        conn.execute("UPDATE explanations SET prompt_version=? WHERE fingerprint=?", (EXPLANATION_PROMPT_VERSION, old_exp_fp))
        promoted, rejected = _promote_compatible_explanation_cache(
            conn, job_id, stored_job, evaluation, prefs, None, new_exp_fp, evaluation_fp,
        )
        row = conn.execute("SELECT e.result_json FROM job_explanations je JOIN explanations e ON e.fingerprint=je.fingerprint WHERE je.job_id=?", (job_id,)).fetchone()
        updated = JobExplanation.model_validate(json.loads(row["result_json"]))

    assert promoted is True
    assert rejected == 1
    assert len(updated.strengths) == 1
    assert updated.strengths[0].text == good_strength.text
    assert updated.gaps[0].evidence[0].id == "profile:no-consented-cv"


def test_failed_live_explanation_displays_fallback_then_honors_cooldown(isolated_db, monkeypatch):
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
