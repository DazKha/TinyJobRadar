import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from db import connect
from services.identity import (
    canonicalize_url,
    content_fingerprint,
    extract_posted_date,
    external_identity,
    relative_freshness,
)
from services.matching import JEV_PROMPT_VERSION, RUBRIC_VERSION, cv_cache_fingerprint, evaluation_fingerprint, explanation_fingerprint, invalidate_cv_cache, sanitize_cv
from services.matching import legacy_evaluation_fingerprint
from services.discovery import _individual_job_url, _matches_company_source, build_queries, build_refinement_query, discover
from models import PlanGroup, SearchPlan
from services.sync import _evaluate_and_explain, _extract_job, _partition_candidate_queue, _persist_job, _reuse_fresh_structured_identity, _select_candidate_budget, _promote_compatible_legacy_evaluation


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

    assert result["posted_at"] == date(2026, 11, 4)
    assert result["posted_at_raw"] == "1 month ago"
    assert result["posted_at_source"] == "visible_text_relative"
    assert result["posted_at_confidence"] == "medium"
    assert result["posted_at_observed_at"] == "2026-12-04T00:00:00+00:00"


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


def test_canonical_url_preserves_www_host_identity():
    assert canonicalize_url("https://www.example.com/jobs/1") != canonicalize_url("https://example.com/jobs/1")
    assert canonicalize_url("https://www.example.com/jobs/1?utm_source=x") == "https://www.example.com/jobs/1"


def test_structured_external_identity_is_employer_and_host_scoped():
    one = external_identity("https://jobs.example/jobs/a", "REQ-123", "Requisition", "Example Ltd")
    same = external_identity("https://jobs.example/careers/b", "REQ-123", "Requisition", "Example Ltd")
    other_company = external_identity("https://jobs.example/jobs/c", "REQ-123", "Requisition", "Other Ltd")
    other_host = external_identity("https://careers.example/jobs/d", "REQ-123", "Requisition", "Example Ltd")
    assert one == same
    assert one != other_company
    assert one != other_host


def test_content_normalization_preserves_requirements_punctuation_and_negation():
    base = ("Engineer", "Example", "HCMC", "Full-time")
    assert content_fingerprint(*base, "Requires 1-3 years, C++, and must have SQL.") != content_fingerprint(*base, "Requires 13 years, C+, and must not have SQL.")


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


def test_jobposting_jsonld_and_tinyfetch_page_date_are_kept_separate():
    html = '''<html lang="en"><head><script type="application/ld+json">{
      "@context":"https://schema.org","@type":"JobPosting","title":"AI Engineer Intern",
      "url":"https://jobs.example/jobs/1","datePosted":"2026-12-02"
    }</script></head><body><h1>AI Engineer Intern</h1><p>Posted December 2, 2026</p></body></html>'''
    result = extract_posted_date(
        html, datetime(2026, 12, 4, tzinfo=timezone.utc), page_url="https://jobs.example/jobs/1",
        page_title="AI Engineer Intern", page_published_date="2026-12-03",
    )

    assert result["posted_at"] == date(2026, 12, 2)
    assert result["posted_at_source"] == "schema_jobposting"
    assert result["page_metadata_published_date"] == "2026-12-03"
    assert result["page_metadata_date_relation"] == "page_date_differs_from_vacancy_date"
    assert not result["publication_conflict"]


def test_unrelated_jsonld_and_nonmatching_jobposting_date_are_ignored():
    html = '''<html><head>
      <script type="application/ld+json">{"@type":"Organization","datePosted":"2026-12-01"}</script>
      <script type="application/ld+json">{"@type":"JobPosting","title":"Other Job","datePosted":"2026-12-02"}</script>
    </head><body><h1>AI Engineer Intern</h1></body></html>'''
    result = extract_posted_date(html, datetime(2026, 12, 4, tzinfo=timezone.utc), page_url="https://jobs.example/1", page_title="AI Engineer Intern")
    assert result["posted_at"] is None
    assert result["date_evidence"] == []

    same_title_wrong_url = '''<html><head><script type="application/ld+json">{"@type":"JobPosting","title":"AI Engineer Intern","url":"https://jobs.example/other","datePosted":"2026-12-02"}</script></head><body><h1>AI Engineer Intern</h1></body></html>'''
    wrong_url = extract_posted_date(same_title_wrong_url, datetime(2026, 12, 4, tzinfo=timezone.utc), page_url="https://jobs.example/1", page_title="AI Engineer Intern")
    assert wrong_url["posted_at"] is None


