import asyncio
from datetime import datetime, timezone
import json
import ipaddress
import sqlite3
import stat

import httpx
import pytest
from io import BytesIO
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

import app as module


def test_bosch_feed_uses_public_postings_with_verified_dates(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "bosch.db")
    module.init()
    source = {"id": "bosch", "name": "Bosch Vietnam", "kind": "company", "url": "https://jobs.bosch.com/vi/?pages=1&country=vn"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("bosch-run", "bosch-run", "bosch", "running", "probe", module.now()))

    def respond(request):
        if request.url.path.endswith("/postings"):
            return httpx.Response(200, json={"totalFound": 1, "content": [{"id": "123", "name": "AI Engineer Intern", "releasedDate": "2026-12-02T08:00:00Z", "location": {"country": "vn", "city": "Ho Chi Minh"}}]})
        if request.url.path.endswith("/postings/123"):
            return httpx.Response(200, json={"id": "123", "name": "AI Engineer Intern", "releasedDate": "2026-12-02T08:00:00Z", "postingUrl": "https://jobs.smartrecruiters.com/BoschGroup/123-ai-engineer-intern", "company": {"name": "Bosch"}, "location": {"country": "vn", "city": "Ho Chi Minh"}, "jobAd": {"sections": {"jobDescription": {"text": "<p>Build Python APIs for AI applications.</p>"}, "qualifications": {"text": "<p>Python</p>"}}}})
        return httpx.Response(404)

    original = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    items, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": "AI Engineer", "location": "Vietnam", "seniority": "Intern"}, "bosch-run"))
    assert coverage == "complete" and error is None
    assert len(items) == 1
    assert items[0]["job_url"] == "https://jobs.smartrecruiters.com/BoschGroup/123-ai-engineer-intern"
    assert items[0]["posted_at_source"] == "ats_api"
    assert items[0]["posted_at"] == "2026-12-02T08:00:00+00:00"
    assert "Build Python APIs" in items[0]["description"]
    assert metrics["fetched_urls"] == 1


def test_other_smartrecruiters_board_uses_its_own_tenant(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "smartrecruiters.db")
    module.init()
    source = {"id": "smart", "name": "SmartRecruiters", "kind": "company", "url": "https://careers.smartrecruiters.com/SmartRecruiters"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("run", "run", source["id"], "running", "probe", module.now()))

    def respond(request):
        assert request.url.path.startswith("/v1/companies/SmartRecruiters/postings")
        assert "country" not in request.url.params
        if request.url.path.endswith("/postings"):
            return httpx.Response(200, json={"totalFound": 1, "content": [{"id": "123", "name": "Software Engineer", "location": {"country": "us", "city": "San Francisco"}}]})
        return httpx.Response(200, json={"id": "123", "name": "Software Engineer", "releasedDate": "2026-12-02T08:00:00Z", "postingUrl": "https://jobs.smartrecruiters.com/SmartRecruiters/123-software-engineer", "company": {"name": "SmartRecruiters"}, "location": {"country": "us", "fullLocation": "San Francisco, USA"}, "jobAd": {"sections": {"jobDescription": {"text": "<p>Build software services.</p>"}}}})

    original = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": "Software Engineer", "location": "", "seniority": ""}, "run"))
    assert coverage == "complete" and error is None
    assert len(jobs) == 1 and jobs[0]["job_url"] == "https://jobs.smartrecruiters.com/SmartRecruiters/123-software-engineer"
    assert jobs[0]["posted_at_source"] == "ats_api"


def test_dover_feed_uses_board_tenant_and_first_published(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "dover.db")
    module.init()
    source = {"id": "dover", "name": "TinyFish", "kind": "company", "url": "https://jobs.dover.com/TinyFish/careers/abc"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("run", "run", source["id"], "running", "probe", module.now()))

    def respond(request):
        assert request.url.path == "/feed/v1/boards/tinyfish/jobs"
        return httpx.Response(200, json={"jobs": [{"id": "abc-123", "title": "AI Engineer Intern", "company_name": "TinyFish", "absolute_url": "https://jobs.dover.com/tinyfish/abc-123?rs=track", "content": "<p>Build Python AI services and LLM applications.</p>", "first_published": "2026-12-02T08:00:00Z", "updated_at": "2026-12-02T09:00:00Z", "location": {"name": "Ho Chi Minh City, Viet Nam"}}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": "AI Engineer", "location": "Vietnam", "seniority": "Intern"}, "run"))
    assert coverage == "complete" and error is None
    assert len(jobs) == 1 and jobs[0]["job_url"] == "https://jobs.dover.com/tinyfish/abc-123"
    assert jobs[0]["posted_at_source"] == "ats_api"
    assert jobs[0]["posted_at"] == "2026-12-02T08:00:00+00:00"
    assert jobs[0]["updated_at"] == "2026-12-02T09:00:00+00:00"
    assert metrics["discovered_urls"] == 1


def test_greenhouse_feed_retains_old_postings_for_historical_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "greenhouse.db")
    module.init()
    source = {"id": "gh", "name": "WorldQuant", "kind": "company", "url": "https://job-boards.greenhouse.io/worldquant"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("run", "run", source["id"], "running", "probe", module.now()))

    def record(job_id, published):
        return {"id": job_id, "title": "Software Engineer", "absolute_url": f"https://job-boards.greenhouse.io/worldquant/jobs/{job_id}", "first_published": published, "updated_at": "2026-12-02T09:00:00Z", "location": {"name": "Hanoi OR Ho Chi Minh City"}, "content": "<p>Responsibilities: Build Python data services. Requirements: Python.</p>"}

    def respond(request):
        assert request.url.path == "/v1/boards/worldquant/jobs"
        assert request.url.params["content"] == "true"
        return httpx.Response(200, json={"jobs": [record(123, "2026-12-02T08:00:00Z"), record(456, "2023-03-27T14:58:25-04:00")]})

    original = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": "Software Engineer", "location": "Vietnam", "seniority": ""}, "run"))
    assert coverage == "complete" and error is None
    assert len(jobs) == 2 and {item["job_url"].rsplit("/", 1)[-1] for item in jobs} == {"123", "456"}
    assert jobs[0]["posted_at_source"] == "ats_api" and jobs[0]["posted_at"] == "2026-12-02T08:00:00+00:00"
    assert jobs[0]["updated_at"] == "2026-12-02T09:00:00+00:00"
    assert metrics["search_results"] == 2 and metrics["discovered_urls"] == 2


def test_ashby_feed_keeps_old_listed_jobs_and_published_at(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "ashby.db")
    module.init()
    source = {"id": "ashby", "name": "Supabase", "kind": "company", "url": "https://jobs.ashbyhq.com/supabase"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("run", "run", source["id"], "running", "probe", module.now()))

    def job(job_id, published, listed=True, tenant="supabase"):
        return {"id": job_id, "title": "Platform Engineer", "jobUrl": f"https://jobs.ashbyhq.com/{tenant}/{job_id}", "publishedAt": published, "isListed": listed, "location": "Remote, Global", "descriptionPlain": "Build Python platform services and reliable APIs.", "employmentType": "FullTime"}

    def respond(request):
        assert request.url.path == "/posting-api/job-board/supabase"
        return httpx.Response(200, json={"jobs": [job("fresh", "2026-12-02T08:00:00Z"), job("old", "2021-04-30T16:21:55Z"), job("hidden", "2026-12-02T08:00:00Z", False), job("other", "2026-12-02T08:00:00Z", True, "other")]})

    original = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": "Platform Engineer", "location": "Vietnam", "seniority": ""}, "run"))
    assert coverage == "complete" and error is None
    assert {item["job_url"] for item in jobs} == {
        "https://jobs.ashbyhq.com/supabase/fresh", "https://jobs.ashbyhq.com/supabase/old"
    }
    assert jobs[0]["posted_at_source"] == "ats_api" and jobs[0]["posted_at"] == "2026-12-02T08:00:00+00:00"
    assert metrics["search_results"] == 4 and metrics["discovered_urls"] == 2


def test_lever_feed_verifies_posting_date_and_tenant(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "lever.db")
    module.init()
    source = {"id": "lever", "name": "Palantir", "kind": "company", "url": "https://jobs.lever.co/palantir"}

    def job(job_id, tenant="palantir"):
        return {"text": "Backend Software Engineer", "hostedUrl": f"https://jobs.lever.co/{tenant}/{job_id}",
                "createdAt": 1793700000000, "descriptionPlain": "Build Python data services.",
                "categories": {"location": "Remote - USA", "commitment": "Full-time"}}

    def respond(request):
        if request.url.host == "api.lever.co":
            malformed = job("undated")
            malformed["createdAt"] = "not-a-timestamp"
            return httpx.Response(200, json=[job("fresh"), job("old"), job("other", "other-company"), malformed])
        posting = request.url.path.rsplit("/", 1)[-1]
        if posting == "undated":
            return httpx.Response(200, text="Job detail without source posting date")
        date_posted = "2026-12-02" if posting == "fresh" else "2024-01-01"
        return httpx.Response(200, text=f'<script type="application/ld+json">{{"@type":"JobPosting","datePosted":"{date_posted}"}}</script>')

    original = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(
        source, {"search_mode": "title", "keywords": "Backend Software Engineer", "location": "", "seniority": ""}, "run"))
    assert len(jobs) == 3 and jobs[0]["job_url"] == "https://jobs.lever.co/palantir/fresh"
    assert jobs[0]["posted_at"] == "2026-12-02" and jobs[0]["posted_at_source"] == "schema_date_posted"
    assert jobs[1]["posted_at"] == "2024-01-01"  # Old postings remain in history; the feed applies its date filter.
    assert jobs[2]["posted_at"] is None and jobs[2]["posted_at_confidence"] == "unknown"
    assert coverage == "partial" and metrics["failed_urls"] == 1  # Only the undated detail failed verification.
    assert metrics["ownership_mismatches"] == 1
    assert metrics["fetched_urls"] == 3  # Old posting is readable, not a fetch failure.


def test_live_check_works_with_migrated_source_schema(tmp_path, monkeypatch):
    import live_check
    monkeypatch.setattr(module, "DB", tmp_path / "live-check.db")
    module.init()
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "test-key")
    output = tmp_path / "report.json"
    monkeypatch.setattr("sys.argv", ["live_check.py", "https://example.com/jobs", "--confirm-paid-run", "--output", str(output)])

    async def fake_worker(source, prefs, run, semaphore):
        module.update(run, status="completed", found=0)

    monkeypatch.setattr(module, "worker", fake_worker)
    assert asyncio.run(live_check.main()) == 0
    assert json.loads(output.read_text())["run"]["status"] == "completed"


