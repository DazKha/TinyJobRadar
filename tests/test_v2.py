import asyncio
import json
import sqlite3

import httpx
import pytest

import app as module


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
    for expected in ("copy candidate_id exactly", "character-for-character", "matched_skills", "matched_responsibilities", "evidence_quotes"):
        assert expected.casefold() in system.casefold()


def test_deepseek_failure_keeps_jev_decision_with_labelled_fallback(monkeypatch):
    async def jev(profile, candidates):
        candidate_id = candidates[0]["candidate_id"]
        return {"model": "jev-1.14.0", "answers": {candidate_id: {"choice": "strong", "confidence": 0.9}}, "usage": {"input_tokens": 30, "output_tokens": 5}}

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


def test_cache_key_changes_with_jd_profile_or_prompt_version():
    base = module.match_cache_key("JD", {"desired_jd": "Build RAG"}, "jev-1.14.0", "deepseek-flash")
    assert base == module.match_cache_key("JD", {"desired_jd": "Build RAG"}, "jev-1.14.0", "deepseek-flash")
    assert base != module.match_cache_key("Changed JD", {"desired_jd": "Build RAG"}, "jev-1.14.0", "deepseek-flash")
    assert base != module.match_cache_key("JD", {"desired_jd": "Build RAG"}, "jev-1.14.0", "deepseek-flash", prompt_version="changed")


def test_blocked_source_is_excluded_from_default_sync_selection(monkeypatch):
    monkeypatch.setattr(module, "MODE", "demo")
    source_ids = module.select_sync_sources(blocked_only=False, sources=[
        {"id": "open", "active": 1, "blocked": 0},
        {"id": "blocked", "active": 1, "blocked": 1},
    ])
    assert source_ids == ["open"]


def test_one_blocked_detail_does_not_discard_successful_details(tmp_path, monkeypatch):
    listing_url = "https://bosch.example/jobs"
    good_url = "https://jobs.example/ai-engineer"
    blocked_url = "https://jobs.example/blocked-role"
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


def test_mocked_live_jd_flow_batches_and_reuses_cached_decision(monkeypatch):
    from fastapi.testclient import TestClient

    requests = {"search": 0, "listing_fetch": 0, "detail_fetch": 0, "jev": 0, "deepseek": 0, "agent": 0}
    job_url = "https://jobs.smartrecruiters.com/BoschGroup/REF299780Z"

    async def handler(request):
        host = request.url.host
        if host == "api.search.tinyfish.ai":
            requests["search"] += 1
            assert request.url.params["location"] == "VN"
            return httpx.Response(200, json={"results": [{"title": "AI Engineer Intern", "url": job_url}]})
        if host == "api.fetch.tinyfish.ai":
            payload = json.loads(request.content)
            if payload["urls"] == ["https://example.com/jd-listing"]:
                requests["listing_fetch"] += 1
                return httpx.Response(200, json={"results": [{"url": "https://example.com/jd-listing", "markdown": "Open roles", "links": [job_url], "iframe_links": []}], "errors": []})
            requests["detail_fetch"] += 1
            return httpx.Response(200, json={"results": [{"url": job_url, "title": "AI Engineer Intern", "company": "Bosch", "location": "Ho Chi Minh City", "employment_type": "Internship", "markdown": "AI Engineer Intern\nHo Chi Minh City\nBuild Python and RAG services."}], "errors": []})
        if host == "api.typesafe.ai":
            requests["jev"] += 1
            assert request.headers["authorization"] == "Bearer jev-test"
            payload = json.loads(request.content)
            assert len(payload["questions"]) == 1
            candidate_id = next(iter(payload["questions"]))
            assert candidate_id in payload["state"]["candidates"][0]["candidate_id"]
            return httpx.Response(200, json={"model": "jev-1.14.0", "answers": {candidate_id: {"choice": "strong", "confidence": 0.93, "probabilities": {"strong": 0.93}}}, "usage": {"input_tokens": 1200, "output_tokens": 80}})
        if host == "api.deepseek.com":
            requests["deepseek"] += 1
            assert request.headers["authorization"] == "Bearer deepseek-test"
            payload = json.loads(request.content)
            shortlist = json.loads(payload["messages"][1]["content"])["shortlisted_candidates"]
            assert len(shortlist) == 1
            candidate_id = shortlist[0]["candidate_id"]
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"explanations": [{"candidate_id": candidate_id, "summary": "Strong match for the observed RAG work.", "matched_skills": ["Python", "RAG"], "matched_responsibilities": ["Build Python and RAG services"], "gaps": [], "evidence_quotes": ["Build Python and RAG services."]}]})}}], "usage": {"prompt_tokens": 400, "completion_tokens": 60}})
        if host == "agent.tinyfish.ai":
            requests["agent"] += 1
            raise AssertionError("Default discovery must not start TinyAgent")
        raise AssertionError(f"Unexpected mocked request host: {host}")

    old_mode, old_jev, old_deepseek = module.MODE, module.JEV_KEY, module.DEEPSEEK_KEY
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
            assert (first["search_requests"], first["search_results"], first["discovered_urls"], first["fetched_urls"]) == (1, 1, 1, 1)
            assert (first["matched_jobs"], first["jev_input_tokens"], first["deepseek_output_tokens"]) == (1, 1200, 60)
            job = module.rows("SELECT * FROM jobs WHERE url=?", (job_url,))[0]
            assert job["url"].endswith("REF299780Z") and job["company"] == "Bosch"
            assert job["match_decision"] == "strong"
            assert job["explanation_status"] == "generated"
            assert job["match_reason"] == "Strong match for the observed RAG work."
            details = json.loads(job["match_details"])
            assert details["evidence_quotes"] == ["Build Python and RAG services."]
            state_text = client.get("/api/state").text
            assert "tinyfish-test" not in state_text and "jev-test" not in state_text and "deepseek-test" not in state_text
            second = sync_and_wait(client)
            assert second["status"] == "completed"
            assert requests["jev"] == requests["deepseek"] == 1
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