def test_conflicting_and_future_vacancy_dates_remain_unknown():
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    conflicting = '''<html><head><script type="application/ld+json">{"@type":"JobPosting","title":"AI Engineer","url":"https://jobs.example/1","datePosted":"2026-12-02"}</script></head><body><h1>AI Engineer</h1><p>Posted December 3, 2026</p></body></html>'''
    conflict = extract_posted_date(conflicting, observed, page_url="https://jobs.example/1", page_title="AI Engineer")
    assert conflict["posted_at"] is None
    assert conflict["publication_conflict"]

    future = '''<html><head><script type="application/ld+json">{"@type":"JobPosting","title":"AI Engineer","url":"https://jobs.example/1","datePosted":"2026-12-05"}</script></head><body><h1>AI Engineer</h1></body></html>'''
    future_result = extract_posted_date(future, observed, page_url="https://jobs.example/1", page_title="AI Engineer")
    assert future_result["posted_at"] is None
    assert future_result["future_publication_evidence"]
    assert relative_freshness(date(2026, 12, 5), observed) == "unknown_publication_date"


def test_vietnamese_publication_labels_and_relative_date_anchor():
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    absolute = extract_posted_date('<html lang="vi"><body><h1>Kỹ sư AI</h1><p>Ngày đăng tuyển: 04/12/2026</p></body></html>', observed)
    relative = extract_posted_date('<html lang="vi"><body><h1>Kỹ sư AI</h1><p>Đăng 3 ngày trước</p></body></html>', observed)
    assert absolute["posted_at"] == date(2026, 12, 4)
    assert relative["posted_at"] == date(2026, 12, 1)
    assert relative["posted_at_observed_at"] == observed.isoformat()


def test_relative_publication_dates_use_vietnam_timezone_and_calendar_months():
    near_local_midnight = datetime(2026, 12, 4, 20, tzinfo=timezone.utc)
    today = extract_posted_date("<html><body><p>Posted today</p></body></html>", near_local_midnight)
    assert today["posted_at"] == date(2026, 12, 5)
    assert relative_freshness(date(2026, 12, 5), near_local_midnight) == "recently_posted"

    month_end = datetime(2026, 3, 31, 2, tzinfo=timezone.utc)
    one_month = extract_posted_date("<html><body><p>Posted 1 month ago</p></body></html>", month_end)
    assert one_month["posted_at"] == date(2026, 2, 28)
    assert one_month["posted_at_observed_at"] == month_end.isoformat()


def test_tinyfetch_page_published_date_alone_never_becomes_job_date():
    result = extract_posted_date("<html><body><h1>AI Engineer</h1></body></html>", datetime(2026, 12, 4, tzinfo=timezone.utc), page_published_date="2026-12-03")
    assert result["posted_at"] is None
    assert result["page_metadata_published_date"] == "2026-12-03"
    assert result["page_metadata_date_relation"] == "unconfirmed_page_metadata"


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