def test_generic_source_rejects_other_tenants_and_unrelated_domains():
    source = {"url": "https://jobs.dover.com/TinyFish/careers/abc", "kind": "company"}
    assert module.source_owned_url("https://jobs.dover.com/TinyFish/de827965-129f-4987-956d-083709fa1fd7", source)
    assert not module.source_owned_url("https://jobs.dover.com/tempo-labs/486d3c0c", source)
    assert not module.source_owned_url("https://news.example/ai-engineer-story", source)
    lever = {"url": "https://jobs.lever.co/lever", "kind": "company"}
    assert module.source_owned_url("https://jobs.lever.co/lever/123", lever)
    assert not module.source_owned_url("https://jobs.lever.co/other-company/123", lever)
    assert not module.linked_posting_url("https://jobs.lever.co/other-company/868e5dc9-73d1-4e5b-974b-526976dec577", lever)
    normal = {"url": "https://career.vng.com.vn/en/job-search", "kind": "company"}
    assert module.source_owned_url("https://career.vng.com.vn/en/job/123", normal)
    assert module.is_bosch_source({"url": "https://jobs.bosch.com/vi/?pages=1&country=vn"})
    assert not module.is_bosch_source({"url": "https://jobs.bosch.com/de/?country=de"})


def test_generic_source_reports_partial_when_search_only_finds_other_tenants(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "other-tenants.db")
    module.init()
    source = {"id": "tinyfish", "name": "TinyFish", "url": "https://careers.tinyfish.example/jobs", "kind": "company"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("run", "run", source["id"], "running", "probe", module.now()))

    async def search(*args, **kwargs):
        return {"results": [{"url": "https://careers.other-company.example/jobs/123", "title": "AI Engineer"}]}

    async def fetch(urls, purpose):
        assert urls == [source["url"]]
        return {module.canonical(source["url"]): {"url": source["url"], "text": "Careers", "links": []}}

    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": ""}, "run"))
    assert not jobs and metrics["discovered_urls"] == 0
    assert coverage == "partial" and "source-owned" in error


def test_generic_detail_guard_rejects_career_navigation_and_accepts_jd():
    source = {"url": "https://career.vng.com.vn/en/job-search", "kind": "company"}
    assert not module.is_individual_job_detail({"title": "VNG Careers - About VNG", "text": "Our team and culture at VNG."}, "https://career.vng.com.vn/en/about-vng", source)
    assert module.is_individual_job_detail({"title": "AI Engineer, Zalopay", "text": "Responsibilities: Build AI services. Requirements: Python experience."}, "https://career.vng.com.vn/en/job-search/detail/6737-ai-engineer", source)
    assert module.is_individual_job_detail({"title": "Stripe Careers | Software Engineer", "text": "Responsibilities: Build production software. Requirements: Python."}, "https://job-boards.greenhouse.io/stripe/jobs/8175656", {"url": "https://job-boards.greenhouse.io/stripe"})


def test_generic_fetch_enriches_source_date_from_jobposting_schema(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "generic-date.db")
    module.init()
    source = {"id": "career", "name": "Career", "url": "https://careers.example.com/jobs", "kind": "company"}
    detail_url = "https://careers.example.com/jobs/ai-engineer"

    async def search(*args, **kwargs):
        return {"results": [{"url": detail_url, "title": "AI Engineer"}]}

    async def fetch(urls, purpose):
        if urls == [source["url"]]:
            return {module.canonical(source["url"]): {"url": source["url"], "text": "Open roles", "links": [detail_url]}}
        return {detail_url: {"url": detail_url, "title": "AI Engineer", "text": "Responsibilities: Build Python AI services. Requirements: Python and APIs."}}

    def respond(request):
        assert str(request.url) == detail_url
        return httpx.Response(200, text='<script type="application/ld+json">{"@type":"JobPosting","datePosted":"2026-12-02"}</script>')

    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    original = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    monkeypatch.setattr(module, "_resolved_addresses", lambda host: [ipaddress.ip_address("8.8.8.8")])
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(
        source, {"search_mode": "title", "keywords": "AI Engineer", "location": "", "seniority": ""}, "run"))
    assert coverage == "complete" and error is None
    assert len(jobs) == 1 and jobs[0]["posted_at"] == "2026-12-02"
    assert jobs[0]["posted_at_source"] == "schema_date_posted"
    assert metrics["fetch_requests"] == 3


def test_generic_public_html_recovers_tinyfetch_proxy_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "direct-html.db")
    module.init()
    source = {"id": "career", "name": "Career", "url": "https://careers.example.com/jobs", "kind": "company"}
    detail_url = "https://careers.example.com/jobs/ai-engineer"

    async def search(*args, **kwargs):
        return {"results": [{"url": detail_url, "title": "AI Engineer"}]}

    async def fetch(urls, purpose):
        return {module.canonical(url): {"error": "proxy_error"} for url in urls}

    def respond(request):
        if request.url.path == "/jobs":
            return httpx.Response(200, text='<html><main><a href="/jobs/ai-engineer">AI Engineer</a></main></html>')
        return httpx.Response(200, text='<html><title>AI Engineer</title><main><h1>AI Engineer</h1><h2>Responsibilities</h2><p>Build Python AI services and APIs.</p><h2>Requirements</h2><p>Python experience.</p></main><script type="application/ld+json">{"@type":"JobPosting","datePosted":"2026-12-02"}</script></html>')

    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    original = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    monkeypatch.setattr(module, "_resolved_addresses", lambda host: [ipaddress.ip_address("8.8.8.8")])
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(
        source, {"search_mode": "title", "keywords": "AI Engineer", "location": "", "seniority": ""}, "run"))
    assert len(jobs) == 1 and jobs[0]["job_url"] == detail_url
    assert jobs[0]["posted_at"] == "2026-12-02"
    assert "Build Python AI services" in jobs[0]["description"]
    assert coverage == "complete" and error is None


def test_verified_old_posting_is_not_a_current_discovery_candidate():
    recent = {"posted_at": "2026-12-01", "posted_at_source": "ats_api", "posted_at_confidence": "high"}
    old = {**recent, "posted_at": "2026-10-01"}
    unknown = {"posted_at": None, "posted_at_source": "unknown", "posted_at_confidence": "unknown"}
    current = datetime(2026, 12, 2, tzinfo=timezone.utc)
    assert module.current_discovery_candidate(recent, current)
    assert not module.current_discovery_candidate(old, current)
    assert module.current_discovery_candidate(unknown, current)


def test_vietnam_filter_keeps_remote_jobs_only_with_vietnam_eligibility():
    prefs = {"location": "Vietnam", "seniority": ""}
    assert module.hard_mismatch({"location": "Remote", "description": "Worldwide hiring, including Vietnam.", "title": "Engineer"}, prefs) is None
    assert module.hard_mismatch({"location": "Remote, Global", "description": "Build database systems.", "title": "Engineer"}, prefs) is None
    assert module.hard_mismatch({"location": "Remote", "description": "Remote within the United States only.", "title": "Engineer"}, prefs) == "location"


def test_generic_proxy_error_explains_missing_job_details(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "proxy-error.db")
    module.init()
    source = {"id": "career", "name": "Career", "url": "https://careers.example.com/jobs", "kind": "company"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("run", "run", source["id"], "running", "probe", module.now()))

    async def search(*args, **kwargs):
        return {"results": [{"url": "https://careers.example.com/jobs/ai-engineer", "title": "AI Engineer"}]}

    async def fetch(urls, purpose):
        if urls == [source["url"]]:
            return {module.canonical(source["url"]): {"url": source["url"], "text": "Careers", "links": []}}
        return {urls[0]: {"error": "proxy_error", "message": ""}}

    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": ""}, "run"))
    assert not jobs and coverage == "partial" and metrics["failed_urls"] == 1
    assert "job descriptions" in error and "interactive fallback" in error


def test_listing_fetch_error_cannot_claim_complete_empty_source(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "listing-error.db")
    module.init()
    source = {"id": "career", "name": "Career", "url": "https://careers.example.com/jobs", "kind": "company"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("run", "run", source["id"], "running", "probe", module.now()))

    async def search(*args, **kwargs):
        return {"results": []}

    async def fetch(urls, purpose):
        return {module.canonical(source["url"]): {"error": "proxy_error", "message": ""}}

    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": ""}, "run"))
    assert not jobs and metrics["discovered_urls"] == 0
    assert coverage == "partial" and "listing" in error.lower()


def test_ambiguous_empty_listing_is_partial_not_verified_no_openings(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "ambiguous-empty.db")
    module.init()
    source = {"id": "career", "name": "Career", "url": "https://careers.example.com/jobs", "kind": "company"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)", ("run", "run", source["id"], "running", "probe", module.now()))

    async def search(*args, **kwargs):
        return {"results": []}

    async def fetch(urls, purpose):
        return {module.canonical(source["url"]): {"text": "Join our team", "links": []}}

    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": ""}, "run"))
    assert not jobs and metrics["discovered_urls"] == 0
    assert coverage == "partial" and "source-owned" in error


