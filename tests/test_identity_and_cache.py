from datetime import date, datetime, timezone

from db import connect
from services.identity import (
    canonicalize_url,
    content_fingerprint,
    extract_posted_date,
    external_identity,
    relative_freshness,
)
from services.matching import cv_cache_fingerprint, evaluation_fingerprint, explanation_fingerprint, invalidate_cv_cache, sanitize_cv
from services.discovery import build_refinement_query
from models import PlanGroup, SearchPlan
from services.sync import _persist_job


def test_canonical_url_removes_tracking_and_keeps_job_id():
    url = "https://Example.com/jobs/123?utm_source=mail&jobId=123&fbclid=abc#apply"
    assert canonicalize_url(url) == "https://example.com/jobs/123?jobId=123"


def test_publication_date_uses_current_employer_date_not_similar_job_date():
    text = """Job title
Employer posted1 month ago
Responsibilities and requirements
Similar jobs
Employer posted 3 days ago"""

    result = extract_posted_date(text, datetime(2026, 12, 4, tzinfo=timezone.utc))

    assert result == {
        "posted_at": date(2026, 11, 4),
        "posted_at_raw": "1 month ago",
        "posted_at_source": "visible_text",
        "posted_at_confidence": "medium",
    }


def test_missing_or_unlabeled_dates_remain_unknown():
    result = extract_posted_date(
        "Job title\nLast updated 2026-12-03\nSimilar jobs\nPosted 2 days ago",
        datetime(2026, 12, 4, tzinfo=timezone.utc),
    )
    assert result["posted_at"] is None
    assert relative_freshness(None, datetime(2026, 12, 4, tzinfo=timezone.utc)) == "unknown_publication_date"


def test_recent_window_does_not_treat_historical_posting_as_new():
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    assert relative_freshness(date(2026, 11, 4), observed, 30) == "recently_posted"
    assert relative_freshness(date(2026, 11, 3), observed, 30) == "older_posting"


def test_smartrecruiters_requisition_identity_ignores_optional_slug():
    first = external_identity("https://jobs.smartrecruiters.com/BoschGroup/744000129654279")
    second = external_identity("https://jobs.smartrecruiters.com/BoschGroup/744000129654279--so-intern-software-engineer")
    assert first == second == ("smartrecruiters.com:boschgroup", "744000129654279")


def test_refinement_query_is_constructed_with_the_watched_domain():
    source = {"name": "Bosch careers", "url": "https://jobs.smartrecruiters.com/BoschGroup", "source_type": "company"}
    preferences = {"roles": ["AI Engineer"], "location": ["Ho Chi Minh City"], "seniority": ["Intern"]}
    plan = SearchPlan(
        role_groups=[PlanGroup(name="Core", keywords=["AI Engineer"]), PlanGroup(name="Adjacent", keywords=["Backend Engineer"])],
        location_aliases=["Ho Chi Minh City", "HCMC"], seniority_aliases=["Intern", "Junior"],
    )

    query, include_domains = build_refinement_query(source, preferences, "LLM Engineer Intern", plan)

    assert '"LLM Engineer Intern"' in query
    assert '"Bosch" jobs careers jobs.smartrecruiters.com' in query
    assert include_domains == ["jobs.smartrecruiters.com"]
    assert "external.example" not in query


def test_evaluation_fingerprint_ignores_url_and_posting_observation_fields():
    job = {"title": "AI Engineer", "company": "Example", "location": "HCMC", "employment_type": "Internship", "description": "Build LLM services", "job_url": "https://one.example/1", "posted_at": "2026-12-01", "first_seen_at": "first"}
    preferences = {"roles": ["AI Engineer"], "desired_work": "Build LLM apps", "location": ["HCMC"], "seniority": ["Intern"], "employment_type": ["Internship"]}
    original = evaluation_fingerprint(job, preferences, None)
    changed_observation = dict(job, job_url="https://two.example/2", posted_at="2026-11-01", first_seen_at="later")

    assert evaluation_fingerprint(changed_observation, preferences, None) == original
    assert evaluation_fingerprint(dict(job, description="Build unrelated services"), preferences, None) != original
    assert evaluation_fingerprint(job, dict(preferences, desired_work="Build databases"), None) != original
    assert evaluation_fingerprint(job, preferences, "Sanitized CV evidence") != original


def test_explanation_fingerprint_includes_preferences_and_evaluation():
    job = {"title": "AI Engineer", "company": "Example", "location": "HCMC", "employment_type": "Internship", "description": "Build LLM services"}
    evaluation = {"decision": "possible", "overall_fit": 70}
    preferences = {"roles": ["AI Engineer"], "desired_work": "Build LLM apps", "location": ["HCMC"], "seniority": ["Intern"], "employment_type": ["Internship"]}
    original = explanation_fingerprint(job, evaluation, None, preferences)

    assert explanation_fingerprint(job, evaluation, None, dict(preferences, desired_work="Build APIs")) != original
    assert explanation_fingerprint(job, dict(evaluation, overall_fit=71), None, preferences) != original


def test_content_fingerprint_covers_all_vacancy_facts():
    original = content_fingerprint("AI Engineer", "Example", "HCMC", "Internship", "Build LLM APIs")
    assert content_fingerprint("AI Engineer", "Example", "HCMC", "Internship", "Build LLM APIs") == original
    assert content_fingerprint("AI Engineer", "Example", "HCMC", "Internship", "Build APIs") != original
    assert content_fingerprint("AI Engineer", "Example", "HCMC", "Full-time", "Build LLM APIs") != original


