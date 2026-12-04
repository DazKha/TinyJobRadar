import asyncio
import json
import time

import httpx

import app as module


def test_overflow_is_queued_and_next_sync_prioritizes_deferred_unseen_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "queue.db")
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "tinyfish-mock")
    module.init()
    source = {"id": "queue-source", "name": "Example", "kind": "company", "url": "https://careers.example.com/jobs"}
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))

    urls = [f"https://careers.example.com/jobs/{index:02d}" for index in range(25)]
    search_calls, detail_fetch_calls = [], []

    async def tiny_search(*args, **kwargs):
        search_calls.append(1)
        return {"results": [{"url": url, "title": f"Engineer {index}", "external_id": f"req-{index}"} for index, url in enumerate(urls)]}

    async def tiny_fetch(requested, purpose):
        if requested == [source["url"]]:
            return {source["url"]: {"url": source["url"], "markdown": "Open roles", "links": [], "iframe_links": []}}
        detail_fetch_calls.extend(requested)
        return {
            url: {
                "url": url,
                "title": f"Engineer {int(url.rsplit('/', 1)[-1])}",
                "company": "Example",
                "location": "Ho Chi Minh City, Vietnam",
                "metadata": {"provenance": "ats_api", "datePosted": "2026-12-02", "requisition_id": f"req-{int(url.rsplit('/', 1)[-1])}"},
                "markdown": f"Build Python services for job {url.rsplit('/', 1)[-1]}. " * 4,
            }
            for url in requested
        }

    monkeypatch.setattr(module, "tiny_search", tiny_search)
    monkeypatch.setattr(module, "tiny_fetch", tiny_fetch)
    prefs = {"search_mode": "title", "keywords": "AI Engineer", "location": "HCMC", "seniority": "Junior"}

    first, coverage, first_metrics, _ = asyncio.run(module.discover_search_fetch(source, prefs, "first-run"))
    assert coverage == "partial"
    assert first_metrics["discovered_urls"] == 25
    assert first_metrics["deferred_candidates"] == 5
    assert len(first) == 20
    assert set(row["url"] for row in module.rows("SELECT url FROM discovery_queue WHERE status='pending'")) == set(urls[20:])
    module.store(first, source["id"], module.search_profile(prefs), run="first-run", coverage=coverage)

    second, second_coverage, second_metrics, _ = asyncio.run(module.discover_search_fetch(source, prefs, "second-run"))
    assert second_coverage == "partial"
    assert set(detail_fetch_calls[-5:]) == set(urls[20:])
    assert second_metrics["deferred_candidates"] == 5
    assert second_metrics["detail_fetches_avoided"] == 15
    assert set(detail_fetch_calls) == set(urls[:20]) | set(urls[20:])
    assert len(search_calls) == 4


def test_global_batch_merges_cross_source_duplicate_before_one_jev_evaluation(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(module, "DB", tmp_path / "global-batch.db")
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "tinyfish-mock")
    monkeypatch.setattr(module, "JEV_KEY", "jev-mock")
    module.init()
    description = "Build Python retrieval services and maintain reliable backend APIs. " * 3
    sources = [
        {"id": "global-a", "name": "Acme Careers", "url": "https://careers.acme.example/jobs", "kind": "company", "active": 1},
        {"id": "global-b", "name": "Acme Board", "url": "https://jobs.acme.example/openings", "kind": "board", "active": 1},
    ]
    with module.db() as connection:
        connection.execute("UPDATE settings SET search_mode='jd',desired_jd='Build retrieval services',keywords='AI Engineer',location='HCMC',seniority='Junior' WHERE id=1")
        connection.execute("UPDATE sources SET active=0")
        connection.executemany("INSERT INTO sources(id,name,url,kind,active) VALUES(:id,:name,:url,:kind,:active)", sources)

    async def discover(self, source, prefs, run):
        item = {
            "title": "AI Engineer", "company": "Acme", "location": "Ho Chi Minh City, Vietnam",
            "employment_type": "Full time", "description": description,
            "job_url": "https://careers.acme.example/jobs/req-7" if source["id"] == "global-a" else "https://jobs.acme.example/openings/req-7",
            "external_namespace": "ats:acme", "external_id": "req-7", "discovery_method": "mocked-acquisition",
        }
        metrics = {"search_requests": 1, "search_results": 1, "discovered_urls": 1, "fetch_requests": 1,
                   "fetched_urls": 1, "failed_urls": 0}
        return [item], "complete", metrics, None

    monkeypatch.setattr(module.TinyFishProvider, "discover", discover)
    calls = []

    async def jev(profile, candidates):
        calls.extend(candidate["candidate_id"] for candidate in candidates)
        cid = candidates[0]["candidate_id"]
        score = {"score": 1, "confidence": 0.9, "legend": {str(i): str(i) for i in range(5)}, "probabilities": {str(i): float(i == 1) for i in range(5)}}
        answers = {f"{cid}:choice": {"choice": "not_relevant", "confidence": 0.9}}
        answers.update({f"{cid}:score:{dimension}": score for dimension in module.JEV_SCORE_CRITERIA})
        return {"model": "jev-test", "answers": answers}

    monkeypatch.setattr(module, "jev_batch", jev)
    with TestClient(module.app) as client:
        response = client.post("/api/sync")
        assert response.status_code == 200
        batch = response.json()["batch"]
        for _ in range(100):
            run_rows = module.rows("SELECT * FROM runs WHERE batch=?", (batch,))
            if run_rows and all(row["finished"] for row in run_rows):
                break
            time.sleep(0.02)
        else:
            raise AssertionError("global mocked sync did not finish")
    jobs = module.rows("SELECT * FROM jobs")
    summary = module.rows("SELECT summary_json FROM sync_batches WHERE batch=?", (batch,))[0]
    import json
    summary = json.loads(summary["summary_json"])
    assert len(jobs) == 1 and len(calls) == 1
    assert summary["unique_candidates"] == 1
    assert summary["duplicates_reconciled"] == 1
    assert summary["jev_cache_hits"] == 0