def _text_pdf(text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")}))
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = ("BT /F1 11 Tf 40 740 Td " + " ".join(f"({line}) Tj 0 -16 Td" for line in text.splitlines()) + " ET").encode()
    stream = DecodedStreamObject()
    stream.set_data(content)
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_private_cv_upload_extracts_redacts_and_requires_explicit_consent(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(module, "CV_STORAGE", tmp_path / "private-cv")
    monkeypatch.setattr(module, "DB", tmp_path / "cv.db")
    module.init()
    source = "Minh Kha Le\nEmail: minh.kha@example.test\nPhone: +84 912 345 678\nLinkedIn: https://linkedin.com/in/minhkha\nWebsite: https://minhkha.dev\nAI Engineer with 3 years building Python and RAG applications.\nBuilt a retrieval system serving internal teams."
    with TestClient(module.app) as client:
        uploaded = client.post("/api/cv", files={"file": ("resume.pdf", _text_pdf(source), "application/pdf")})
        assert uploaded.status_code == 200, uploaded.text
        body = uploaded.json()
        assert "minh.kha@example.test" in body["text"]
        assert "minh.kha@example.test" not in body["sanitized_preview"]
        assert "+84 912 345 678" not in body["sanitized_preview"]
        assert "Minh Kha Le" not in body["sanitized_preview"]
        assert "[name redacted]" in body["sanitized_preview"]
        assert "linkedin.com" not in body["sanitized_preview"] and "minhkha.dev" not in body["sanitized_preview"]
        assert body["consented"] is False
        assert "path" not in body and "filename" not in body
        private_files = list((tmp_path / "private-cv").glob("*.pdf"))
        assert private_files and stat.S_IMODE(private_files[0].stat().st_mode) == 0o600
        assert stat.S_IMODE((tmp_path / "private-cv").stat().st_mode) == 0o700
        assert module._profile_for_jev({"desired_jd": "Build AI"})["cv_evidence"] == ""
        assert client.get("/api/state").json().get("cv") is None
        consent = client.post("/api/cv/consent", json={"consented": True})
        assert consent.status_code == 200 and consent.json()["consented"] is True
        jev_profile = module._profile_for_jev({"desired_jd": "Build AI", "keywords": "AI Engineer", "location": "HCMC", "seniority": "Junior"})
        assert "Minh Kha Le" not in jev_profile["cv_evidence"]
        assert "minh.kha@example.test" not in jev_profile["cv_evidence"]
        assert "[phone redacted]" in jev_profile["cv_evidence"]
        assert jev_profile["career_preferences"]["roles"] == ["AI Engineer"]
        state_json = client.get("/api/state").text
        assert "minh.kha@example.test" not in state_json and "Python and RAG applications" not in state_json
        assert "private-cv" not in state_json and "pdf_name" not in state_json
        fetched = client.get("/api/cv").json()
        assert fetched["text"] == body["text"]
        edited = client.put("/api/cv", json={"text": "Edited CV text with Python and RAG experience."})
        assert edited.status_code == 200 and edited.json()["consented"] is False


def test_mock_jev_receives_only_sanitized_consented_cv_text(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(module, "CV_STORAGE", tmp_path / "private-cv-provider")
    monkeypatch.setattr(module, "DB", tmp_path / "cv-provider.db")
    module.init()
    source = "Minh Kha Le\nminh.kha@example.test\n+84 912 345 678\nAddress: 1 Nguyen Trai Street\nhttps://github.com/minhkha\nBuilt a retrieval system with Python and embeddings."
    captured = []
    async def handler(request):
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"answers": {}})
    monkeypatch.setattr(module, "JEV_KEY", "mock-jev")
    real_client = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    with TestClient(module.app) as client:
        client.post("/api/cv", files={"file": ("private.pdf", _text_pdf(source), "application/pdf")})
        client.post("/api/cv/consent", json={"consented": True})
        profile = module._profile_for_jev({"desired_jd": "Build retrieval services", "keywords": "AI Engineer", "location": "HCMC", "seniority": "Junior"})
        asyncio.run(module.jev_batch(profile, [{"candidate_id": "c1", "description": "Build retrieval services."}]))
    sent = captured[0]
    shared = json.dumps(sent["state"], ensure_ascii=False)
    assert "Built a retrieval system with Python and embeddings." in shared
    for private_value in ("Minh Kha Le", "minh.kha@example.test", "+84 912 345 678", "Nguyen Trai Street", "github.com", str(tmp_path), "private.pdf"):
        assert private_value not in shared
    assert "pdf" not in shared.casefold()


def test_cv_upload_rejects_non_pdf_and_image_only_pdf(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(module, "CV_STORAGE", tmp_path / "private-cv-reject")
    monkeypatch.setattr(module, "DB", tmp_path / "cv-reject.db")
    module.init()
    with TestClient(module.app) as client:
        wrong_type = client.post("/api/cv", files={"file": ("resume.txt", b"not a pdf", "text/plain")})
        assert wrong_type.status_code == 415
        valid_pdf_wrong_mime = client.post("/api/cv", files={"file": ("../../resume.pdf", _text_pdf("A Python engineer with more than five years of practical experience building production retrieval applications for teams."), "text/plain")})
        assert valid_pdf_wrong_mime.status_code == 200
        stored = list((tmp_path / "private-cv-reject").iterdir())
        assert len(stored) == 2 and all(path.name not in {"resume.pdf", ".."} for path in stored)
        image_only = client.post("/api/cv", files={"file": ("scan.pdf", _text_pdf(""), "application/pdf")})
        assert image_only.status_code == 422
        oversized = client.post("/api/cv", files={"file": ("large.pdf", b"%PDF-" + b"x" * (module.CV_MAX_BYTES + 1), "application/pdf")})
        assert oversized.status_code == 413


def test_cv_replace_removes_old_files_resets_consent_and_invalidates_cached_fit(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(module, "CV_STORAGE", tmp_path / "private-cv-replace")
    monkeypatch.setattr(module, "DB", tmp_path / "cv-replace.db")
    module.init()
    job_url = "https://example.com/cv-match"
    module.store([{"title": "AI Engineer", "company": "Example", "job_url": job_url}], "demo1")
    module.job_state(module.JobState(url=job_url, saved=True, applied=False, is_new=False))
    with TestClient(module.app) as client:
        first = client.post("/api/cv", files={"file": ("first.pdf", _text_pdf("Python engineer with a long record building AI retrieval and production search systems for internal users."), "application/pdf")})
        assert first.status_code == 200
        client.post("/api/cv/consent", json={"consented": True})
        old_files = set((tmp_path / "private-cv-replace").iterdir())
        with module.db() as connection:
            connection.execute("UPDATE jobs SET match_decision='strong',match_cv_hash='cv-1',fit_score=90 WHERE url=?", (job_url,))
        second = client.post("/api/cv", files={"file": ("second.pdf", _text_pdf("Python developer with extensive experience delivering data platforms and reliable backend APIs."), "application/pdf")})
        assert second.status_code == 200 and second.json()["consented"] is False
        assert not old_files.intersection((tmp_path / "private-cv-replace").iterdir())
        job = module.rows("SELECT * FROM jobs WHERE url=?", (job_url,))[0]
        assert (job["saved"], job["applied"], job["is_new"]) == (1, 0, 0)
        assert job["match_decision"] is None and job["fit_score"] is None


def test_cv_delete_removes_private_files_and_preserves_job_interaction_state(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(module, "CV_STORAGE", tmp_path / "private-cv-delete")
    monkeypatch.setattr(module, "DB", tmp_path / "cv-delete.db")
    module.init()
    job_url = "https://example.com/saved-job"
    module.store([{"title": "AI Engineer", "company": "Example", "job_url": job_url}], "demo1")
    module.job_state(module.JobState(url=job_url, saved=True, applied=True, is_new=False))
    with module.db() as connection:
        connection.execute("UPDATE jobs SET match_decision='strong',match_reason='old CV match',match_cv_hash='old-hash',match_cache_key='old-key' WHERE url=?", (job_url,))
    with TestClient(module.app) as client:
        client.post("/api/cv", files={"file": ("resume.pdf", _text_pdf("An engineer with Python and RAG project experience."), "application/pdf")})
        deleted = client.delete("/api/cv")
        assert deleted.status_code == 200
        assert not list((tmp_path / "private-cv-delete").glob("*"))
        job = module.rows("SELECT * FROM jobs WHERE url=?", (job_url,))[0]
        assert (job["saved"], job["applied"], job["is_new"]) == (1, 1, 0)
        assert job["match_decision"] is None and job["match_cv_hash"] is None
        assert client.get("/api/cv").json()["active"] is False


def test_jev_contract_sends_one_choice_and_five_scores_per_candidate(monkeypatch):
    from pypdf.generic import DecodedStreamObject

    payloads = []

    async def handler(request):
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json={"answers": {}})

    monkeypatch.setattr(module, "JEV_KEY", "mock-key")
    real_client = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    response = asyncio.run(module.jev_batch({"desired_work": "Build AI systems", "cv_evidence": "Python delivery"}, [{"candidate_id": "candidate-a", "description": "Build Python systems"}]))
    questions = payloads[0]["questions"]
    assert response == {"answers": {}}
    assert len(questions) == 6
    assert sum(question["type"] == "choice" for question in questions.values()) == 1
    assert sum(question["type"] == "score" for question in questions.values()) == 5
    assert all(isinstance(question["criteria"], list) and len(question["criteria"]) == 5 for question in questions.values() if question["type"] == "score")
    assert "candidate-a:choice" in questions
    assert "candidate-a:score:responsibility_fit" in questions
    assert "cv_evidence" in payloads[0]["state"]["profile"]


def test_jev_score_responses_are_normalized_for_diagnostics_not_decision():
    score = lambda value, confidence=0.8: {"score": value, "confidence": confidence, "legend": {str(i): str(i) for i in range(5)}, "probabilities": {str(i): float(i == value) for i in range(5)}}
    result = module.parse_jev_answers({"answers": {
        "a:choice": {"choice": "possible", "confidence": 0.88, "probabilities": {"possible": 0.88}},
        "a:score:overall_fit": score(3.2, 0.9),
        "a:score:skill_evidence_fit": score(3, 0.8),
        "a:score:responsibility_fit": score(2, 0.7),
        "a:score:experience_fit": score(3, 0.7),
        "a:score:career_alignment_fit": score(4, 0.9),
    }}, ["a"])["a"]
    assert result["decision"] == "possible"
    assert result["fit_score"] == pytest.approx(80)
    assert result["score_dimensions"]["career_alignment_fit"] == pytest.approx(100)
    assert result["score_confidence"] == pytest.approx(0.9)
    invalid = module.parse_jev_answers({"answers": {"b:choice": {"choice": "strong", "confidence": 0.95}, "b:score:overall_fit": {"score": 99, "confidence": 1}}}, ["b"])["b"]
    assert invalid["decision"] == "strong"
    assert invalid["fit_score"] is None


def test_jev_choice_remains_canonical_when_score_conflicts():
    answers = {"candidate:choice": {"choice": "strong", "confidence": 0.96}}
    for dimension in module.JEV_SCORE_CRITERIA:
        value = 1 if dimension == "overall_fit" else 4
        answers[f"candidate:score:{dimension}"] = {"score": value, "confidence": 0.9, "legend": {str(i): str(i) for i in range(5)}, "probabilities": {str(i): float(i == value) for i in range(5)}}
    result = module.parse_jev_answers({"answers": answers}, ["candidate"])["candidate"]
    assert result["choice"] == "strong"
    assert result["decision"] == "strong"
    assert result["fit_score"] == 25

    answers["candidate:score:overall_fit"]["confidence"] = 0.2
    low_score_confidence = module.parse_jev_answers({"answers": answers}, ["candidate"])["candidate"]
    assert low_score_confidence["decision"] == "strong"


def test_cv_fingerprint_changes_decision_cache_key():
    base = {"desired_jd": "Build AI", "keywords": "AI Engineer", "location": "HCMC", "seniority": "Junior"}
    first = module._profile_for_jev(base)
    second = {**first, "cv_evidence": "Built Python APIs.", "cv_fingerprint": "changed"}
    assert module.match_cache_key("Build services", first, "jev", "deepseek") != module.match_cache_key("Build services", second, "jev", "deepseek")


def test_cv_sanitizer_redacts_contacts_but_preserves_career_dates_and_name_title_line():
    source = "Minh Kha Le | AI Engineer\nEmail minh.kha@example.test · +84 (0) 912 345 678\nBackup 090-123-4567 · +1 415 555 2671\nminhkha.dev/about\nExperience: 2023–2026 · GPA 3.8 · 4 years building ML systems"
    cleaned = module.sanitize_cv_text(source)
    for private in ("Minh Kha Le", "minh.kha@example.test", "+84 (0) 912 345 678", "090-123-4567", "+1 415 555 2671", "minhkha.dev"):
        assert private not in cleaned
    assert "AI Engineer" in cleaned
    assert "2023–2026" in cleaned and "GPA 3.8" in cleaned and "4 years" in cleaned


def test_posting_date_provenance_rejects_unverified_metadata_and_recognizes_schema_uri():
    unverified = module.extract_posting_dates({"metadata": {"datePosted": "2026-11-28"}})
    assert unverified["posted_at_source"] == "unverified_metadata"
    assert unverified["posted_at_confidence"] == "low"
    assert unverified["posted_at"] is None and unverified["posted_at_raw"] is None
    assert not module.reliable_posted_instant(unverified)
    schema = module.extract_posting_dates({"html": '<script type="application/ld+json">{"@type":"https://schema.org/JobPosting","datePosted":"2026-11-28"}</script>'})
    assert schema["posted_at"] == "2026-11-28"
    assert schema["posted_at_source"] == "schema_date_posted"
    simple_schema = module.extract_posting_dates({"html": '<script type="application/ld+json">{"@type":"JobPosting","datePosted":"2026-11-28"}</script>'})
    assert simple_schema["posted_at_source"] == "schema_date_posted"
    ats = module.extract_posting_dates({"metadata": {"provenance": "ats_api", "datePosted": "2026-11-28"}})
    assert ats["posted_at_source"] == "ats_api" and ats["posted_at_confidence"] == "high"


def test_jev_decision_cache_key_uses_canonical_production_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "canonical-profile.db")
    monkeypatch.setattr(module, "CV_STORAGE", tmp_path / "cv")
    module.init()
    base = {"search_mode": "jd", "desired_jd": "Build reliable AI retrieval systems", "keywords": "AI Engineer, Backend Developer", "location": "HCMC, Hanoi", "seniority": "Intern, Junior"}

    def key(prefs, jd="Responsibilities: build services"):
        jev_profile = module._profile_for_jev(prefs)
        return module.jev_decision_cache_key(jd, jev_profile)

    original = key(base)
    assert key(base) == original
    assert key(base, jd="Responsibilities: design mobile games") != original
    for changed in (
        {**base, "desired_jd": "Design mobile games"},
        {**base, "keywords": "Mobile Developer"},
        {**base, "location": "Da Nang"},
        {**base, "seniority": "Senior"},
    ):
        assert key(changed) != original
    cv_name = "a" * 32 + ".txt"
    module.CV_STORAGE.mkdir()
    (module.CV_STORAGE / cv_name).write_text("Built Python retrieval services.", encoding="utf-8")
    with module.db() as connection:
        connection.execute("INSERT INTO career_profile(id,text_name,cv_hash,consented_hash) VALUES(1,?,?,?)", (cv_name, "hash-a", "hash-a"))
    first_cv_key = key(base)
    assert first_cv_key != original
    (module.CV_STORAGE / cv_name).write_text("Built computer vision services.", encoding="utf-8")
    with module.db() as connection:
        connection.execute("UPDATE career_profile SET cv_hash=?,consented_hash=? WHERE id=1", ("hash-b", "hash-b"))
    assert key(base) != first_cv_key


def test_store_keeps_jobs_with_missing_or_blank_company(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "optional-company.db")
    module.init()
    jobs = [
        {"title": "Role None", "company": None, "job_url": "https://jobs.example/none"},
        {"title": "Role Empty", "company": "", "job_url": "https://jobs.example/empty"},
        {"title": "Role Space", "company": "   ", "job_url": "https://jobs.example/space"},
        {"title": "Role Named", "company": "Example Labs", "job_url": "https://jobs.example/named"},
    ]
    assert module.store(jobs, "optional-company") == (4, 4)
    stored = {job["title"]: job["company"] for job in module.rows("SELECT title,company FROM jobs")}
    assert stored == {"Role None": None, "Role Empty": None, "Role Space": None, "Role Named": "Example Labs"}


def test_discovery_preserves_success_when_another_detail_requires_interaction(tmp_path, monkeypatch):
    listing = "https://board.example/jobs"
    success = "https://board.example/jobs/engineer"
    interactive = "https://board.example/jobs/client-rendered"
    monkeypatch.setattr(module, "DB", tmp_path / "interaction-partial.db")
    module.init()
    async def search(*args, **kwargs):
        return {"results": [{"title": "AI Engineer", "url": success}, {"title": "AI Engineer", "url": interactive}]}
    async def fetch(urls, purpose):
        if urls == [listing]:
            return {listing: {"url": listing, "markdown": "Jobs", "links": [], "iframe_links": []}}
        return {
            success: {"url": success, "title": "AI Engineer", "company": "Example", "markdown": "Build Python services."},
            interactive: {"url": interactive, "error": "interaction_required", "message": "Client rendered details"},
        }
    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    source = {"id": "partial-interaction", "name": "Example", "url": listing, "kind": "company"}
    jobs, coverage, metrics, error = asyncio.run(module.discover_search_fetch(source, {"search_mode": "title", "keywords": "AI Engineer"}, "run-interaction"))
    assert [job["job_url"] for job in jobs] == [success]
    assert coverage == "partial"
    assert metrics["discovered_urls"] == 2 and metrics["fetched_urls"] == 1 and metrics["failed_urls"] == 1
    assert metrics["interaction_urls"] == [interactive]
    assert error


def test_production_discovery_recomputes_old_strong_decision_when_target_jd_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "jd-change.db")
    module.init()
    url = "https://board.example/role/1"
    async def search(*args, **kwargs):
        return {"results": [{"title": "AI Engineer", "url": url}]}
    async def fetch(urls, purpose):
        if urls == ["https://board.example/jobs"]:
            return {urls[0]: {"url": urls[0], "markdown": "Jobs", "links": [], "iframe_links": []}}
        return {url: {"url": url, "title": "AI Engineer", "company": "Example", "markdown": "Build Python retrieval services."}}
    calls = []
    async def jev(profile, candidates):
        calls.append(profile["desired_work"])
        candidate_id = candidates[0]["candidate_id"]
        choice = "strong" if len(calls) == 1 else "not_relevant"
        score = {"score": 4 if choice == "strong" else 0, "confidence": .95, "legend": {str(i): str(i) for i in range(5)}, "probabilities": {str(i): float(i == (4 if choice == "strong" else 0)) for i in range(5)}}
        answers = {f"{candidate_id}:choice": {"choice": choice, "confidence": .95}}
        answers.update({f"{candidate_id}:score:{dimension}": score for dimension in module.JEV_SCORE_CRITERIA})
        return {"model": "jev-test", "answers": answers}
    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    monkeypatch.setattr(module, "jev_batch", jev)
    monkeypatch.setattr(module, "deepseek_explanations", lambda *args: asyncio.sleep(0, result=({"explanations": []}, {})))
    source = {"id": "jd-change", "name": "Example", "url": "https://board.example/jobs", "kind": "company"}
    prefs = {"search_mode": "jd", "desired_jd": "Build retrieval services", "keywords": "AI Engineer", "location": "HCMC", "seniority": "Junior"}
    first, *_ = asyncio.run(module.discover_search_fetch(source, prefs, "run-one"))
    module.store(first, source["id"], module.search_profile(prefs), run="run-one")
    first = asyncio.run(module.match_candidates(first, prefs, "run-one", {}))
    module._persist_matches(first)
    assert first[0]["match_decision"] == "strong"
    changed = {**prefs, "desired_jd": "Design mobile games"}
    second, *_ = asyncio.run(module.discover_search_fetch(source, changed, "run-two"))
    module.store(second, source["id"], module.search_profile(changed), run="run-two")
    second = asyncio.run(module.match_candidates(second, changed, "run-two", {}))
    assert calls == [prefs["desired_jd"], changed["desired_jd"]]
    assert second[0]["match_decision"] == "not_relevant"


def test_deepseek_failure_retries_without_repeating_jev_decision(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "retry-explanation.db")
    module.init()
    url = "https://board.example/role/retry"
    async def search(*args, **kwargs):
        return {"results": [{"title": "AI Engineer", "url": url}]}
    async def fetch(urls, purpose):
        if urls == ["https://board.example/jobs"]:
            return {urls[0]: {"url": urls[0], "markdown": "Jobs", "links": [], "iframe_links": []}}
        return {url: {"url": url, "title": "AI Engineer", "company": "Example", "markdown": "Build Python retrieval services."}}
    jev_calls, deepseek_calls = [], []
    async def jev(profile, candidates):
        jev_calls.append(1)
        cid = candidates[0]["candidate_id"]
        score = {"score": 4, "confidence": .95, "legend": {str(i): str(i) for i in range(5)}, "probabilities": {str(i): float(i == 4) for i in range(5)}}
        answers = {f"{cid}:choice": {"choice": "strong", "confidence": .95}}
        answers.update({f"{cid}:score:{dim}": score for dim in module.JEV_SCORE_CRITERIA})
        return {"model": "jev-test", "answers": answers}
    async def deepseek(profile, candidates):
        deepseek_calls.append(1)
        if len(deepseek_calls) == 1:
            raise RuntimeError("mocked provider failure")
        return {"explanations": []}, {}
    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    monkeypatch.setattr(module, "jev_batch", jev)
    monkeypatch.setattr(module, "deepseek_explanations", deepseek)
    source = {"id": "retry", "name": "Example", "url": "https://board.example/jobs", "kind": "company"}
    prefs = {"search_mode": "jd", "desired_jd": "Build retrieval services", "keywords": "AI Engineer", "location": "HCMC", "seniority": "Junior"}
    first, *_ = asyncio.run(module.discover_search_fetch(source, prefs, "run-one"))
    module.store(first, source["id"], module.search_profile(prefs), run="run-one")
    first = asyncio.run(module.match_candidates(first, prefs, "run-one", {}))
    module._persist_matches(first)
    assert first[0]["explanation_status"] == "fallback" and first[0]["explanation_cache_key"] is None
    second, *_ = asyncio.run(module.discover_search_fetch(source, prefs, "run-two"))
    module.store(second, source["id"], module.search_profile(prefs), run="run-two")
    second = asyncio.run(module.match_candidates(second, prefs, "run-two", {}))
    assert len(jev_calls) == 1 and len(deepseek_calls) == 2
    assert second[0]["match_decision"] == "strong" and second[0]["explanation_status"] == "fallback"


def test_v2_migration_adds_columns_without_resetting_user_state(tmp_path, monkeypatch):
    database = tmp_path / "existing.db"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            """
            CREATE TABLE sources(id TEXT PRIMARY KEY,name TEXT,url TEXT,kind TEXT,active INTEGER DEFAULT 1);
            CREATE TABLE jobs(url TEXT PRIMARY KEY,title TEXT,company TEXT,location TEXT,employment_type TEXT,posted_at TEXT,first_seen TEXT,last_seen TEXT,saved INTEGER DEFAULT 0,applied INTEGER DEFAULT 0,is_new INTEGER DEFAULT 1);
            CREATE TABLE provenance(url TEXT,source_id TEXT,PRIMARY KEY(url,source_id));
            CREATE TABLE runs(id TEXT PRIMARY KEY,batch TEXT,source_id TEXT,status TEXT,progress TEXT,found INTEGER DEFAULT 0,added INTEGER DEFAULT 0,started TEXT,finished TEXT,error TEXT,remote_id TEXT);
            CREATE TABLE settings(id INTEGER PRIMARY KEY CHECK(id=1),keywords TEXT,location TEXT,seniority TEXT);
            INSERT INTO sources VALUES('s1','Example','https://example.com/jobs','company',1);
            INSERT INTO jobs(url,title,company,first_seen,last_seen,saved,applied,is_new) VALUES('https://example.com/job/1','Engineer','Example','first','last',1,1,0);
            INSERT INTO provenance VALUES('https://example.com/job/1','s1');
            INSERT INTO runs(id,batch,source_id,status,progress) VALUES('r1','b1','s1','completed','done');
            INSERT INTO settings(id,keywords,location,seniority) VALUES(1,'AI Engineer','HCMC','Junior');
            """
        )
    monkeypatch.setattr(module, "DB", database)
    module.init()
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        job = connection.execute("SELECT * FROM jobs WHERE url=?", ("https://example.com/job/1",)).fetchone()
        assert (job["saved"], job["applied"], job["is_new"], job["first_seen"]) == (1, 1, 0, "first")
        assert {row["name"] for row in connection.execute("PRAGMA table_info(jobs)")} >= {
            "match_decision", "description_hash", "last_run_id"
        }
        assert {row["name"] for row in connection.execute("PRAGMA table_info(runs)")} >= {
            "search_requests", "jev_input_tokens", "coverage"
        }
        assert {row["name"] for row in connection.execute("PRAGMA table_info(sources)")} >= {
            "blocked", "blocked_reason", "blocked_at"
        }
        assert {row["name"] for row in connection.execute("PRAGMA table_info(jobs)")} >= {
            "posted_at_source", "posted_at_confidence", "posted_at_raw", "updated_at", "updated_at_source"
        }
        assert {row["name"] for row in connection.execute("PRAGMA table_info(jobs)")} >= {
            "fit_score", "fit_score_confidence", "fit_scores", "match_cv_hash", "explanation_cache_key"
        }
        assert "interaction_urls" in {row["name"] for row in connection.execute("PRAGMA table_info(runs)")}
        assert connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='career_profile'").fetchone()