def test_historical_resurfacing_with_new_url_preserves_old_publication_date(isolated_db):
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    shared = {
        "title": "AI Engineer Intern", "company": "Example", "location": "HCMC",
        "employment_type": "Internship", "description": "Build AI services. " * 40,
        "posted_at": date(2026, 9, 4), "posted_at_raw": "2026-09-04",
        "posted_at_source": "schema_jobposting", "posted_at_confidence": "high",
        "external_namespace": "structured-v2:jobs.example:example:jobposting", "external_id": "REQ-44",
        "job_url": "https://jobs.example/jobs/old",
    }
    first = {"canonical_url": shared["job_url"], "original_url": shared["job_url"], "source_ids": []}
    job_id, _, is_new = _persist_job(shared, first, observed)
    resurfaced_url = "https://jobs.example/careers/new-slug"
    candidate = {"canonical_url": resurfaced_url, "original_url": resurfaced_url, "source_ids": []}
    details = dict(shared, job_url=resurfaced_url, posted_at=None, posted_at_raw=None, posted_at_source=None, posted_at_confidence=None)

    same_id, classification, resurfaced_is_new = _persist_job(details, candidate, observed)

    assert is_new and not resurfaced_is_new
    assert same_id == job_id
    assert classification == "duplicate_reconciled"
    with connect() as conn:
        assert conn.execute("SELECT posted_at FROM jobs WHERE id=?", (job_id,)).fetchone()[0] == "2026-09-04"


def test_fresh_employer_scoped_posting_id_reuses_job_under_new_url(isolated_db):
    observed = datetime.now(timezone.utc)
    with connect() as conn:
        conn.execute("INSERT INTO sources(id,name,url,source_type,enabled,health,created_at,updated_at) VALUES('bosch','Bosch','https://jobs.smartrecruiters.com/BoschGroup','company',1,'success',?,?)", (observed.isoformat(), observed.isoformat()))
    original_url = "https://jobs.smartrecruiters.com/BoschGroup/REQ-44"
    original = {
        "title": "AI Engineer Intern", "company": "Bosch Group", "location": "Ho Chi Minh",
        "employment_type": "Internship", "description": "Build AI APIs and evaluate LLM systems. " * 20,
        "posted_at": observed.date(), "posted_at_raw": observed.isoformat(),
        "posted_at_source": "smartrecruiters_released_date", "posted_at_confidence": "high",
        "external_namespace": "smartrecruiters.com:boschgroup", "external_id": "REQ-44", "job_url": original_url,
    }
    job_id, _, is_new = _persist_job(original, {"canonical_url": original_url, "original_url": original_url, "source_ids": ["bosch"]}, observed)
    resurfaced_url = "https://jobs.smartrecruiters.com/BoschGroup/REQ-44-ai-engineer-intern"
    candidate = {"canonical_url": resurfaced_url, "original_url": resurfaced_url, "source_ids": ["bosch"],
        "title": "AI Engineer Intern",
        "smartrecruiters": {"company": "BoschGroup", "id": "REQ-44", "releasedDate": observed.isoformat(),
            "location": "Ho Chi Minh, Vietnam", "employment_type": "Full-time"}}

    reused = _reuse_fresh_structured_identity(candidate, observed + timedelta(hours=1))

    assert is_new and reused == job_id
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1
        assert conn.execute("SELECT job_id FROM job_aliases WHERE url=?", (resurfaced_url,)).fetchone()[0] == job_id


def test_stale_employer_scoped_posting_id_is_revalidated(isolated_db):
    observed = datetime.now(timezone.utc) - timedelta(days=4)
    original_url = "https://jobs.smartrecruiters.com/BoschGroup/REQ-OLD"
    details = {"title": "Backend Engineer", "company": "Bosch Group", "location": "HCMC",
        "employment_type": "Full-time", "description": "Build reliable APIs. " * 25,
        "posted_at": None, "external_namespace": "smartrecruiters.com:boschgroup", "external_id": "REQ-OLD",
        "job_url": original_url}
    _persist_job(details, {"canonical_url": original_url, "original_url": original_url, "source_ids": []}, observed)
    candidate = {"canonical_url": original_url + "-new-slug", "original_url": original_url + "-new-slug", "source_ids": [],
        "smartrecruiters": {"company": "BoschGroup", "id": "REQ-OLD"}}

    assert _reuse_fresh_structured_identity(candidate, datetime.now(timezone.utc)) is None