def test_agent_fallback_keeps_verified_jobs_when_matching_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "agent-isolation.db")
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "mock-key")
    module.init()
    source = {"id": "agent-source", "name": "Example", "url": "https://careers.example.com/jobs", "kind": "company"}
    job_url = "https://careers.example.com/jobs/ai-engineer"
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))
        connection.execute("INSERT INTO sync_batches(batch,status,started) VALUES('agent-batch','running',?)", (module.now(),))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES('agent-run','agent-batch','agent-source','queued','Waiting',?)", (module.now(),))

    async def agent(*args, **kwargs):
        return [{"job_url": job_url, "title": "AI Engineer", "discovery_method": "tinyagent_fallback"}], "complete", 2

    async def fetch(urls, purpose):
        return {job_url: {"url": job_url, "title": "AI Engineer", "markdown": "Build AI products and reliable Python services."}}

    def normalize(_detail, url, _source):
        return {"job_url": url, "title": "AI Engineer", "company": "Example", "description": "Build AI products and reliable Python services." * 4}

    async def matching(*args, **kwargs):
        raise RuntimeError("Jev unavailable")

    monkeypatch.setattr(module, "run_agent_fallback", agent)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    monkeypatch.setattr(module, "normalize_fetch", normalize)
    monkeypatch.setattr(module, "match_candidates", matching)
    asyncio.run(module.agent_fallback_worker(source, {"search_mode": "jd", "desired_jd": "Build AI products"}, "agent-run"))

    assert module.rows("SELECT url FROM jobs WHERE url=?", (job_url,))
    run = module.rows("SELECT status,matching_status,finished FROM runs WHERE id='agent-run'")[0]
    assert run["status"] == "completed" and run["matching_status"] == "failed" and run["finished"]
    import json
    summary = json.loads(module.rows("SELECT summary_json FROM sync_batches WHERE batch='agent-batch'")[0]["summary_json"])
    assert summary["unique_candidates"] == 1 and summary["matching_status"] == "failed"


