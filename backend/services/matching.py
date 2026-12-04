from __future__ import annotations

from config import settings
from services.identity import normalize_text, sha256_json

RUBRIC_VERSION = "job-fit-v1"
JEV_PROMPT_VERSION = "jev-fit-v1"
EXPLANATION_PROMPT_VERSION = "deepseek-explanation-v2"
PLANNER_PROMPT_VERSION = "search-plan-v1"


def sanitize_cv(text: str) -> str:
    import re

    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email removed]", text)
    text = re.sub(r"(?<!\w)(?:\+?\d[\d .()\-/]{7,}\d)(?!\w)", "[phone removed]", text)
    return text[:30000].strip()


def cv_cache_fingerprint(cv_text: str | None) -> str | None:
    return sha256_json(normalize_text(cv_text)) if cv_text else None


def invalidate_cv_cache(conn, previous_cv_text: str | None) -> None:
    fingerprint = cv_cache_fingerprint(previous_cv_text)
    if not fingerprint:
        return
    conn.execute("DELETE FROM job_explanations WHERE fingerprint IN (SELECT fingerprint FROM explanations WHERE cv_fingerprint=?)", (fingerprint,))
    conn.execute("DELETE FROM explanations WHERE cv_fingerprint=?", (fingerprint,))
    conn.execute("DELETE FROM job_evaluations WHERE fingerprint IN (SELECT fingerprint FROM evaluations WHERE cv_fingerprint=?)", (fingerprint,))
    conn.execute("DELETE FROM evaluations WHERE cv_fingerprint=?", (fingerprint,))


def evaluation_fingerprint(job: dict, preferences: dict, cv_text: str | None) -> str:
    return sha256_json({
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