def test_changed_smartrecruiters_release_date_forces_detail_revalidation(isolated_db):
    observed = datetime.now(timezone.utc)
    original_url = "https://jobs.smartrecruiters.com/BoschGroup/REQ-REPOST"
    details = {"title":"AI Engineer Intern","company":"Bosch Group","location":"Ho Chi Minh, Vietnam",
        "employment_type":"Internship","description":"Build AI services and backend APIs. "*25,
        "posted_at":observed.date(),"posted_at_raw":observed.isoformat(),
        "external_namespace":"smartrecruiters.com:boschgroup","external_id":"REQ-REPOST","job_url":original_url}
    _persist_job(details,{"canonical_url":original_url,"original_url":original_url,"source_ids":[]},observed)
    candidate={"canonical_url":original_url+"-repost","original_url":original_url+"-repost","source_ids":[],"title":"AI Engineer Intern",
        "smartrecruiters":{"company":"BoschGroup","id":"REQ-REPOST","releasedDate":(observed+timedelta(days=1)).isoformat(),
            "location":"Ho Chi Minh, Vietnam","employment_type":"Full-time"}}

    assert _reuse_fresh_structured_identity(candidate,observed+timedelta(minutes=1)) is None


def test_failed_deepseek_explanation_respects_persisted_retry_cooldown(isolated_db, monkeypatch):
    observed = datetime.now(timezone.utc)
    url = "https://jobs.example/jobs/explanation"
    job_id, _, _ = _persist_job({"title":"AI Engineer", "company":"Example", "location":"HCMC",
        "employment_type":"Full-time", "description":"Build AI APIs and backend services. " * 30,
        "posted_at":None, "job_url":url}, {"canonical_url":url,"original_url":url,"source_ids":[]}, observed)
    preferences={"roles":["AI Engineer"],"desired_work":"Build LLM systems","location":["HCMC"],
        "seniority":["Junior"],"employment_type":["Full-time"]}
    with connect() as conn:
        job=dict(conn.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone())
        evaluation={"decision":"strong","raw_jev_decision":"strong","overall_fit":85,"career_alignment":80,"qualification_alignment":50,"qualification_evidence_status":"unknown","recommendation_group":"worth_exploring","model":"jev-latest"}
        eval_fp=evaluation_fingerprint(job,preferences,None)
        exp_fp=explanation_fingerprint(job,evaluation,None,preferences)
        stamp=(observed+timedelta(hours=1)).isoformat()
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?)",
            (eval_fp,json.dumps(evaluation),"jev-latest",RUBRIC_VERSION,JEV_PROMPT_VERSION,observed.isoformat(),None))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)",(job_id,eval_fp,observed.isoformat()))
        conn.execute("INSERT INTO explanation_retry_state(fingerprint,attempts,next_attempt_at,last_error,updated_at) VALUES(?,?,?,?,?)",
            (exp_fp,1,stamp,"ProviderError: invalid evidence",observed.isoformat()))

    class NoCalls:
        def __init__(self,*args,**kwargs): pass
        async def evaluate(self,*args,**kwargs): raise AssertionError("cached Jev result must be reused")
        async def explain(self,*args,**kwargs): raise AssertionError("explanation retry must wait for cooldown")
    monkeypatch.setattr("services.sync.JevClient",NoCalls)
    monkeypatch.setattr("services.sync.DeepSeekClient",NoCalls)
    summary={"jev_cache_hits":0,"deepseek_cache_hits":0,"evaluation_failures":0,
        "explanation_failures":0,"explanation_deferred":0,"deepseek_explanations":0,"deepseek_retry_deferred":0,
        "_jev_call_fingerprints":[],"_deepseek_call_fingerprints":[]}

    asyncio.run(_evaluate_and_explain({job_id},preferences,None,summary))

    assert summary["jev_cache_hits"]==1
    assert summary["deepseek_retry_deferred"]==1
    assert summary["deepseek_explanations"]==0