def test_resync_clears_stale_match_band_but_preserves_user_flags():
    url = "https://example.com/match-state-transition"
    module.store([{"title": "AI Engineer Intern", "company": "Example", "job_url": url, "description": "Build RAG services", "match_decision": "strong", "match_confidence": 0.91, "match_reason": "Old explanation", "match_details": {"evidence_quotes": ["Build RAG services"]}, "match_cache_key": "old-key"}], "demo1", "old-profile")
    module.job_state(module.JobState(url=url, saved=True, applied=True, is_new=False))
    module.store([{"title": "AI Engineer Intern", "company": "Example", "job_url": url, "description": "Build RAG services"}], "demo1", "new-title-profile")
    row = module.rows("SELECT * FROM jobs WHERE url=?", (url,))[0]
    assert (row["saved"], row["applied"], row["is_new"]) == (1, 1, 0)
    assert row["match_decision"] is None and row["match_reason"] is None
    assert row["match_profile"] == "new-title-profile"


def test_tinysearch_and_tinyfetch_contracts_are_mockable(monkeypatch):
    requests = []
    monkeypatch.setattr(module, "KEY", "tinyfish-mock")

    async def handler(request):
        requests.append(request)
        if request.url.host == "api.search.tinyfish.ai":
            assert request.url.params["location"] == "VN"
            assert request.url.params["language"] in {"en", "vi"}
            return httpx.Response(200, json={"results": [{"title": "AI Intern", "url": "https://example.com/jobs/1"}]})
        payload = json.loads(request.content)
        assert len(payload["urls"]) <= 10
        assert payload["format"] == "markdown" and payload["links"] and payload["iframe_links"]
        return httpx.Response(200, json={
            "results": [{"url": "https://example.com/jobs/1", "markdown": "AI Engineer Intern\nPython and RAG responsibilities.", "links": [], "iframe_links": []}],
            "errors": [{"url": "https://example.com/jobs/2", "code": "timeout", "message": "timed out"}],
        })

    real_client = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))

    async def exercise():
        search = await module.tiny_search("Bosch AI Engineer Intern HCMC", location="VN", language="en")
        fetched = await module.tiny_fetch(["https://example.com/jobs/1", "https://example.com/jobs/2"])
        return search, fetched

    search, fetched = asyncio.run(exercise())
    assert search["results"][0]["url"] == "https://example.com/jobs/1"
    assert fetched["https://example.com/jobs/1"]["markdown"].startswith("AI Engineer")
    assert fetched["https://example.com/jobs/2"]["error"] == "timeout"
    assert len(requests) == 2


