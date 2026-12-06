from __future__ import annotations

from config import settings
from services.evidence import EVIDENCE_SEGMENTATION_VERSION
from services.identity import FACT_NORMALIZATION_VERSION, legacy_normalize_text, normalize_text, sha256_json

RUBRIC_VERSION = "jev-five-question-v1"
JEV_PROMPT_VERSION = "jev-application-suitability-v1"
EVALUATION_FINGERPRINT_VERSION = "evaluation-v4-full-cv"
RECOMMENDATION_POLICY_VERSION = "recommendation-policy-v1-direct-jev"
CV_SELECTION_VERSION = "full-consented-cv-v1"
EXPLANATION_PROMPT_VERSION = "deepseek-explanation-v7-personalized-analysis"
EXPLANATION_FINGERPRINT_VERSION = "explanation-v8-personalized-analysis"
PLANNER_PROMPT_VERSION = "search-plan-v1"


def sanitize_cv(text: str) -> str:
    import re

    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email removed]", text)
    text = re.sub(r"(?<!\w)(?:\+?\d[\d .()\-/]{7,}\d)(?!\w)", "[phone removed]", text)
    return text[:30000].strip()


def cv_cache_fingerprint(cv_text: str | None) -> str | None:
    return sha256_json({"version": FACT_NORMALIZATION_VERSION, "text": normalize_text(cv_text)}) if cv_text else None


def legacy_cv_cache_fingerprint(cv_text: str | None) -> str | None:
    return sha256_json(legacy_normalize_text(cv_text)) if cv_text else None


def _legacy_preferences(preferences: dict) -> dict:
    return {
        "roles": sorted(legacy_normalize_text(x) for x in preferences.get("roles", [])),
        "desired_work": legacy_normalize_text(preferences.get("desired_work")),
        "location": sorted(legacy_normalize_text(x) for x in preferences.get("location", [])),
        "seniority": sorted(legacy_normalize_text(x) for x in preferences.get("seniority", [])),
        "employment_type": sorted(legacy_normalize_text(x) for x in preferences.get("employment_type", [])),
    }


def legacy_evaluation_fingerprint(job: dict, preferences: dict, cv_text: str | None) -> str:
    return sha256_json({
        "title": legacy_normalize_text(job["title"]),
        "company": legacy_normalize_text(job["company"]),
        "location": legacy_normalize_text(job.get("location")),
        "employment_type": legacy_normalize_text(job.get("employment_type")),
        "description": legacy_normalize_text(job["description"]),
        "preferences": _legacy_preferences(preferences),
        "cv_fingerprint": legacy_cv_cache_fingerprint(cv_text),
        "model": settings.jev_model,
        "rubric_version": "job-fit-v1",
        "prompt_version": "jev-fit-v1",
        "policy_version": "recommendation-policy-v1",
    })


def normalization_is_legacy_equivalent(job: dict, preferences: dict, cv_text: str | None) -> bool:
    facts = [job.get(key) for key in ("title", "company", "location", "employment_type", "description")]
    facts += list(preferences.get("roles", [])) + [preferences.get("desired_work")]
    facts += list(preferences.get("location", [])) + list(preferences.get("seniority", [])) + list(preferences.get("employment_type", []))
    if cv_text:
        facts.append(cv_text)
    return all(legacy_normalize_text(value) == normalize_text(value) for value in facts)


def invalidate_cv_cache(conn, previous_cv_text: str | None) -> None:
    fingerprint = cv_cache_fingerprint(previous_cv_text)
    legacy_fingerprint = legacy_cv_cache_fingerprint(previous_cv_text)
    fingerprints = {value for value in (fingerprint, legacy_fingerprint) if value}
    if not fingerprints:
        return
    placeholders = ",".join("?" for _ in fingerprints)
    values = tuple(fingerprints)
    conn.execute(f"DELETE FROM job_explanations WHERE fingerprint IN (SELECT fingerprint FROM explanations WHERE cv_fingerprint IN ({placeholders}))", values)
    conn.execute(f"DELETE FROM explanations WHERE cv_fingerprint IN ({placeholders})", values)
    conn.execute(f"DELETE FROM job_evaluations WHERE fingerprint IN (SELECT fingerprint FROM evaluations WHERE cv_fingerprint IN ({placeholders}))", values)
    conn.execute(f"DELETE FROM evaluations WHERE cv_fingerprint IN ({placeholders})", values)


def evaluation_fingerprint(job: dict, preferences: dict, cv_text: str | None) -> str:
    selected_cv = select_cv_evidence(cv_text, job, preferences)
    return sha256_json({
        "fingerprint_version": EVALUATION_FINGERPRINT_VERSION,
        "normalization_version": FACT_NORMALIZATION_VERSION,
        "title": normalize_text(job["title"]),
        "company": normalize_text(job["company"]),
        "location": normalize_text(job.get("location")),
        "employment_type": normalize_text(job.get("employment_type")),
        "description": normalize_text(job["description"]),
        "preferences": {
            "roles": sorted(normalize_text(x) for x in preferences.get("roles", [])),
            "desired_work": normalize_text(preferences.get("desired_work")),
            "location": sorted(normalize_text(x) for x in preferences.get("location", [])),
            "seniority": sorted(normalize_text(x) for x in preferences.get("seniority", [])),
            "employment_type": sorted(normalize_text(x) for x in preferences.get("employment_type", [])),
        },
        "cv_fingerprint": cv_cache_fingerprint(cv_text),
        "selected_cv_evidence": normalize_text(selected_cv),
        "cv_evidence_selection_version": CV_SELECTION_VERSION,
        "model": settings.jev_model,
        "rubric_version": RUBRIC_VERSION,
        "prompt_version": JEV_PROMPT_VERSION,
    })