def test_repost_is_historical_identity_not_a_new_vacancy(isolated_db):
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    details = {
        "title": "Backend Engineer", "company": "Example", "location": "HCMC",
        "employment_type": "Full-time", "description": "Build APIs. " * 80,
        "posted_at": date(2026, 9, 1), "posted_at_raw": "2026-09-01",
        "posted_at_source": "schema_jobposting", "posted_at_confidence": "high",
        "external_namespace": "structured-v2:jobs.example:example:jobposting", "external_id": "REQ-9",
        "job_url": "https://jobs.example/jobs/9",
    }
    first = {"canonical_url": details["job_url"], "original_url": details["job_url"], "source_ids": []}
    job_id, _, _ = _persist_job(details, first, observed)
    new_url = "https://jobs.example/jobs/9-repost"
    second = {"canonical_url": new_url, "original_url": new_url, "source_ids": []}

    same_id, classification, is_new = _persist_job(dict(details, job_url=new_url, posted_at=date(2026, 12, 1), posted_at_raw="2026-12-01"), second, observed)

    assert not is_new and same_id == job_id and classification == "reposted"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM job_publication_history WHERE job_id=? AND event_type='repost'", (job_id,)).fetchone()[0] == 1


def test_material_requirement_change_triggers_update(isolated_db):
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    url = "https://jobs.example/jobs/req"
    candidate = {"canonical_url": url, "original_url": url, "source_ids": []}
    base = {"title": "Engineer", "company": "Example", "location": "HCMC", "employment_type": "Full-time", "posted_at": None, "job_url": url}
    first_id, _, _ = _persist_job(dict(base, description="Requires 1-3 years of experience. " * 30), candidate, observed)

    second_id, classification, is_new = _persist_job(dict(base, description="Requires 5+ years of experience. " * 30), candidate, observed)

    assert first_id == second_id and not is_new
    assert classification == "updated"


def test_concurrent_same_url_persistence_creates_one_vacancy(isolated_db):
    observed = datetime(2026, 12, 4, tzinfo=timezone.utc)
    url = "https://jobs.example/jobs/concurrent"
    candidate = {"canonical_url": url, "original_url": url, "source_ids": []}
    details = {"title": "Engineer", "company": "Example", "location": "HCMC", "employment_type": "Full-time", "description": "Build reliable software. " * 40, "posted_at": None, "job_url": url}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _persist_job(details, candidate, observed), range(2)))

    assert results[0][0] == results[1][0]
    assert sum(1 for _, _, is_new in results if is_new) == 1
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1


def test_older_candidate_budget_reserve_prevents_starvation():
    high = [{"canonical_url": f"https://jobs.example/new/{i}"} for i in range(20)]
    older = [{"canonical_url": f"https://jobs.example/old/{i}"} for i in range(8)]
    chosen, reserved = _select_candidate_budget(high, older, 20, 1)
    assert reserved == 5
    assert len(chosen) == 20
    assert [item["canonical_url"] for item in chosen[-5:]] == [item["canonical_url"] for item in older[:5]]

    tiny_budget, reserved = _select_candidate_budget(high[:1], older, 1, 4)
    assert reserved == 1
    assert tiny_budget == older[:1]


def test_rediscovered_older_unresolved_candidate_stays_in_reserved_queue():
    items = [
        {"canonical_url": "fresh", "first_seen_at": "run-now", "recent_hint": False},
        {"canonical_url": "rediscovered-old", "first_seen_at": "run-before", "recent_hint": False},
        {"canonical_url": "recent-hint", "first_seen_at": "run-before", "recent_hint": True},
        {"canonical_url": "historical-backlog", "first_seen_at": "oldest", "recent_hint": False},
    ]
    fresh, recent, older = _partition_candidate_queue(items, {"fresh", "rediscovered-old", "recent-hint"}, "run-now")
    assert [item["canonical_url"] for item in fresh] == ["fresh"]
    assert [item["canonical_url"] for item in recent] == ["recent-hint"]
    assert [item["canonical_url"] for item in older] == ["historical-backlog", "rediscovered-old"]
    chosen, reserved = _select_candidate_budget(fresh + recent, older, 3, 4)
    assert reserved == 1
    assert "historical-backlog" in {item["canonical_url"] for item in chosen}