def test_tinyfetch_splits_requests_at_ten_urls(monkeypatch):
    request_sizes = []

    async def handler(request):
        payload = json.loads(request.content)
        request_sizes.append(len(payload["urls"]))
        return httpx.Response(200, json={"results": [{"url": url, "markdown": "Posting"} for url in payload["urls"]], "errors": []})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(module, "KEY", "mock-key")
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    urls = [f"https://example.com/jobs/{index}" for index in range(21)]
    fetched = asyncio.run(module.tiny_fetch(urls))
    assert request_sizes == [10, 10, 1]
    assert len(fetched) == 21


def test_obvious_navigation_links_are_filtered_but_external_job_posts_remain():
    assert module.is_obvious_navigation_url("https://company.example/careers")
    assert module.is_obvious_navigation_url("https://company.example/en/job-search")
    assert not module.is_obvious_navigation_url("https://jobs.example.com/openings/ai-engineer-123")
    assert not module.is_obvious_navigation_url("https://jobs.smartrecruiters.com/BoschGroup/REF299780Z")


def test_jev_batches_respect_candidate_and_context_budgets():
    profile = {"desired_work": "Build AI services", "locations": ["HCMC"]}
    candidates = [{"candidate_id": f"c{i}", "description": "Python RAG " * 80} for i in range(13)]
    batches = module.pack_jev_batches(profile, candidates)
    assert [len(batch) for batch in batches] == [6, 6, 1]
    assert all(module.estimate_tokens({"profile": profile, "candidates": batch}) < module.JEV_REQUEST_TOKEN_BUDGET for batch in batches)
    for batch in batches:
        compact = [{key: c.get(key) for key in ("candidate_id", "title", "company", "location", "employment_type", "description")} for c in batch]
        for candidate in batch:
            assert module.estimate_tokens({"state": {"profile": profile, "candidates": compact}, "questions": module._jev_questions([candidate])}) <= module.JEV_QUESTION_TOKEN_BUDGET


def test_vietnamese_city_aliases_and_remote_vietnam_eligibility():
    assert module.hard_mismatch({"title": "Engineer", "location": "Hồ Chí Minh City"}, {"location": "HCMC", "seniority": ""}) is None
    assert module.hard_mismatch({"title": "Engineer", "location": "Remote - Vietnam", "description": ""}, {"location": "Remote (Vietnam)", "seniority": ""}) is None
    assert module.hard_mismatch({"title": "Engineer", "location": "Remote - US", "description": "Remote role for US residents only"}, {"location": "Remote (Vietnam)", "seniority": ""}) == "location"


def test_jev_missing_invalid_or_low_confidence_answers_need_review():
    parsed = module.parse_jev_answers(
        {"answers": {
            "a": {"choice": "strong", "confidence": 0.91, "probabilities": {"strong": 0.91}},
            "b": {"choice": "possible", "confidence": 0.41},
            "c": {"choice": "nonsense", "confidence": 0.99},
            "unexpected_candidate": {"choice": "strong", "confidence": 0.99},
        }},
        ["a", "b", "c", "d"],
    )
    assert parsed["a"]["decision"] == "strong"
    assert parsed["b"]["decision"] == "needs_review"
    assert parsed["c"]["decision"] == "needs_review"
    assert parsed["d"]["decision"] == "needs_review"
    assert "unexpected_candidate" not in parsed


def test_deepseek_only_shortlist_and_unsupported_quotes_are_removed():
    candidates = {
        "a": {"decision": "strong", "description": "Build Python and RAG services."},
        "b": {"decision": "possible", "description": "Support data pipelines."},
        "c": {"decision": "not_relevant", "description": "Unrelated work."},
        "d": {"decision": "needs_review", "description": ""},
    }
    payload = {"explanations": [
        {"candidate_id": "a", "summary": "Strong fit", "matched_skills": ["Python"], "matched_responsibilities": ["Build RAG services"], "gaps": [], "evidence_quotes": ["Build Python and RAG services.", "Invented requirement"]},
        {"candidate_id": "c", "summary": "Overreach", "evidence_quotes": ["Unrelated work."]},
        {"candidate_id": "unknown", "summary": "Unknown", "evidence_quotes": []},
    ]}
    normalized = module.validate_explanations(payload, candidates)
    assert normalized["a"]["evidence_quotes"] == ["Build Python and RAG services."]
    assert "c" not in normalized and "unknown" not in normalized
    assert set(module.explanation_candidates(candidates)) == {"a", "b"}