def explanation_fingerprint(job: dict, evaluation: dict, cv_text: str | None, preferences: dict) -> str:
    selected_cv = select_cv_evidence(cv_text, job, preferences)
    explanation_eval = {
        "decision": evaluation.get("decision"),
        "raw_jev_decision": evaluation.get("raw_jev_decision", evaluation.get("decision")),
        **{
            key: evaluation.get(key) for key in (
                "overall_fit", "career_alignment", "qualification_alignment",
                "qualification_evidence_status", "confidence",
            ) if key in evaluation
        },
    }
    return sha256_json({
        "fingerprint_version": EXPLANATION_FINGERPRINT_VERSION,
        "evidence_segmentation_version": EVIDENCE_SEGMENTATION_VERSION,
        "normalization_version": FACT_NORMALIZATION_VERSION,
        "job_evidence": {
            "title": normalize_text(job.get("title")),
            "company": normalize_text(job.get("company")),
            "location": normalize_text(job.get("location")),
            "employment_type": normalize_text(job.get("employment_type")),
            "description": normalize_text(job["description"]),
        },
        "cv_fingerprint": cv_cache_fingerprint(cv_text),
        "selected_cv_evidence": normalize_text(selected_cv),
        "cv_evidence_selection_version": CV_SELECTION_VERSION,
        "preferences": {
            "roles": sorted(normalize_text(x) for x in preferences.get("roles", [])),
            "desired_work": normalize_text(preferences.get("desired_work")),
            "location": sorted(normalize_text(x) for x in preferences.get("location", [])),
            "seniority": sorted(normalize_text(x) for x in preferences.get("seniority", [])),
            "employment_type": sorted(normalize_text(x) for x in preferences.get("employment_type", [])),
        },
        "evaluation": explanation_eval,
        "model": settings.deepseek_model,
        "prompt_version": EXPLANATION_PROMPT_VERSION,
    })


def select_cv_evidence(cv_text: str | None, job: dict, preferences: dict, *, max_characters: int = 6000) -> str | None:
    """Supply the complete sanitized CV, truncating only unusually long input."""
    if not cv_text:
        return None
    text = sanitize_cv(cv_text)
    if len(text) <= max_characters:
        return text
    return text[:max_characters].rsplit("\n", 1)[0].strip()


def recommendation_group(result: dict, job: dict, preferences: dict) -> dict:
    """Map Jev's application choice directly; preserve historical records."""
    choice = result.get("application_recommendation")
    if not choice:
        # Historical evaluations remain readable but the new prompt fingerprint
        # prevents them from being silently treated as current.
        choice = {"strong": "apply", "possible": "consider", "not_relevant": "skip", "insufficient_evidence": "needs_review", "needs_review": "needs_review"}.get(result.get("decision"), "needs_review")
    seniority = result.get("seniority_alignment")
    result["recommendation_policy_version"] = RECOMMENDATION_POLICY_VERSION
    if seniority == "mismatch" and choice in {"apply", "consider"}:
        choice = "skip"
    group = {"apply": "priority", "consider": "worth_exploring", "needs_review": "needs_review", "skip": "not_relevant"}.get(choice, "needs_review")
    result["application_recommendation"] = choice
    result["recommendation_group"] = group
    return result


def _hard_constraint_conflict(job: dict, preferences: dict) -> bool:
    import re
    import unicodedata

    def normalized(value: str) -> str:
        value = unicodedata.normalize("NFKD", value.casefold().replace("đ", "d"))
        value = "".join(char for char in value if not unicodedata.combining(char))
        value = value.replace("hcmc", "ho chi minh").replace("ho chi minh city", "ho chi minh")
        return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())

    location = str(job.get("location") or "")
    wanted_locations = [normalized(str(value)) for value in preferences.get("location", []) if str(value).strip()]
    if location and wanted_locations and not any(value in normalized(location) or normalized(location) in value for value in wanted_locations):
        if not any(term in location.casefold() for term in ("remote", "anywhere", "multiple locations")):
            return True
    employment = normalized(str(job.get("employment_type") or ""))
    wanted_types = [normalized(str(value)) for value in preferences.get("employment_type", []) if str(value).strip()]
    if employment and wanted_types and not any(value in employment or employment in value for value in wanted_types):
        return True
    text = str(job.get("title") or "")
    seniority = None
    if re.search(r"\b(intern|internship|fresher|fresh graduate|new graduate|entry[- ]level|junior)\b", text, re.I):
        seniority = "early"
    elif re.search(r"\b(principal|director|lead|senior|staff engineer)\b", text, re.I):
        seniority = "senior"
    wanted = set()
    for value in preferences.get("seniority", []):
        if re.search(r"\b(intern|internship|fresher|fresh graduate|new graduate|entry[- ]level|junior)\b", str(value), re.I):
            wanted.add("early")
        elif re.search(r"\b(principal|director|lead|senior|staff)\b", str(value), re.I):
            wanted.add("senior")
        elif re.search(r"\b(mid[- ]level|intermediate)\b", str(value), re.I):
            wanted.add("mid")
    return bool(seniority and wanted and seniority not in wanted)
