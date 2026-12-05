from __future__ import annotations

from config import settings
from services.evidence import EVIDENCE_SEGMENTATION_VERSION
from services.identity import FACT_NORMALIZATION_VERSION, legacy_normalize_text, normalize_text, sha256_json

RUBRIC_VERSION = "job-fit-v2-career-qualification-split"
JEV_PROMPT_VERSION = "jev-fit-v2-career-qualification-evidence"
EVALUATION_FINGERPRINT_VERSION = "evaluation-v3-cv-selection-v1"
RECOMMENDATION_POLICY_VERSION = "recommendation-policy-v4-bench-calibrated-career-first"
CV_SELECTION_VERSION = "cv-evidence-selection-v1"
EXPLANATION_PROMPT_VERSION = "deepseek-explanation-evidence-id-v3-typed-claims"
EXPLANATION_FINGERPRINT_VERSION = "explanation-v7-career-duty-claims"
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
    """Select job-relevant sentences from sanitized CV text without head truncation."""
    if not cv_text:
        return None
    import re

    text = sanitize_cv(cv_text)
    sentences = [" ".join(part.split()) for part in re.split(r"(?<=[.!?;])\s+|\n+", text) if part.strip()]
    if not sentences:
        return text[:max_characters]
    interest = " ".join([
        str(job.get("title") or ""), str(job.get("description") or "")[:12000],
        " ".join(str(x) for x in preferences.get("roles", [])), str(preferences.get("desired_work") or ""),
    ])
    tokens = {word for word in re.findall(r"[a-z0-9+#.]+", interest.casefold()) if len(word) > 2}
    headings = re.compile(r"\b(experience|project|education|skills|certification|publication|internship|employment|technical|research)\b", re.I)
    numeric_evidence = re.compile(r"\b\d+\+?\s*(?:years?|months?|%|projects?)\b", re.I)
    ranked = []
    for index, sentence in enumerate(sentences):
        words = {word for word in re.findall(r"[a-z0-9+#.]+", sentence.casefold()) if len(word) > 2}
        priority = len(tokens & words) * 2 + int(bool(headings.search(sentence))) * 2 + int(bool(numeric_evidence.search(sentence)))
        ranked.append((priority, index, sentence))
    selected: list[tuple[int, str]] = []
    used = 0
    for priority, index, sentence in sorted(ranked, key=lambda item: (-item[0], item[1])):
        if used + len(sentence) + 1 <= max_characters:
            selected.append((index, sentence))
            used += len(sentence) + 1
    selected.sort()
    return "\n".join(sentence for _, sentence in selected) if selected else text[:max_characters]


def recommendation_group(result: dict, job: dict, preferences: dict) -> dict:
    """Apply the labeled-sample career-first bands without changing Jev's raw Choice.

    In the 29-pair calibration sample, responsibility-relevant backend/API work
    scored 49 while generic adjacent product/DevOps work scored 36–40. Keep the
    one-point-below-midpoint relevant case in Worth exploring (45+), and retain
    adjacent Possible cases from 30. These are product display bands, not hiring
    odds; Jev's raw Choice and all scores remain available unchanged.
    """
    career = int(result.get("career_alignment") or 0)
    qualification = int(result.get("qualification_alignment") or 0)
    decision = result.get("decision")
    evidence = result.get("qualification_evidence_status", "unknown")
    conflict = _hard_constraint_conflict(job, preferences)
    result["raw_jev_decision"] = decision
    result["hard_constraint_status"] = "conflict" if conflict else "none"
    result["recommendation_policy_version"] = RECOMMENDATION_POLICY_VERSION
    if conflict or decision == "not_relevant":
        group = "not_relevant"
    elif decision == "insufficient_evidence" and evidence in {"unknown", "mixed"} and career >= 45:
        # Qualification uncertainty should not hide a job whose responsibilities
        # already show meaningful career relevance. Keep Jev's raw Choice visible.
        group = "worth_exploring"
    elif decision in {"needs_review", "insufficient_evidence"}:
        group = "needs_review"
    elif decision == "strong" and career >= 75 and evidence == "confirmed" and qualification >= 50:
        group = "priority"
    elif decision in {"strong", "possible"} and career >= 45:
        # Qualification gaps remain visible in the detail view and do not lower
        # the career-relevance group. Only confirmed qualifications can become
        # Priority; uncertain or explicit gaps stay Worth exploring.
        group = "worth_exploring"
    elif decision in {"strong", "possible"} and career >= 30:
        group = "adjacent"
    else:
        group = "not_relevant"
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