def test_deepseek_explanation_without_a_grounded_quote_is_rejected():
    candidates = {"a": {"decision": "strong", "description": "Build Python and RAG services."}}
    payload = {"explanations": [{"candidate_id": "a", "summary": "Strong match", "matched_skills": ["Python"], "matched_responsibilities": [], "gaps": [], "evidence_quotes": ["Developed a RAG pipeline"]}]}
    assert "a" not in module.validate_explanations(payload, candidates)


def test_structured_explanations_require_verifiable_cv_and_jd_evidence():
    candidates = {"a": {"decision": "strong", "description": "Build Python and RAG services for internal users.", "cv_evidence": "Built a retrieval system using Python and embeddings."}}
    payload = {"explanations": [{
        "candidate_id": "a", "summary": "CV evidence maps to the role.",
        "matched_evidence": [
            {"cv_quote": "Built a retrieval system using Python and embeddings.", "jd_quote": "Build Python and RAG services for internal users.", "skill": "Python", "responsibility": "Build retrieval services"},
            {"cv_quote": "Led a 20-person engineering team.", "jd_quote": "Build Python and RAG services for internal users.", "skill": "Leadership", "responsibility": "Manage the engineering team"},
        ],
        "gaps": [{"area": "Cloud deployment", "detail": "The CV does not mention cloud deployment.", "jd_quote": "Build Python and RAG services for internal users."}],
        "score_interpretation": "Jev's Choice is Strong; normalized fit score is 80/100.",
        "role_responsibilities": [{"responsibility": "Build Python and RAG services", "jd_quote": "Build Python and RAG services for internal users."}],
        "career_relevance": "Relevant to the stated AI engineering direction.",
        "application_strategy": ["Highlight the retrieval system project."],
    }]}
    normalized = module.validate_explanations(payload, candidates)["a"]
    assert len(normalized["matched_evidence"]) == 1
    assert normalized["matched_evidence"][0]["cv_quote"] == candidates["a"]["cv_evidence"]
    assert normalized["gaps"][0]["jd_quote"] == candidates["a"]["description"]
    assert normalized["role_responsibilities"][0]["responsibility"] == "Build Python and RAG services"


def test_deepseek_narrative_is_preserved_only_with_validated_evidence_references():
    candidate = {"decision": "strong", "description": "Build Python services for search products.", "cv_evidence": "Built Python APIs for internal search."}
    payload = {"explanations": [{
        "candidate_id": "a",
        "matched_evidence": [{"cv_quote": "Built Python APIs for internal search.", "jd_quote": "Build Python services for search products."}],
        "summary": {"text": "Your Python API work maps to the service-building requirement.", "evidence_refs": ["pair:0"]},
        "career_relevance": {"text": "This supports the stated backend direction.", "evidence_refs": ["missing:ref"]},
        "application_strategy": [{"text": "Describe the internal search API work honestly.", "evidence_refs": ["pair:0"]}],
    }]}
    result = module.validate_explanations(payload, {"a": candidate})["a"]
    assert result["summary"] == "Your Python API work maps to the service-building requirement."
    assert result["application_strategy"] == ["Describe the internal search API work honestly."]
    assert result["career_relevance"] != "This supports the stated backend direction."


def test_deepseek_prompt_requests_career_and_application_sections_and_sanitized_cv():
    bodies = []

    async def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{\"explanations\": []}"}}], "usage": {}})

    real_client = httpx.AsyncClient
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(module, "DEEPSEEK_KEY", "mock-key")
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    try:
        asyncio.run(module.deepseek_explanations({"cv_evidence": "Built Python APIs.", "desired_work": "AI systems"}, {"a": {"decision": "possible", "description": "Build AI systems", "cv_evidence": "Built Python APIs."}}))
    finally:
        monkeypatch.undo()
    content = bodies[0]["messages"][1]["content"]
    assert "Built Python APIs." in content
    system = bodies[0]["messages"][0]["content"]
    for expected in ("JSON", "matched_evidence", "gaps", "score_interpretation", "role_responsibilities", "career_relevance", "application_strategy", "cv_quote", "jd_quote"):
        assert expected in system


def test_deepseek_prompt_requires_exact_candidate_ids_and_quote_shape(monkeypatch):
    bodies = []

    async def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{\"explanations\": []}"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(module, "DEEPSEEK_KEY", "mock-deepseek")
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    asyncio.run(module.deepseek_explanations({"desired_work": "Build AI systems"}, {"candidate-1": {"decision": "strong", "title": "AI Engineer", "description": "Build Python services."}}))
    system = bodies[0]["messages"][0]["content"]
    for expected in ("copy candidate_id exactly", "character-for-character", "matched_evidence", "cv_quote", "jd_quote"):
        assert expected.casefold() in system.casefold()


def test_deepseek_failure_keeps_jev_decision_with_labelled_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "deepseek-failure.db")
    module.init()

    async def jev(profile, candidates):
        candidate_id = candidates[0]["candidate_id"]
        score = {"score": 3, "confidence": 0.9, "legend": {str(i): str(i) for i in range(5)}, "probabilities": {str(i): float(i == 3) for i in range(5)}}
        answers = {f"{candidate_id}:choice": {"choice": "strong", "confidence": 0.9}}
        answers.update({f"{candidate_id}:score:{dimension}": score for dimension in module.JEV_SCORE_CRITERIA})
        return {"model": "jev-1.14.0", "answers": answers, "usage": {"input_tokens": 30, "output_tokens": 5}}

    async def deepseek(profile, candidates):
        raise RuntimeError("mocked DeepSeek outage")

    monkeypatch.setattr(module, "jev_batch", jev)
    monkeypatch.setattr(module, "deepseek_explanations", deepseek)
    candidate = {"title": "AI Engineer Intern", "company": "Example", "job_url": "https://example.com/fallback-explanation", "location": "HCMC", "description": "Build Python and RAG services."}
    metrics = {"jev_input_tokens": 0, "jev_output_tokens": 0, "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "matched_jobs": 0, "rejected_jobs": 0, "needs_review_jobs": 0}
    matched = asyncio.run(module.match_candidates([candidate], {"search_mode": "jd", "desired_jd": "Build RAG services", "keywords": "AI Engineer", "location": "HCMC", "seniority": "Intern"}, "run-v2", metrics))
    assert matched[0]["match_decision"] == "strong"
    assert matched[0]["explanation_status"] == "fallback"
    assert "explanation unavailable" in matched[0]["match_reason"]
    assert metrics["jev_input_tokens"] == 30


def test_jev_cache_is_separate_from_deepseek_explanation_cache():
    base = module.match_cache_key("JD", {"desired_jd": "Build RAG"}, "jev-1.14.0", "deepseek-flash")
    assert base == module.match_cache_key("JD", {"desired_jd": "Build RAG"}, "jev-1.14.0", "deepseek-flash")
    assert base != module.match_cache_key("Changed JD", {"desired_jd": "Build RAG"}, "jev-1.14.0", "deepseek-flash")
    assert base == module.match_cache_key("JD", {"desired_jd": "Build RAG"}, "jev-1.14.0", "deepseek-other", prompt_version="changed")
    explanation = module.explanation_cache_key(base, "JD", {"desired_work": "Build RAG"}, "deepseek-flash")
    assert explanation != module.explanation_cache_key(base, "JD", {"desired_work": "Build RAG"}, "deepseek-other")
    assert explanation != module.explanation_cache_key(base, "JD", {"desired_work": "Build RAG"}, "deepseek-flash", prompt_version="changed")


def test_blocked_source_is_excluded_from_default_sync_selection(monkeypatch):
    monkeypatch.setattr(module, "MODE", "demo")
    source_ids = module.select_sync_sources(blocked_only=False, sources=[
        {"id": "open", "active": 1, "blocked": 0},
        {"id": "blocked", "active": 1, "blocked": 1},
    ])
    assert source_ids == ["open"]


def test_one_blocked_detail_does_not_discard_successful_details(tmp_path, monkeypatch):
    listing_url = "https://bosch.example/jobs"
    good_url = "https://bosch.example/jobs/ai-engineer"
    blocked_url = "https://bosch.example/jobs/blocked-role"
    database = tmp_path / "partial-details.db"
    monkeypatch.setattr(module, "DB", database)
    module.init()
    with module.db() as connection:
        connection.execute(
            "INSERT INTO sources(id,name,url,kind,active,blocked) VALUES(?,?,?,?,1,0)",
            ("bosch-partial", "Bosch VN", listing_url, "company"),
        )

    async def search(*args, **kwargs):
        return {"results": [
            {"title": "AI Engineer Intern", "url": good_url},
            {"title": "AI Engineer", "url": blocked_url},
        ]}

    async def fetch(urls, purpose):
        if urls == [listing_url]:
            return {listing_url: {"url": listing_url, "markdown": "Open roles", "links": [], "iframe_links": []}}
        return {
            good_url: {"url": good_url, "title": "AI Engineer Intern", "company": "Bosch", "location": "Ho Chi Minh City", "markdown": "AI Engineer Intern\nBuild Python APIs."},
            blocked_url: {"url": blocked_url, "error": "bot_blocked", "message": "Access denied"},
        }

    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    items, coverage, metrics, error = asyncio.run(module.discover_search_fetch(
        {"id": "bosch-partial", "name": "Bosch VN", "url": listing_url, "kind": "company"},
        {"search_mode": "title", "keywords": "AI Engineer", "location": "Ho Chi Minh City", "seniority": "Intern"},
        "partial-run",
    ))

    assert [item["job_url"] for item in items] == [good_url]
    assert coverage == "partial"
    assert error == "Some discovery or detail URLs could not be read"
    assert metrics["fetched_urls"] == 1 and metrics["failed_urls"] == 1
    assert module.rows("SELECT blocked FROM sources WHERE id='bosch-partial'")[0]["blocked"] == 0


def test_demo_provider_labels_simulated_stage_counts_without_provider_requests():
    items, coverage, metrics, detail = asyncio.run(module.MockProvider().discover(
        {"id": "demo-source", "name": "Example", "url": "https://example.com/jobs", "kind": "company"},
        {"search_mode": "title", "keywords": "", "location": "", "seniority": ""},
        "demo-run",
    ))
    assert coverage == "complete" and detail is None
    assert all(item["discovery_method"] == "demo" for item in items)
    assert metrics["search_requests"] == metrics["fetch_requests"] == 0
    assert metrics["discovered_urls"] == metrics["fetched_urls"] == len(items)


def test_source_date_parser_preserves_date_only_and_normalizes_offsets():
    assert module.parse_source_date("2026-05-01") == "2026-05-01"
    assert module.parse_source_date("2026-05-01T01:30:00+07:00") == "2026-04-30T18:30:00+00:00"
    assert module.parse_source_date("not a date") is None


def test_normalize_fetch_uses_schema_job_dates_before_visible_text():
    record = {
        "url": "https://jobs.example/role",
        "title": "AI Engineer",
        "markdown": "Posted: May 4, 2026\nBuild AI services.",
        "html": '<script type="application/ld+json">{"@type":"JobPosting","datePosted":"2026-05-03","dateModified":"2026-05-10"}</script>',
    }
    job = module.normalize_fetch(record, record["url"], {"name": "Example", "kind": "company"})
    assert job["posted_at"] == "2026-05-03"
    assert job["posted_at_source"] == "schema_date_posted"
    assert job["posted_at_confidence"] == "high"
    assert job["posted_at_raw"] == "2026-05-03"
    assert job["updated_at"] == "2026-05-10"
    assert job["updated_at_source"] == "schema_date_modified"


def test_normalize_fetch_extracts_explicit_visible_posting_date():
    record = {"url": "https://jobs.example/role", "title": "AI Engineer", "markdown": "Date posted: May 4, 2026\nBuild AI services."}
    job = module.normalize_fetch(record, record["url"], {"name": "Example", "kind": "company"})
    assert job["posted_at"] == "2026-05-04"
    assert job["posted_at_source"] == "visible_text"
    assert job["posted_at_confidence"] == "medium"


def test_store_keeps_posting_date_and_unread_state_separate(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "dated-jobs.db")
    module.init()
    url = "https://jobs.example/dated-role"
    item = {"title": "AI Engineer", "company": "Example", "job_url": url, "posted_at": "2026-05-04", "posted_at_source": "visible_text", "posted_at_confidence": "medium", "posted_at_raw": "May 4, 2026"}
    module.store([item], "dated-source", "profile")
    first = module.rows("SELECT * FROM jobs WHERE url=?", (url,))[0]
    module.job_state(module.JobState(url=url, saved=True, applied=True, is_new=False))
    module.store([{"title": "AI Engineer", "company": "Example", "job_url": url}], "dated-source", "profile")
    updated = module.rows("SELECT * FROM jobs WHERE url=?", (url,))[0]
    assert updated["posted_at"] == "2026-05-04"
    assert updated["posted_at_source"] == "visible_text"
    assert updated["first_seen"] == first["first_seen"]
    assert (updated["saved"], updated["applied"], updated["is_new"]) == (1, 1, 0)


def test_may_posting_first_seen_in_november_is_stale_not_new():
    job = {"posted_at": "2026-05-04", "posted_at_source": "visible_text", "posted_at_confidence": "medium", "first_seen": "2026-11-28T10:00:00+00:00"}
    now = module.datetime.fromisoformat("2026-11-29T10:00:00+00:00")
    assert module.freshness_label(job, now) == "stale"


def test_old_posting_with_recent_edit_is_updated_but_not_new_or_in_recent_post_window():
    now = module.datetime.fromisoformat("2026-11-29T10:00:00+00:00")
    job = {"posted_at": "2026-05-04", "posted_at_source": "schema_date_posted", "posted_at_confidence": "high", "updated_at": "2026-11-28", "updated_at_source": "schema_date_modified", "first_seen": "2026-11-29T09:00:00+00:00"}
    assert module.freshness_label(job, now) == "recently_updated"
    assert not module.within_posted_window(job, "30d", now)


def test_freshness_keeps_newly_discovered_separate_from_unknown_posting_date():
    now = module.datetime.fromisoformat("2026-11-29T10:00:00+00:00")
    assert module.freshness_label({"posted_at": None, "first_seen": "2026-11-28T10:00:00+00:00"}, now) == "newly_discovered"
    assert module.freshness_label({"posted_at": None, "first_seen": "2026-10-01T10:00:00+00:00"}, now) == "date_unavailable"


def test_posted_window_uses_reliable_source_date_and_includes_exact_boundary():
    now = module.datetime.fromisoformat("2026-11-29T12:00:00+00:00")
    boundary = {"posted_at": "2026-11-22T12:00:00+00:00", "posted_at_source": "ats_api", "posted_at_confidence": "high", "first_seen": "2026-11-29T11:59:00+00:00"}
    assert module.within_posted_window(boundary, "7d", now)
    older = {**boundary, "posted_at": "2026-11-22T11:59:59+00:00"}
    assert not module.within_posted_window(older, "7d", now)
    unknown = {"posted_at": None, "first_seen": "2026-11-29T11:59:00+00:00"}
    assert not module.within_posted_window(unknown, "30d", now)
    snippet_only = {**boundary, "posted_at_source": "search_snippet", "posted_at_confidence": "low"}
    assert not module.within_posted_window(snippet_only, "30d", now)


def test_sort_jobs_places_verified_postings_before_unknown_dates():
    now = module.datetime.fromisoformat("2026-11-29T12:00:00+00:00")
    jobs = [
        {"url": "unknown", "first_seen": "2026-11-29T11:59:00+00:00"},
        {"url": "older", "posted_at": "2026-11-20", "posted_at_source": "ats_api", "posted_at_confidence": "high"},
        {"url": "newer", "posted_at": "2026-11-28", "posted_at_source": "schema_date_posted", "posted_at_confidence": "high"},
    ]
    assert [job["url"] for job in module.sort_jobs_by_posted(jobs, now)] == ["newer", "older", "unknown"]


def test_state_exposes_freshness_without_changing_unread_interaction_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "freshness-state.db")
    module.init()
    url = "https://jobs.example/may-role"
    module.store([{"title": "AI Engineer", "company": "Example", "job_url": url, "posted_at": "2026-05-04", "posted_at_source": "visible_text", "posted_at_confidence": "medium"}], "freshness-source")
    with module.db() as connection:
        connection.execute("UPDATE jobs SET first_seen='2026-11-28T10:00:00+00:00' WHERE url=?", (url,))
    job = next(item for item in module.state()["jobs"] if item["url"] == url)
    assert job["is_new"] == 1
    assert job["freshness"] == "stale"


