from __future__ import annotations

from config import settings
from services.evidence import EVIDENCE_SEGMENTATION_VERSION
from services.identity import FACT_NORMALIZATION_VERSION, legacy_normalize_text, normalize_text, sha256_json

RUBRIC_VERSION = "job-fit-v1"
JEV_PROMPT_VERSION = "jev-fit-v1"
EVALUATION_FINGERPRINT_VERSION = "evaluation-v2"
EXPLANATION_PROMPT_VERSION = "deepseek-explanation-evidence-id-v1"
EXPLANATION_FINGERPRINT_VERSION = "explanation-v4-evidence-id"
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


def legacy_explanation_fingerprint(job: dict, evaluation: dict, cv_text: str | None, preferences: dict) -> str:
    return sha256_json({
        "job_evidence": {
            "title": legacy_normalize_text(job.get("title")),
            "company": legacy_normalize_text(job.get("company")),
            "location": legacy_normalize_text(job.get("location")),
            "employment_type": legacy_normalize_text(job.get("employment_type")),
            "description": legacy_normalize_text(job["description"]),
        },
        "cv_fingerprint": legacy_cv_cache_fingerprint(cv_text),
        "preferences": _legacy_preferences(preferences),
        "evaluation": evaluation,
        "model": settings.deepseek_model,
        "prompt_version": "deepseek-explanation-v2",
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
        "model": settings.jev_model,
        "rubric_version": RUBRIC_VERSION,
        "prompt_version": JEV_PROMPT_VERSION,
        "policy_version": "recommendation-policy-v1",
    })


def explanation_fingerprint(job: dict, evaluation: dict, cv_text: str | None, preferences: dict) -> str:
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
        "preferences": {
            "roles": sorted(normalize_text(x) for x in preferences.get("roles", [])),
            "desired_work": normalize_text(preferences.get("desired_work")),
            "location": sorted(normalize_text(x) for x in preferences.get("location", [])),
            "seniority": sorted(normalize_text(x) for x in preferences.get("seniority", [])),
            "employment_type": sorted(normalize_text(x) for x in preferences.get("employment_type", [])),
        },
        "evaluation": evaluation,
        "model": settings.deepseek_model,
        "prompt_version": EXPLANATION_PROMPT_VERSION,
    })