def test_compatible_legacy_evaluation_cache_can_be_promoted(isolated_db):
    from config import settings

    timestamp = "2026-12-04T00:00:00+00:00"
    job = {"id": "legacy", "title": "AI Engineer", "company": "Example", "location": "HCMC", "employment_type": "Internship", "description": "Build AI APIs and services", "last_verified_at": timestamp}
    preferences = {"roles": ["AI Engineer"], "desired_work": "Build AI applications", "location": ["HCMC"], "seniority": ["Intern"], "employment_type": ["Internship"]}
    old_fp = legacy_evaluation_fingerprint(job, preferences, None)
    with connect() as conn:
        conn.execute("INSERT INTO jobs(id,title,company,location,employment_type,description,job_url,content_fingerprint,first_seen_at,last_seen_at,last_verified_at,normalization_version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", ("legacy", job["title"], job["company"], job["location"], job["employment_type"], job["description"], "https://jobs.example/legacy", "old", timestamp, timestamp, timestamp, "fact-text-v1"))
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (old_fp, json.dumps({"decision": "possible"}), settings.jev_model, "job-fit-v1", "jev-fit-v1", "2026-12-04T00:01:00+00:00"))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", ("legacy", old_fp, timestamp))
        cached = _promote_compatible_legacy_evaluation(conn, "legacy", job, preferences, None, evaluation_fingerprint(job, preferences, None))
        assert cached is not None
        assert conn.execute("SELECT count(*) FROM evaluations").fetchone()[0] == 2


def test_legacy_cache_with_lost_requirement_punctuation_is_not_promoted(isolated_db):
    from config import settings

    timestamp = "2026-12-04T00:00:00+00:00"
    job = {"id": "punct", "title": "Engineer", "company": "Example", "location": None, "employment_type": None, "description": "Requires 1-3 years experience.", "last_verified_at": timestamp}
    preferences = {"roles": ["Engineer"], "desired_work": "Build services", "location": [], "seniority": [], "employment_type": []}
    old_fp = legacy_evaluation_fingerprint(job, preferences, None)
    with connect() as conn:
        conn.execute("INSERT INTO jobs(id,title,company,description,job_url,content_fingerprint,first_seen_at,last_seen_at,last_verified_at,normalization_version) VALUES(?,?,?,?,?,?,?,?,?,?)", ("punct", job["title"], job["company"], job["description"], "https://jobs.example/punct", "old", timestamp, timestamp, timestamp, "fact-text-v1"))
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (old_fp, "{}", settings.jev_model, "job-fit-v1", "jev-fit-v1", "2026-12-04T00:01:00+00:00"))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", ("punct", old_fp, timestamp))
        cached = _promote_compatible_legacy_evaluation(conn, "punct", job, preferences, None, evaluation_fingerprint(job, preferences, None))
        assert cached is None
        assert conn.execute("SELECT count(*) FROM evaluations").fetchone()[0] == 1


def test_deterministic_query_is_baseline_and_planner_terms_are_separate():
    source = {"name": "ITviec", "url": "https://itviec.com/it-jobs", "source_type": "job_board"}
    preferences = {"roles": ["AI Engineer"], "desired_work": "Build LLM applications and Python APIs", "location": ["Ho Chi Minh City"], "seniority": ["Junior"]}
    plan = SearchPlan(
        role_groups=[PlanGroup(name="Core", keywords=["AI Engineer", "LLM Application Engineer"]), PlanGroup(name="Adjacent", keywords=["RAG Engineer"])],
        location_aliases=["HCMC", "Ho Chi Minh City"], seniority_aliases=["Fresher", "Junior"],
    )
    queries = build_queries(source, preferences, plan)
    assert queries[0][2] == "deterministic"
    assert '"AI Engineer"' in queries[0][0] and "itviec.com" in queries[0][0]
    assert queries[1][2] == "planner_complement"
    assert '"LLM Application Engineer"' in queries[1][0]


def test_deterministic_fallback_terms_are_not_attributed_to_deepseek():
    source = {"name": "ITviec", "url": "https://itviec.com/it-jobs", "source_type": "job_board"}
    preferences = {"roles": ["AI Engineer"], "desired_work": "Build LLM applications"}
    plan = SearchPlan(role_groups=[PlanGroup(name="Fallback", keywords=["AI Engineer", "Backend APIs"])])
    queries = build_queries(source, preferences, plan, plan_source="deterministic_fallback")
    assert [item[2] for item in queries] == ["deterministic", "deterministic_expansion"]