def test_mocked_live_jd_flow_batches_and_reuses_cached_decision(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    requests = {"search": 0, "listing_fetch": 0, "detail_fetch": 0, "jev": 0, "deepseek": 0, "planner": 0, "agent": 0}
    job_url = "https://jobs.smartrecruiters.com/BoschGroup/REF299780Z"

    async def handler(request):
        host = request.url.host
        if host == "jobs.smartrecruiters.com":
            return httpx.Response(200, text='<script type="application/ld+json">{"@type":"JobPosting","datePosted":"2026-12-02"}</script>')
        if host == "api.search.tinyfish.ai":
            requests["search"] += 1
            assert request.url.params["location"] == "VN"
            return httpx.Response(200, json={"results": [{"title": "AI Engineer Intern", "url": job_url}]})
        if host == "api.fetch.tinyfish.ai":
            payload = json.loads(request.content)
            if payload["urls"] == ["https://example.com/jd-listing"]:
                assert payload["ttl"] == 1800
                requests["listing_fetch"] += 1
                return httpx.Response(200, json={"results": [{"url": "https://example.com/jd-listing", "markdown": "Open roles", "links": [job_url], "iframe_links": []}], "errors": []})
            requests["detail_fetch"] += 1
            assert payload["ttl"] == 0
            return httpx.Response(200, json={"results": [{"url": job_url, "title": "AI Engineer Intern", "company": "Bosch", "location": "Ho Chi Minh City", "employment_type": "Internship", "markdown": "AI Engineer Intern\nHo Chi Minh City\nBuild Python and RAG services."}], "errors": []})
        if host == "api.typesafe.ai":
            requests["jev"] += 1
            assert request.headers["authorization"] == "Bearer jev-test"
            payload = json.loads(request.content)
            assert len(payload["questions"]) == 6
            candidate_id = payload["state"]["candidates"][0]["candidate_id"]
            score = {"score": 4, "confidence": 0.9, "legend": {str(i): str(i) for i in range(5)}, "probabilities": {str(i): float(i == 4) for i in range(5)}}
            answers = {f"{candidate_id}:choice": {"choice": "strong", "confidence": 0.93, "probabilities": {"strong": 0.93}}}
            answers.update({f"{candidate_id}:score:{dimension}": score for dimension in ("overall_fit", "skill_evidence_fit", "responsibility_fit", "experience_fit", "career_alignment_fit")})
            return httpx.Response(200, json={"model": "jev-1.14.0", "answers": answers, "usage": {"input_tokens": 1200, "output_tokens": 80}})
        if host == "api.deepseek.com":
            payload = json.loads(request.content)
            assert request.headers["authorization"] == "Bearer deepseek-test"
            if "bounded job-search planner" in payload["messages"][0]["content"]:
                requests["planner"] += 1
                plan = {"role_groups": [{"name": "Core", "keywords": ["AI Engineer"]},
                                        {"name": "Adjacent", "keywords": ["Applied AI Engineer"]}],
                        "location_aliases": ["Ho Chi Minh City", "Vietnam"], "seniority_aliases": ["Intern"]}
                return httpx.Response(200, json={"model": "deepseek-flash-test", "choices": [{"message": {"content": json.dumps(plan)}}], "usage": {"prompt_tokens": 90, "completion_tokens": 20}})
            requests["deepseek"] += 1
            shortlist = json.loads(payload["messages"][1]["content"])["shortlisted_candidates"]
            assert len(shortlist) == 1
            candidate_id = shortlist[0]["candidate_id"]
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"explanations": [{"candidate_id": candidate_id, "matched_evidence": [], "gaps": [], "role_responsibilities": [{"responsibility": "Build Python and RAG services", "jd_quote": "Build Python and RAG services."}], "application_strategy": ["invented experience is ignored"]}]})}}], "usage": {"prompt_tokens": 400, "completion_tokens": 60}})
        if host == "agent.tinyfish.ai":
            requests["agent"] += 1
            raise AssertionError("Default discovery must not start TinyAgent")
        raise AssertionError(f"Unexpected mocked request host: {host}")

    old_mode, old_jev, old_deepseek = module.MODE, module.JEV_KEY, module.DEEPSEEK_KEY
    monkeypatch.setattr(module, "DB", tmp_path / "mocked-live-jd.db")
    module.init()
    old_settings = module.rows("SELECT * FROM settings WHERE id=1")[0]
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "tinyfish-test")
    monkeypatch.setattr(module, "JEV_KEY", "jev-test")
    monkeypatch.setattr(module, "DEEPSEEK_KEY", "deepseek-test")
    real_client = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    with module.db() as connection:
        connection.execute("UPDATE settings SET search_mode='jd',desired_jd=?,keywords='AI Engineer',location='Ho Chi Minh City',seniority='Intern' WHERE id=1", ("Build Python and RAG services",))
        connection.execute("INSERT OR REPLACE INTO sources(id,name,url,kind,active,blocked) VALUES('v2-jd','JD Contract Source','https://example.com/jd-listing','company',1,0)")

    def sync_and_wait(client):
        response = client.post("/api/sync?source_id=v2-jd")
        assert response.status_code == 200, response.text
        batch = response.json()["batch"]
        for _ in range(100):
            run = module.rows("SELECT * FROM runs WHERE batch=?", (batch,))[0]
            if run["finished"]:
                return run
            import time
            time.sleep(.02)
        raise AssertionError("mocked sync did not finish")

    try:
        with TestClient(module.app) as client:
            first = sync_and_wait(client)
            assert first["status"] == "completed"
            assert (first["search_requests"], first["search_results"], first["discovered_urls"], first["fetched_urls"]) == (2, 2, 1, 1)
            assert first["planner_calls"] == 1
            assert (first["matched_jobs"], first["jev_input_tokens"], first["deepseek_output_tokens"]) == (1, 1200, 60)
            job = module.rows("SELECT * FROM jobs WHERE url=?", (job_url,))[0]
            assert job["url"].endswith("REF299780Z") and job["company"] == "Bosch"
            assert job["match_decision"] == "strong"
            assert job["fit_score"] == 100
            assert json.loads(job["fit_scores"])["overall_fit"] == 100
            assert job["explanation_status"] == "generated"
            assert job["match_reason"] == "Observed JD responsibilities include: Build Python and RAG services."
            details = json.loads(job["match_details"])
            assert details["evidence_quotes"] == ["Build Python and RAG services."]
            assert "invented experience is ignored" not in json.dumps(details)
            assert "Prepare an honest example" in details["application_strategy"][0]
            assert "score_answers" in details
            state_text = client.get("/api/state").text
            assert "tinyfish-test" not in state_text and "jev-test" not in state_text and "deepseek-test" not in state_text
            second = sync_and_wait(client)
            assert second["status"] == "completed"
            assert requests["jev"] == requests["deepseek"] == 1
            assert requests["planner"] == 1
            assert requests["agent"] == 0
    finally:
        with module.db() as connection:
            connection.execute("UPDATE settings SET keywords=?,location=?,seniority=?,search_mode=?,desired_jd=? WHERE id=1", tuple(old_settings[name] for name in ("keywords", "location", "seniority", "search_mode", "desired_jd")))
        module.MODE, module.JEV_KEY, module.DEEPSEEK_KEY = old_mode, old_jev, old_deepseek


