import asyncio
import json

import httpx

import app as module
from jobradar.planner import (
    canonical_plan_key,
    deterministic_search_plan,
    search_queries,
    validate_refinements,
    validate_search_plan,
)


def test_planner_validation_is_bounded_and_rejects_urls_or_extra_actions():
    valid = {
        "role_groups": [{"name": "Core", "keywords": ["AI Engineer", "LLM Engineer"]}],
        "location_aliases": ["Ho Chi Minh City", "HCMC"],
        "seniority_aliases": ["Intern", "Fresher"],
    }
    assert validate_search_plan(valid) == valid
    assert validate_search_plan({**valid, "tool_call": "open_url"}) is None
    assert validate_search_plan({**valid, "role_groups": [{"name": "Core", "keywords": ["https://bad.example"]}]}) is None
    assert validate_search_plan({**valid, "role_groups": [{"name": "Core", "keywords": list(map(str, range(20)))}]}) is None


def test_refinement_validation_rejects_raw_queries_and_domains():
    good = {"refinements": [{"source_id": "src-1", "action": "broaden_role_terms", "role_terms": ["Applied AI Engineer"], "reason": "Search links were mostly navigation."}]}
    assert validate_refinements(good, {"src-1"})["src-1"]["role_terms"] == ["Applied AI Engineer"]
    raw_query = {"refinements": [{"source_id": "src-1", "action": "rewrite_query", "role_terms": ["AI Engineer site:evil.example"], "reason": "Try this query."}]}
    assert validate_refinements(raw_query, {"src-1"}) is None
    assert validate_refinements({"refinements": [{**good["refinements"][0], "query": "site:evil.example"}]}, {"src-1"}) is None


def test_fallback_expands_meaningful_terms_and_queries_stay_on_source_domain():
    prefs = {"keywords": "AI Engineer", "location": "HCMC", "seniority": "Fresher, Junior", "search_mode": "title"}
    source = {"id": "s1", "name": "Example", "kind": "company", "url": "https://careers.example.com/jobs"}
    plan = deterministic_search_plan(prefs)
    queries = search_queries(source, plan)
    assert len(queries) == 2
    assert all("site:careers.example.com" in query for query in queries)
    assert any("LLM Engineer" in query for query in queries)
    assert any("HCMC" in query or "Ho Chi Minh City" in query for query in queries)
    assert canonical_plan_key(prefs, source, "model-a") == canonical_plan_key(prefs, source, "model-a")
    assert canonical_plan_key(prefs, source, "model-a") != canonical_plan_key({**prefs, "seniority": "Senior"}, source, "model-a")
    assert canonical_plan_key(prefs, source, "model-a") != canonical_plan_key({**prefs, "employment_preferences": "Internship"}, source, "model-a")


def test_search_plan_key_ignores_inputs_unused_by_the_current_mode():
    source = {"id": "one", "name": "Example", "kind": "company", "url": "https://careers.example.com/jobs"}
    other_id = {**source, "id": "two", "url": "https://careers.example.com/other-path"}
    title_prefs = {"keywords": "AI Engineer", "desired_jd": "Old text", "location": "HCMC", "seniority": "Junior", "search_mode": "title"}
    title_key = canonical_plan_key(title_prefs, source, "deepseek-flash")
    assert canonical_plan_key({**title_prefs, "desired_jd": "Changed but unused"}, source, "deepseek-flash") == title_key
    assert canonical_plan_key(title_prefs, other_id, "deepseek-flash") == title_key
    assert canonical_plan_key({**title_prefs, "search_mode": "jd"}, source, "deepseek-flash") != title_key
    jd_prefs = {**title_prefs, "search_mode": "jd"}
    assert canonical_plan_key(jd_prefs, source, "deepseek-flash") != canonical_plan_key(
        {**jd_prefs, "desired_jd": "New relevant responsibilities"}, source, "deepseek-flash"
    )


def test_cached_deepseek_plan_uses_no_cv_and_reuses_validated_result(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "planner.db")
    module.init()
    monkeypatch.setattr(module, "DEEPSEEK_KEY", "planner-test-key")
    calls = []
    expected = {
        "role_groups": [{"name": "Core AI", "keywords": ["AI Engineer", "Applied AI Engineer"]}],
        "location_aliases": ["Ho Chi Minh City", "Vietnam"],
        "seniority_aliases": ["Intern", "Graduate"],
    }

    async def handler(request):
        calls.append(request)
        payload = json.loads(request.content)
        assert payload["response_format"] == {"type": "json_object"}
        assert "json" in payload["messages"][0]["content"].lower()
        user_content = json.loads(payload["messages"][1]["content"])
        assert "cv" not in json.dumps(user_content).lower()
        return httpx.Response(200, json={
            "model": "deepseek-flash-test",
            "choices": [{"message": {"content": json.dumps(expected)}}],
            "usage": {"prompt_tokens": 90, "completion_tokens": 30},
        })

    real_client = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    source = {"id": "planner-source", "name": "Example", "kind": "company", "url": "https://example.com/jobs"}
    prefs = {"keywords": "AI Engineer", "desired_jd": "Build retrieval services", "location": "HCMC", "seniority": "Intern", "search_mode": "jd"}
    metrics = {}
    first = asyncio.run(module.cached_search_plan(source, prefs, metrics))
    second = asyncio.run(module.cached_search_plan(source, prefs, metrics))
    assert first == second == expected
    assert len(calls) == metrics["planner_calls"] == 1
    assert metrics["planner_input_tokens"] == 90 and metrics["planner_output_tokens"] == 30


def test_cached_planner_records_failure_code_and_keeps_deterministic_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "planner-failure.db")
    module.init()
    monkeypatch.setattr(module, "DEEPSEEK_KEY", "planner-test-key")

    def handler(request):
        return httpx.Response(401, json={"error": {"message": "Unauthorized"}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    source = {"id": "planner-source", "name": "Example", "kind": "company", "url": "https://example.com/jobs"}
    prefs = {"keywords": "AI Engineer", "location": "HCMC", "seniority": "Intern", "search_mode": "title"}
    metrics = {}

    plan = asyncio.run(module.cached_search_plan(source, prefs, metrics))

    assert plan == deterministic_search_plan(prefs)
    assert metrics["planner_calls"] == metrics["planner_failures"] == 1
    assert metrics["planner_error_code"] == "http_401"
    assert module.rows("SELECT model FROM search_plans WHERE source_id='planner-source'")[0]["model"] == "deterministic-fallback"
    summary = module._run_batch_summary("summary", [{
        "status": "completed", "found": 0, "source": source,
        "metrics": {**metrics, "refinement_calls": 0},
    }], [], module.now())
    assert summary["planner_failures"] == 1 and summary["planner_error_codes"] == ["http_401"]