def test_cv_sanitization_removes_contact_details():
    sanitized = sanitize_cv("Email me at candidate@example.com or +84 912 345 678 about Python and RAG.")
    assert "candidate@example.com" not in sanitized
    assert "912 345 678" not in sanitized
    assert "Python and RAG" in sanitized


def test_cv_replacement_purges_only_assessments_derived_from_previous_cv(isolated_db):
    cv = "Python and RAG candidate evidence"
    unrelated_cv = "Backend and SQL candidate evidence"
    cv_fp = cv_cache_fingerprint(cv)
    unrelated_fp = cv_cache_fingerprint(unrelated_cv)
    timestamp = "2026-12-04T00:00:00+00:00"
    with connect() as conn:
        for suffix in ("cv", "other"):
            conn.execute(
                "INSERT INTO jobs(id,title,company,description,job_url,content_fingerprint,first_seen_at,last_seen_at,last_verified_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (suffix, "Engineer", "Example", "Verified job description", f"https://jobs.example/{suffix}", suffix, timestamp, timestamp, timestamp),
            )
        for suffix, fingerprint in (("cv", cv_fp), ("other", unrelated_fp)):
            evaluation_key = f"evaluation-{suffix}"
            explanation_key = f"explanation-{suffix}"
            conn.execute(
                "INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?)",
                (evaluation_key, "{}", "jev-latest", "job-fit-v1", "jev-fit-v1", timestamp, fingerprint),
            )
            conn.execute(
                "INSERT INTO explanations(fingerprint,evaluation_fingerprint,result_json,model,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?)",
                (explanation_key, evaluation_key, "{}", "deepseek-flash", "explanation-v2", timestamp, fingerprint),
            )
            conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (suffix, evaluation_key, timestamp))
            conn.execute("INSERT INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (suffix, explanation_key, timestamp))

        invalidate_cv_cache(conn, cv)

        assert conn.execute("SELECT count(*) FROM evaluations").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM explanations").fetchone()[0] == 1
        assert conn.execute("SELECT job_id FROM job_evaluations").fetchone()[0] == "other"
        assert conn.execute("SELECT job_id FROM job_explanations").fetchone()[0] == "other"


def test_distinct_urls_with_same_description_remain_distinct(isolated_db):
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    shared = {
        "title": "Backend Engineer Intern",
        "company": "Example Company",
        "location": "HCMC",
        "employment_type": "Internship",
        "description": "Build API services and maintain tests. " * 40,
        "posted_at": None,
        "posted_at_raw": None,
        "posted_at_source": None,
        "posted_at_confidence": None,
        "apply_url": None,
    }
    first = {"canonical_url": "https://jobs.example/1", "original_url": "https://jobs.example/1", "source_ids": []}
    second = {"canonical_url": "https://jobs.example/2", "original_url": "https://jobs.example/2", "source_ids": []}

    first_id, _, first_new = _persist_job(dict(shared, job_url=first["original_url"]), first, observed)
    second_id, _, second_new = _persist_job(dict(shared, job_url=second["original_url"]), second, observed)

    assert first_new and second_new
    assert first_id != second_id


def test_known_tracking_variant_reuses_vacancy_identity(isolated_db):
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    details = {
        "title": "AI Engineer Intern",
        "company": "Example Company",
        "location": None,
        "employment_type": "Internship",
        "description": "Build AI tools and APIs. " * 40,
        "posted_at": None,
        "posted_at_raw": None,
        "posted_at_source": None,
        "posted_at_confidence": None,
        "job_url": "https://jobs.example/123",
        "apply_url": None,
    }
    first = {"canonical_url": "https://jobs.example/123", "original_url": "https://jobs.example/123?utm_source=mail", "source_ids": []}
    second = {"canonical_url": "https://jobs.example/123", "original_url": "https://jobs.example/123", "source_ids": []}
    first_id, _, first_new = _persist_job(details, first, observed)
    second_id, classification, second_new = _persist_job(details, second, observed)

    assert first_new
    assert not second_new
    assert second_id == first_id
    assert classification == "already_known"


def test_same_requisition_with_different_slug_reconciles_before_evaluation(isolated_db):
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    shared = {
        "title": "Intern Software Engineer",
        "company": "Bosch",
        "location": "HCMC",
        "employment_type": "Internship",
        "description": "Build software and API features. " * 40,
        "posted_at": None,
        "posted_at_raw": None,
        "posted_at_source": None,
        "posted_at_confidence": None,
        "external_namespace": "smartrecruiters.com:boschgroup",
        "external_id": "744000129654279",
    }
    urls = [
        "https://jobs.smartrecruiters.com/BoschGroup/744000129654279",
        "https://jobs.smartrecruiters.com/BoschGroup/744000129654279--so-intern-software-engineer",
    ]
    ids = []
    results = []
    for url in urls:
        candidate = {"canonical_url": url, "original_url": url, "source_ids": []}
        job_id, classification, is_new = _persist_job(dict(shared, job_url=url), candidate, observed)
        ids.append(job_id)
        results.append((classification, is_new))

    assert ids[0] == ids[1]
    assert results == [("newly_discovered", True), ("duplicate_reconciled", False)]