def test_vietnamworks_search_routes_are_not_individual_postings():
    assert not _individual_job_url("https://www.vietnamworks.com/ai-engineer-kv", "Tuyển dụng việc làm AI Engineer")
    assert not _individual_job_url("https://www.vietnamworks.com/viec-lam-ha-noi-v24-vn", "Jobs in Hanoi")
    assert not _individual_job_url("https://www.vietnamworks.com/410", "Tuyển dụng tất cả việc làm")
    assert _individual_job_url("https://www.vietnamworks.com/backend-engineer-ai-2127940-jv", "Backend Engineer")


def test_company_source_scoping_accepts_target_and_rejects_other_employers():
    source = {"name": "TinyFish careers", "source_type": "company"}
    assert _matches_company_source(source, "Software Engineer at TinyFish", "", "https://jobs.dover.com/tinyfish/req")
    assert not _matches_company_source(source, "Backend Engineer at Circle Asia", "", "https://jobs.dover.com/circle-asia/req")


def test_vietnamworks_seo_title_supplies_employer_but_not_publication_date():
    title = "Tuyển Backend Engineer (Generative AI) tại Navigos Group T12/2026"
    body = """<html lang="vi"><head><title>ignored</title></head><body><main>
    <h1>Job description</h1><p>""" + ("Build and maintain software systems, APIs, and services with cross-functional teams. " * 12) + """</p>
    </main></body></html>"""
    candidate = {"canonical_url": "https://www.vietnamworks.com/backend-engineer-2127940-jv", "original_url": "https://www.vietnamworks.com/backend-engineer-2127940-jv", "title": "Backend Engineer", "snippet": "" , "source_ids": []}
    details = _extract_job({"url": candidate["original_url"], "final_url": candidate["original_url"], "title": title, "text": body, "format": "html", "published_date": None, "language": "vi"}, candidate, [{"id": "board", "name": "VietnamWorks", "source_type": "job_board", "url": "https://www.vietnamworks.com/"}], datetime(2026, 12, 4, tzinfo=timezone.utc))

    assert details["title"] == "Backend Engineer (Generative AI)"
    assert details["company"] == "Navigos Group"
    assert details["posted_at"] is None


def test_company_watchlist_can_verify_employer_from_search_title():
    body = "<html><body><main><h1>Software Engineer</h1><p>" + ("Build and operate reliable software systems for product teams. " * 15) + "</p></main></body></html>"
    candidate = {"canonical_url": "https://jobs.dover.com/TinyFish/req", "original_url": "https://jobs.dover.com/TinyFish/req", "title": "Apply for Software Engineer at TinyFish", "snippet": "", "source_ids": ["tinyfish"]}
    details = _extract_job({"url": candidate["original_url"], "final_url": candidate["original_url"], "title": "Dover", "text": body, "format": "html", "published_date": None}, candidate, [{"id": "tinyfish", "name": "TinyFish careers", "source_type": "company", "url": "https://app.dover.com/apply/tinyfish"}], datetime(2026, 12, 4, tzinfo=timezone.utc))

    assert details["company"] == "TinyFish"


def test_vng_company_watchlist_label_is_normalized_to_employer_name():
    body = "<html><body><main><h1>AI Engineer, GreenNode</h1><p>" + ("Build software and AI infrastructure systems for customers. " * 15) + "</p></main></body></html>"
    url = "https://career.vng.com.vn/tim-kiem-viec-lam/chi-tiet/6879-ai-engineer-greennode-vi"
    candidate = {"canonical_url": url, "original_url": url, "title": "AI Engineer, GreenNode", "snippet": "", "source_ids": ["vng"]}
    details = _extract_job({"url": url, "final_url": url, "title": "AI Engineer, GreenNode", "text": body, "format": "html", "published_date": None}, candidate, [{"id": "vng", "name": "VNG Careers", "source_type": "company", "url": "https://career.vng.com.vn/en/job-search"}], datetime(2026, 12, 4, tzinfo=timezone.utc))

    assert details["company"] == "VNG"