def test_conditional_refinement_batches_diagnostics_and_keeps_search_domain(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "refinement.db")
    monkeypatch.setattr(module, "DEEPSEEK_KEY", "mock-deepseek")
    module.init()
    llm_calls, search_queries = [], []
    sources = []
    for index in range(2):
        source = {"id": f"refine-{index}", "name": f"Example {index}", "url": f"https://careers{index}.example.com/jobs", "kind": "company"}
        sources.append({
            "source": source, "run": f"run-{index}", "items": [], "coverage": "partial", "error": None,
            "metrics": {"search_requests": 2, "search_results": 5, "_refinement": {
                "source_id": source["id"], "source_name": source["name"], "source_kind": source["kind"],
                "domain": f"careers{index}.example.com", "reason": "Search results were mostly navigation pages",
                "remaining_detail_budget": 2, "role_terms": ["AI Engineer"],
                "diagnostics": {"search_result_count": 5, "valid_posting_url_count": 1, "known_url_count": 0,
                                "unseen_candidate_count": 1, "navigation_url_count": 4, "ownership_mismatch_count": 0,
                                "posting_date_count": 0, "listing_access": "available", "coverage_complete": False, "duplicate_ratio": 0.0},
            }},
        })

    async def request_refinements(issues):
        llm_calls.append(issues)
        return {
            item["source_id"]: {"source_id": item["source_id"], "action": "broaden_role_terms", "role_terms": ["Applied AI Engineer"], "reason": "Initial URLs were navigation pages."}
            for item in issues
        }, 50, 20

    async def tiny_search(query, **kwargs):
        search_queries.append(query)
        host = query.split()[0].removeprefix("site:")
        return {"results": [{"url": f"https://{host}/jobs/ai-{len(search_queries)}", "title": "Applied AI Engineer"}]}

    async def tiny_fetch(urls, purpose):
        return {url: {"url": url, "title": "Applied AI Engineer", "markdown": "Build applied AI and retrieval systems." * 5} for url in urls}

    def normalize(detail, url, source, search_result=None):
        return {"job_url": url, "title": "Applied AI Engineer", "company": source["name"], "description": detail["markdown"]}

    monkeypatch.setattr(module, "_request_search_refinements", request_refinements)
    monkeypatch.setattr(module, "tiny_search", tiny_search)
    monkeypatch.setattr(module, "tiny_fetch", tiny_fetch)
    monkeypatch.setattr(module, "normalize_fetch", normalize)
    asyncio.run(module._conditional_refinement(sources, {"location": "HCMC", "seniority": "Junior"}))

    assert len(llm_calls) == 1 and len(llm_calls[0]) == 2
    assert all("site:careers" in query for query in search_queries)
    assert len(search_queries) == 2
    assert all(len(item["items"]) == 1 and item["metrics"].get("refinement_calls", 0) in (0, 1) for item in sources)
    assert sum(item["metrics"].get("refinement_calls", 0) for item in sources) == 1
    assert "cv" not in json.dumps(llm_calls[0]).lower()


def test_duplicate_tinyfetch_detail_urls_are_singleflight_with_mock_transport(monkeypatch):
    url = "https://jobs.example.com/roles/1"
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"results": [{"url": url, "markdown": "A verified job description."}], "errors": []})

    original = httpx.AsyncClient
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "mock-fetch-key")
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))
    coordinator = module._SyncFetchCoordinator()
    token = module._active_sync_fetches.set(coordinator)
    async def fetch_twice():
        return await asyncio.gather(
            module.tiny_fetch([url], "Read individual public job postings and extract observed details"),
            module.tiny_fetch([url], "Read individual public job postings and extract observed details"),
        )
    try:
        left, right = asyncio.run(fetch_twice())
    finally:
        module._active_sync_fetches.reset(token)
    assert len(calls) == coordinator.requests == 1
    assert coordinator.detail_avoided == 1
    assert left[url] == right[url]


def test_failed_detail_is_persisted_and_not_retried_before_backoff(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "retry-queue.db")
    monkeypatch.setattr(module, "MODE", "live")
    monkeypatch.setattr(module, "KEY", "mock-key")
    monkeypatch.setattr(module, "DEEPSEEK_KEY", "")
    module.init()
    source = {"id": "retry-source", "name": "Example", "url": "https://example.com/careers", "kind": "company"}
    job_url = "https://example.com/jobs/failed"
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (source["id"], source["name"], source["url"], source["kind"]))

    detail_calls = []

    async def search(*args, **kwargs):
        return {"results": [{"url": job_url, "title": "Engineer"}]}

    async def fetch(urls, purpose):
        if urls == [source["url"]]:
            return {source["url"]: {"url": source["url"], "markdown": "Open roles", "links": [], "iframe_links": []}}
        detail_calls.extend(urls)
        return {url: {"url": url, "error": "fetch_error"} for url in urls}

    async def direct(urls):
        return {url: {"url": url, "error": "connection_failed"} for url in urls}

    monkeypatch.setattr(module, "tiny_search", search)
    monkeypatch.setattr(module, "tiny_fetch", fetch)
    monkeypatch.setattr(module, "direct_public_fetch", direct)
    prefs = {"search_mode": "title", "keywords": "Engineer", "location": "Vietnam", "seniority": ""}
    first, coverage, metrics, _ = asyncio.run(module.discover_search_fetch(source, prefs, "retry-first"))
    assert not first and coverage == "partial" and metrics["failed_urls"] == 1
    queued = module.rows("SELECT status,retry_after FROM discovery_queue WHERE source_id=? AND url=?", (source["id"], job_url))[0]
    assert queued["status"] == "failed" and queued["retry_after"]

    detail_calls.clear()
    second, second_coverage, second_metrics, _ = asyncio.run(module.discover_search_fetch(source, prefs, "retry-second"))
    assert not second and second_coverage == "partial"
    assert second_metrics["deferred_candidates"] == 1
    assert detail_calls == []