def test_agent_fallback_requires_confirmation_and_never_runs_for_blocked_source(monkeypatch):
    from fastapi.testclient import TestClient

    calls = {"agent": 0, "fetch": 0}
    url = "https://example.com/agent-listing"
    job_url = "https://example.com/agent-job"

    async def handler(request):
        if request.url.host == "agent.tinyfish.ai":
            calls["agent"] += 1
            payload = json.loads(request.content)
            assert payload["output_schema"]["properties"]["jobs"]["maxItems"] == 15
            assert "never bypass" in payload["goal"]
            events = "data: " + json.dumps({"type": "STARTED", "runId": "agent-mock-1"}) + "\n\n"
            events += "data: " + json.dumps({"type": "COMPLETE", "status": "COMPLETED", "runId": "agent-mock-1", "result": {"coverage": "complete", "jobs": [{"title": "AI Engineer Intern", "job_url": job_url, "location": "Ho Chi Minh City"}]}, "metadata": {"steps": 3}}) + "\n\n"
            return httpx.Response(200, content=events)
        if request.url.host == "api.fetch.tinyfish.ai":
            calls["fetch"] += 1
            payload = json.loads(request.content)
            assert payload["urls"] == [job_url]
            return httpx.Response(200, json={"results": [{"url": job_url, "title": "AI Engineer Intern", "location": "Ho Chi Minh City", "markdown": "AI Engineer Intern\nBuild public AI software."}], "errors": []})
        raise AssertionError(f"Unexpected provider call: {request.url.host}")

    old_mode, old_key = module.MODE, module.KEY
    old_prefs = module.rows("SELECT * FROM settings WHERE id=1")[0]
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "mock-agent-key")
    monkeypatch.setattr(module, "JEV_KEY", "")
    real_client = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    with module.db() as connection:
        connection.execute("INSERT OR REPLACE INTO sources(id,name,url,kind,active,blocked) VALUES('agent-v2','Agent test source',?,'company',1,0)", (url,))
        connection.execute("UPDATE settings SET search_mode='title',keywords='',location='',seniority='',desired_jd='' WHERE id=1")
    try:
        with TestClient(module.app) as client:
            assert client.post("/api/sources/agent-v2/agent-fallback", json={"confirm_paid_run": False}).status_code == 400
            assert calls["agent"] == 0
            with module.db() as connection:
                connection.execute("UPDATE sources SET blocked=1 WHERE id='agent-v2'")
            assert client.post("/api/sources/agent-v2/agent-fallback", json={"confirm_paid_run": True}).status_code == 409
            assert calls["agent"] == 0
            with module.db() as connection:
                connection.execute("UPDATE sources SET blocked=0 WHERE id='agent-v2'")
            response = client.post("/api/sources/agent-v2/agent-fallback", json={"confirm_paid_run": True})
            assert response.status_code == 200
            batch = response.json()["batch"]
            for _ in range(100):
                run = module.rows("SELECT * FROM runs WHERE batch=?", (batch,))[0]
                if run["finished"]:
                    break
                import time
                time.sleep(.02)
            assert run["status"] == "completed"
            assert (run["remote_id"], run["agent_steps"], run["agent_estimated_cost_usd"]) == ("agent-mock-1", 3, 0.048)
            assert calls == {"agent": 1, "fetch": 1}
    finally:
        with module.db() as connection:
            connection.execute("UPDATE settings SET keywords=?,location=?,seniority=?,search_mode=?,desired_jd=? WHERE id=1", tuple(old_prefs[name] for name in ("keywords", "location", "seniority", "search_mode", "desired_jd")))
            connection.execute("DELETE FROM sources WHERE id='agent-v2'")
            connection.execute("DELETE FROM jobs WHERE url=?", (job_url,))
            connection.execute("DELETE FROM provenance WHERE url=?", (job_url,))
        module.MODE, module.KEY = old_mode, old_key


def test_vng_bot_blocked_is_persisted_and_never_starts_agent(monkeypatch):
    from fastapi.testclient import TestClient

    calls = {"search": 0, "fetch": 0, "agent": 0}

    async def handler(request):
        if request.url.host == "api.search.tinyfish.ai":
            calls["search"] += 1
            return httpx.Response(200, json={"results": []})
        if request.url.host == "api.fetch.tinyfish.ai":
            calls["fetch"] += 1
            return httpx.Response(200, json={"results": [], "errors": [{"url": "https://career.vng.com.vn/en/job-search", "code": "bot_blocked", "message": "CAPTCHA"}]})
        calls["agent"] += 1
        raise AssertionError("Access restrictions must not start TinyAgent")

    old_mode, old_key = module.MODE, module.KEY
    real_client = httpx.AsyncClient
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "mock-vng-key")
    monkeypatch.setattr(module, "DEEPSEEK_KEY", "")
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    with module.db() as connection:
        connection.execute("INSERT OR REPLACE INTO sources(id,name,url,kind,active,blocked) VALUES('vng-v2','VNG','https://career.vng.com.vn/en/job-search','company',1,0)")
    try:
        with TestClient(module.app) as client:
            response = client.post("/api/sync?source_id=vng-v2")
            assert response.status_code == 200
            batch = response.json()["batch"]
            for _ in range(100):
                run = module.rows("SELECT * FROM runs WHERE batch=?", (batch,))[0]
                if run["finished"]:
                    break
                import time
                time.sleep(.02)
            assert run["status"] == "blocked"
            assert module.rows("SELECT blocked,blocked_reason FROM sources WHERE id='vng-v2'")[0]["blocked"] == 1
            with module.db() as connection:
                connection.execute("UPDATE sources SET active=0 WHERE id!='vng-v2'")
            # Bulk sync returns no work once every active source is blocked.
            before = dict(calls)
            assert client.post("/api/sync").status_code == 400
            assert calls == before and calls["agent"] == 0
    finally:
        with module.db() as connection:
            connection.execute("DELETE FROM sources WHERE id='vng-v2'")
            connection.execute("UPDATE sources SET active=1 WHERE id!='vng-v2'")
        module.MODE, module.KEY = old_mode, old_key


@pytest.mark.parametrize(("search_status", "expected_status"), [(200, "completed"), (503, "partial")])
def test_zero_matches_distinguish_completed_and_incomplete_search(monkeypatch, search_status, expected_status):
    from fastapi.testclient import TestClient

    listing_url = "https://example.com/empty-listing"
    async def handler(request):
        if request.url.host == "api.search.tinyfish.ai":
            return httpx.Response(search_status, json={"results": []} if search_status == 200 else {"detail": "unavailable"})
        if request.url.host == "api.fetch.tinyfish.ai":
            payload = json.loads(request.content)
            return httpx.Response(200, json={"results": [{"url": listing_url, "markdown": "No listings currently shown", "links": [], "iframe_links": []}], "errors": []})
        raise AssertionError("Zero result discovery must not start TinyAgent")

    old_mode, old_key = module.MODE, module.KEY
    real_client = httpx.AsyncClient
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "mock-empty-key")
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    with module.db() as connection:
        connection.execute("INSERT OR REPLACE INTO sources(id,name,url,kind,active,blocked) VALUES('empty-v2','Empty','https://example.com/empty-listing','company',1,0)")
    try:
        with TestClient(module.app) as client:
            response = client.post("/api/sync?source_id=empty-v2")
            batch = response.json()["batch"]
            for _ in range(100):
                run = module.rows("SELECT * FROM runs WHERE batch=?", (batch,))[0]
                if run["finished"]:
                    break
                import time
                time.sleep(.02)
            assert (run["status"], run["matched_jobs"], run["found"]) == (expected_status, 0, 0)
    finally:
        with module.db() as connection:
            connection.execute("DELETE FROM sources WHERE id='empty-v2'")
        module.MODE, module.KEY = old_mode, old_key
