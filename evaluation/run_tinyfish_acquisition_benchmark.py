#!/usr/bin/env python3
"""Run bounded A/B discovery and the single authorized FPT TinyAgent trial."""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "evaluation" / "tinyfish_benchmark_sources.json"
REPORT_PATH = ROOT / "evaluation" / "tinyfish_acquisition_benchmark.json"
sys.path.insert(0, str(ROOT / "backend"))

from config import settings  # noqa: E402
from db import connect, init_db, json_load  # noqa: E402
from providers.tinyagent import MAX_POSTINGS, TinyAgentClient  # noqa: E402
from providers.tinyfish import TinyFishClient  # noqa: E402
from services.identity import canonicalize_url, validate_public_url  # noqa: E402
from services.sync import _extract_job, _persist_candidate, _persist_job, now_iso  # noqa: E402
from validation_budget import (  # noqa: E402
    TINYAGENT_MAX_BILLED_STEPS,
    TINYAGENT_USD_PER_STEP,
    TINYFETCH_MAX_USD_PER_URL,
    TINYSEARCH_MAX_USD_PER_REQUEST,
    usage,
)


METHOD_A = "tinysearch_then_tinyfetch"
METHOD_B = "tinyfetch_listing_then_tinyfetch"
METHOD_C = "tinyagent_then_tinyfetch"
METHODS = (METHOD_A, METHOD_B, METHOD_C)
MAX_DETAILS_PER_SOURCE_METHOD = 2
MAX_TINYAGENT_DETAILS = MAX_POSTINGS
ROLE_TERMS = (
    "AI Engineer", "Software Engineer", "Backend Engineer", "Automation Engineer", "Technical Consultant",
)
RELEVANCE_TERMS = (
    "ai", "artificial intelligence", "llm", "genai", "rag", "software", "backend", "developer",
    "engineer", "automation", "technical consulting", "machine learning", "data infrastructure",
)
POSTING_PATHS = {
    "zalo": re.compile(r"^/job/[^/]+/?$", re.I),
    "fpt_software": re.compile(r"^/jobs/[^/]+/?$", re.I),
    "kms": re.compile(r"^/job/[^/]+/?$", re.I),
    "tma": re.compile(r"^/tuyen-dung/chi-tiet/[^/]+/?$", re.I),
    "elca_vietnam": re.compile(r"^/(?:en/)?jobs/[^/]+/?$|^/hcmUI/CandidateExperience/en/sites/CX_3/job/\d+/?$", re.I),
    "vietnamworks": re.compile(r"^/[^/]+-\d+(?:-\d+)?-jv/?$", re.I),
}
EXCLUDED_HOSTS = {"smartrecruiters.com", "www.smartrecruiters.com", "api.smartrecruiters.com"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp() -> str:
    return _utc_now().isoformat()


def _jsonable(value):
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _load_manifest() -> dict:
    manifest = json.loads(MANIFEST_PATH.read_text())
    ids = [item["id"] for item in manifest.get("sources", [])]
    expected = {"zalo", "fpt_software", "kms", "tma", "elca_vietnam", "vietnamworks"}
    if len(ids) != 6 or set(ids) != expected:
        raise ValueError("Benchmark source manifest must contain exactly the approved six sources")
    for source in manifest["sources"]:
        host = (urlsplit(source["url"]).hostname or "").lower()
        if "bosch" in host or "smartrecruiters" in host:
            raise ValueError(f"Excluded source in live benchmark: {source['url']}")
    return manifest


def _assert_isolated_database(manifest: dict) -> None:
    if not settings.database_path.exists():
        raise FileNotFoundError("Prepare the fresh TinyFish-only database before acquisition")
    with connect() as conn:
        rows = conn.execute("SELECT id,name,url,source_type FROM sources WHERE enabled=1 ORDER BY id").fetchall()
        job_count = int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
        candidate_count = int(conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0])
        existing_agent_runs = conn.execute(
            "SELECT COUNT(*) FROM sync_runs WHERE trigger_type='tinyfish_tinyagent_experiment'"
        ).fetchone()[0]
    actual = {row["id"] for row in rows}
    expected = {source["id"] for source in manifest["sources"]}
    if actual != expected:
        raise ValueError(f"Live database source IDs differ from the manifest: {sorted(actual)}")
    if any("bosch" in row["url"].casefold() or "smartrecruiters" in row["url"].casefold() for row in rows):
        raise ValueError("Bosch or SmartRecruiters source found in the isolated live database")
    if existing_agent_runs:
        raise RuntimeError("A TinyAgent experiment is already recorded in this database; no second run is allowed")
    if job_count or candidate_count:
        raise RuntimeError("Acquisition benchmark must start from the prepared, empty isolated registry")


def _host_allowed(source: dict, url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if host in EXCLUDED_HOSTS or host.endswith(".smartrecruiters.com"):
        return False
    if host not in set(source.get("allowed_hostnames", [])):
        return False
    if source["id"] == "elca_vietnam" and host == "iaaras.fa.ocs.oraclecloud.com":
        return parts.path.startswith("/hcmUI/CandidateExperience/en/sites/CX_3/")
    return True


def _is_excluded_job(title: str, snippet: str, url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    text = f"{title} {snippet} {url}".casefold()
    return "bosch" in text or "smartrecruiters" in host or host.endswith(".smartrecruiters.com")


def _is_posting_url(source: dict, url: str, title: str = "") -> bool:
    if not _host_allowed(source, url) or _is_excluded_job(title, "", url):
        return False
    path = unquote(urlsplit(url).path or "/")
    matcher = POSTING_PATHS.get(source["id"])
    if not matcher or not matcher.fullmatch(path):
        return False
    generic = {"job", "jobs", "careers", "career", "job search", "open positions", "all jobs"}
    return bool(title.strip().casefold() not in generic)


def _relevance_score(title: str, snippet: str, url: str) -> int:
    value = f"{title} {snippet} {url}".casefold()
    return sum(2 if term in (title or "").casefold() else 1 for term in RELEVANCE_TERMS if term in value)


def _search_query(source: dict, preferences: dict) -> str:
    if source.get("source_type") == "job_board":
        roles = " OR ".join(f'"{term}"' for term in ROLE_TERMS)
        places = " OR ".join(preferences.get("location", [])[:3])
        return f'site:{source["allowed_hostnames"][0]} ({roles}) ({places}) Vietnam jobs'.strip()
    company = source["name"]
    company = re.sub(r"(?i)\b(careers?|jobs?|public|job board|replacement)\b", " ", company)
    company = " ".join(company.split())
    roles = " OR ".join(f'"{term}"' for term in ROLE_TERMS)
    places = " OR ".join(preferences.get("location", [])[:3])
    return f'"{company}" ({roles}) ({places}) Vietnam careers openings'.strip()


def _new_method_state() -> dict:
    return {
        "status": "not_run",
        "discovered_urls": [],
        "valid_posting_urls": [],
        "detail_attempted_urls": [],
        "detail_reused_urls": [],
        "verified_job_urls": [],
        "verified_job_ids": [],
        "detail_failures": [],
        "source_failures": [],
        "discovery_latency_ms": 0,
        "detail_latency_ms": 0,
        "search_queries": 0,
        "listing_fetch_urls": 0,
        "detail_fetch_urls": 0,
        "tinyagent_runs": 0,
        "tinyagent_steps": None,
        "substantive_jd_extractions": 0,
    }


def _candidate_for(source: dict, url: str, *, title: str | None, snippet: str | None, method: str, rank: int) -> dict:
    canonical = canonicalize_url(url)
    source_id = source["id"]
    return {
        "canonical_url": canonical,
        "original_url": url,
        "title": title.strip() if title and title.strip() else None,
        "snippet": (snippet or "")[:1200],
        "source_ids": [source_id],
        "query_classes": [method],
        "query_classes_by_source": {source_id: [method]},
        "strategy_labels_by_source": {source_id: [method]},
        "query_terms": {source_id: ROLE_TERMS},
        "recent_hint": False,
        "priority_score": float(_relevance_score(title or "", snippet or "", url)),
        "rank": rank,
    }


def _merge_candidates(global_candidates: dict[str, dict], candidates: list[dict], method: str, timestamp: str) -> list[dict]:
    merged = []
    for incoming in candidates:
        canonical = incoming["canonical_url"]
        current = global_candidates.get(canonical)
        if current is None:
            current = incoming
            global_candidates[canonical] = current
        else:
            current["source_ids"] = sorted(set(current.get("source_ids", [])) | set(incoming.get("source_ids", [])))
            if not current.get("title") and incoming.get("title"):
                current["title"] = incoming["title"]
            if len(incoming.get("snippet") or "") > len(current.get("snippet") or ""):
                current["snippet"] = incoming["snippet"]
            current["priority_score"] = max(float(current.get("priority_score", 0)), float(incoming.get("priority_score", 0)))
            source_id = incoming["source_ids"][0]
            for key in ("query_classes_by_source", "strategy_labels_by_source"):
                mapping = current.setdefault(key, {})
                mapping[source_id] = list(dict.fromkeys(mapping.get(source_id, []) + incoming.get(key, {}).get(source_id, [])))
            current["query_classes"] = list(dict.fromkeys(current.get("query_classes", []) + incoming.get("query_classes", [])))
        _persist_candidate(current, timestamp)
        merged.append(current)
    return merged


def _append_unique(target: list, value) -> None:
    if value not in target:
        target.append(value)


def _new_candidate_lookup(global_candidates: dict[str, dict], candidates: list[dict]) -> dict[str, dict]:
    return {candidate["canonical_url"]: global_candidates[candidate["canonical_url"]] for candidate in candidates}


def _write_agent_attempt(status: str, summary: dict, run_id: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE sync_runs SET status=?,ended_at=?,summary_json=? WHERE id=?",
            (status, _stamp(), json.dumps(summary, ensure_ascii=False), run_id),
        )


async def _record_tinyagent_once(source: dict, preferences: dict) -> tuple[dict, int]:
    run_id = str(uuid.uuid4())
    started = _stamp()
    summary = {"tinyagent_attempts": 1, "benchmark_method": METHOD_C, "source_id": source["id"]}
    with connect() as conn:
        prior = conn.execute("SELECT COUNT(*) FROM sync_runs WHERE trigger_type='tinyfish_tinyagent_experiment'").fetchone()[0]
        if prior:
            raise RuntimeError("A TinyAgent experiment has already been attempted; automatic retry is disabled")
        conn.execute(
            "INSERT INTO sync_runs(id,status,started_at,summary_json,trigger_type) VALUES(?,?,?,?,?)",
            (run_id, "running", started, json.dumps(summary), "tinyfish_tinyagent_experiment"),
        )
    started_at = time.perf_counter()
    try:
        result = await TinyAgentClient().discover(source, preferences)
        steps = result.get("num_of_steps")
        summary.update({"tinyagent_steps": steps if isinstance(steps, int) else None, "tinyagent_run_id": result.get("run_id"), "tinyagent_status": result.get("status")})
        _write_agent_attempt("success", summary, run_id)
        return result, round((time.perf_counter() - started_at) * 1000)
    except Exception as exc:
        summary.update({
            "error": f"{type(exc).__name__}: {str(exc)[:300]}",
            "automatic_retry": False,
            "tinyagent_run_id": getattr(exc, "run_id", None),
            "tinyagent_status": getattr(exc, "run_status", None),
            "tinyagent_steps": getattr(exc, "num_of_steps", None),
        })
        _write_agent_attempt("failed", summary, run_id)
        raise


def _relevant_verified(title: str, description: str) -> list[str]:
    value = f"{title} {description}".casefold()
    return [term for term in RELEVANCE_TERMS if term in value]


async def run_benchmark() -> dict:
    manifest = _load_manifest()
    _assert_isolated_database(manifest)
    if not settings.live_validation_mode:
        raise RuntimeError("LIVE_VALIDATION_MODE must be true to use live TinyFish calls")
    if not settings.tinyfish_api_key:
        raise RuntimeError("TINYFISH_API_KEY is not configured")

    sources = manifest["sources"]
    preferences = manifest["preferences"]
    methods = {source["id"]: {method: _new_method_state() for method in METHODS} for source in sources}
    for source in sources:
        methods[source["id"]][METHOD_C]["status"] = "not_run_by_authorized_scope"

    global_candidates: dict[str, dict] = {}
    method_candidates: dict[str, dict[str, list[str]]] = {method: {source["id"]: [] for source in sources} for method in METHODS}
    attempted_urls: set[str] = set()
    verified_by_requested_url: dict[str, str] = {}
    verified_records: dict[str, dict] = {}
    client = TinyFishClient()
    usage_before = usage()
    benchmark_started = _stamp()
    total_detail_latency_ms = 0

    async def discover_search(source: dict) -> None:
        state = methods[source["id"]][METHOD_A]
        began = time.perf_counter()
        state["search_queries"] = 1
        try:
            query = _search_query(source, preferences)
            response = await client.search(
                query,
                include_domains=source["allowed_hostnames"],
                location="VN",
                language="vi" if source["id"] in {"tma", "vietnamworks"} else "en",
            )
            results = response.get("results", []) if isinstance(response, dict) else []
            state["status"] = "success" if results else "partial"
            candidates = []
            for index, item in enumerate(results):
                url = str(item.get("url") or "").strip()
                if url:
                    _append_unique(state["discovered_urls"], url)
                title, snippet = str(item.get("title") or ""), str(item.get("snippet") or "")
                if not url or _is_excluded_job(title, snippet, url):
                    continue
                try:
                    validated = validate_public_url(url)
                    canonical = canonicalize_url(validated)
                except ValueError:
                    continue
                if not _is_posting_url(source, canonical, title) or _relevance_score(title, snippet, canonical) == 0:
                    continue
                _append_unique(state["valid_posting_urls"], canonical)
                candidates.append(_candidate_for(source, validated, title=title, snippet=snippet, method=METHOD_A, rank=index))
            merged = _merge_candidates(global_candidates, candidates, METHOD_A, _stamp())
            method_candidates[METHOD_A][source["id"]] = [item["canonical_url"] for item in merged]
            if not state["valid_posting_urls"]:
                state["source_failures"].append("TinySearch returned no in-scope relevant individual posting URL")
        except Exception as exc:
            state["status"] = "failed"
            state["source_failures"].append(f"TinySearch {type(exc).__name__}: {str(exc)[:220]}")
        finally:
            state["discovery_latency_ms"] = round((time.perf_counter() - began) * 1000)

    async def discover_listing(source: dict) -> None:
        state = methods[source["id"]][METHOD_B]
        began = time.perf_counter()
        try:
            state["listing_fetch_urls"] = 1
            response = await client.fetch([source["url"]], live=True, format="markdown")
            page = next(iter(response.get("results", [])), None)
            error = next(iter(response.get("errors", [])), None)
            if not page:
                code = (error or {}).get("error", "TinyFetch listing returned no page")
                state["status"] = "failed"
                state["source_failures"].append(f"TinyFetch listing: {code}")
                return
            links = page.get("links") or []
            candidates = []
            for index, value in enumerate(links[:100]):
                url = str(value or "").strip()
                if url:
                    _append_unique(state["discovered_urls"], url)
                if not url or _is_excluded_job("", "", url):
                    continue
                try:
                    validated = validate_public_url(url)
                    canonical = canonicalize_url(validated)
                except ValueError:
                    continue
                if not _is_posting_url(source, canonical):
                    continue
                slug = unquote(urlsplit(canonical).path.rsplit("/", 1)[-1]).replace("-", " ")
                if _relevance_score(slug, "", canonical) == 0:
                    continue
                _append_unique(state["valid_posting_urls"], canonical)
                candidates.append(_candidate_for(source, validated, title=None, snippet="Posting link found on TinyFetch listing page", method=METHOD_B, rank=index))
            merged = _merge_candidates(global_candidates, candidates, METHOD_B, _stamp())
            method_candidates[METHOD_B][source["id"]] = [item["canonical_url"] for item in merged]
            state["status"] = "success" if candidates else "partial"
            if not candidates:
                state["source_failures"].append("TinyFetch listing exposed no in-scope relevant individual posting URL")
        except Exception as exc:
            state["status"] = "failed"
            state["source_failures"].append(f"TinyFetch listing {type(exc).__name__}: {str(exc)[:220]}")
        finally:
            state["discovery_latency_ms"] = round((time.perf_counter() - began) * 1000)

    async def verify_new_candidates(source: dict, method: str, limit: int) -> None:
        nonlocal total_detail_latency_ms
        state = methods[source["id"]][method]
        canonical_urls = method_candidates[method][source["id"]]
        eligible = [global_candidates[url] for url in canonical_urls if url in global_candidates and url not in attempted_urls]
        eligible.sort(key=lambda item: (-float(item.get("priority_score", 0) or 0), int(item.get("rank", 10**6))))
        selected = eligible[:limit]
        state["detail_reused_urls"] = [url for url in canonical_urls if url in attempted_urls]
        if not selected:
            return
        for item in selected:
            attempted_urls.add(item["canonical_url"])
            _append_unique(state["detail_attempted_urls"], item["canonical_url"])
        state["detail_fetch_urls"] = len(selected)
        lookup = {item["canonical_url"]: item for item in selected}
        began = time.perf_counter()
        try:
            for offset in range(0, len(selected), 10):
                batch = selected[offset:offset + 10]
                fetched = await client.fetch([item["original_url"] for item in batch], live=True, format="html")
                pages = fetched.get("results", [])
                errors = fetched.get("errors", [])
                page_by_url = {}
                for page in pages:
                    try:
                        page_by_url[canonicalize_url(page.get("url") or page.get("final_url") or "")] = page
                    except ValueError:
                        continue
                error_by_url = {}
                for error in errors:
                    try:
                        error_by_url[canonicalize_url(error.get("url") or "")] = error.get("error", "fetch_failed")
                    except ValueError:
                        continue
                for item in batch:
                    key = item["canonical_url"]
                    page = page_by_url.get(key)
                    if page is None:
                        state["detail_failures"].append({"url": item["original_url"], "error": error_by_url.get(key, "TinyFetch returned no page")})
                        continue
                    final_url = page.get("final_url") or page.get("url") or item["original_url"]
                    if not _host_allowed(source, final_url):
                        state["detail_failures"].append({"url": item["original_url"], "error": "redirected_outside_source_scope"})
                        continue
                    try:
                        details = _extract_job(page, item, [source], _utc_now())
                        if _is_excluded_job(details.get("company", ""), details.get("description", ""), details["job_url"]):
                            raise ValueError("Excluded employer or SmartRecruiters host")
                        state["substantive_jd_extractions"] += 1
                        job_id, classification, is_new = _persist_job(details, item, _utc_now())
                        verified_by_requested_url[key] = job_id
                        _append_unique(state["verified_job_urls"], key)
                        _append_unique(state["verified_job_ids"], job_id)
                        score_terms = _relevant_verified(details["title"], details["description"])
                        verified_records.setdefault(job_id, {
                            "job_id": job_id,
                            "url": details["job_url"],
                            "title": details["title"],
                            "company": details["company"],
                            "location": details.get("location"),
                            "source_id": source["id"],
                            "source_name": source["name"],
                            "jd_characters": len(details["description"]),
                            "posted_at": details.get("posted_at").isoformat() if details.get("posted_at") else None,
                            "posted_at_raw": details.get("posted_at_raw"),
                            "posted_at_source": details.get("posted_at_source"),
                            "posted_at_confidence": details.get("posted_at_confidence"),
                            "posted_at_observed_at": details.get("posted_at_observed_at"),
                            "date_evidence": details.get("date_evidence", []),
                            "tinyfetch_page_published_date": details.get("page_metadata_published_date"),
                            "potential_relevance_terms": score_terms,
                            "jev_recommendation": None,
                            "registry_classification": classification,
                            "new_to_registry": is_new,
                        })
                    except Exception as exc:
                        state["detail_failures"].append({"url": item["original_url"], "error": f"{type(exc).__name__}: {str(exc)[:220]}"})
        except Exception as exc:
            for item in selected:
                state["detail_failures"].append({"url": item["original_url"], "error": f"TinyFetch {type(exc).__name__}: {str(exc)[:220]}"})
        finally:
            state["detail_latency_ms"] = round((time.perf_counter() - began) * 1000)
            total_detail_latency_ms += state["detail_latency_ms"]

    for source in sources:
        await discover_search(source)
        await verify_new_candidates(source, METHOD_A, MAX_DETAILS_PER_SOURCE_METHOD)
        await discover_listing(source)
        await verify_new_candidates(source, METHOD_B, MAX_DETAILS_PER_SOURCE_METHOD)

    agent_source = next(source for source in sources if source["id"] == "fpt_software")
    agent_state = methods[agent_source["id"]][METHOD_C]
    agent_started = time.perf_counter()
    agent_state["tinyagent_runs"] = 1
    try:
        agent_result, agent_elapsed_ms = await _record_tinyagent_once(agent_source, preferences)
        reported_steps = agent_result.get("num_of_steps")
        agent_state["tinyagent_steps"] = reported_steps if isinstance(reported_steps, int) else None
        agent_state["tinyagent_run_id"] = agent_result.get("run_id")
        agent_state["discovery_latency_ms"] = agent_elapsed_ms
        agent_state["status"] = agent_result.get("status", "partial")
        if agent_result.get("status") == "blocked":
            agent_state["source_failures"].append("TinyAgent explicitly reported access restriction; no workaround attempted")
        agent_candidates = []
        for index, item in enumerate(agent_result.get("postings", [])):
            url = item.get("url") or ""
            if url:
                _append_unique(agent_state["discovered_urls"], url)
            title, company = str(item.get("title") or ""), str(item.get("company") or "")
            if not url or _is_excluded_job(title, company, url):
                continue
            if not _is_posting_url(agent_source, url, title) or _relevance_score(title, company, url) == 0:
                continue
            canonical = canonicalize_url(url)
            _append_unique(agent_state["valid_posting_urls"], canonical)
            agent_candidates.append(_candidate_for(agent_source, url, title=title, snippet=company + " " + str(item.get("location") or ""), method=METHOD_C, rank=index))
        merged = _merge_candidates(global_candidates, agent_candidates, METHOD_C, _stamp())
        method_candidates[METHOD_C][agent_source["id"]] = [item["canonical_url"] for item in merged]
        await verify_new_candidates(agent_source, METHOD_C, MAX_TINYAGENT_DETAILS)
        if agent_elapsed_ms < 0:
            raise RuntimeError("TinyAgent timer produced an invalid latency")
    except Exception as exc:
        agent_state["status"] = "failed"
        agent_state["tinyagent_steps"] = getattr(exc, "num_of_steps", None)
        agent_state["tinyagent_run_id"] = getattr(exc, "run_id", None)
        agent_state["source_failures"].append(f"TinyAgent {type(exc).__name__}: {str(exc)[:240]}; not retried")
        if agent_state["discovery_latency_ms"] == 0:
            agent_state["discovery_latency_ms"] = round((time.perf_counter() - agent_started) * 1000)

    # Reuse actual TinyFetch outcomes to attribute verified jobs to every strategy
    # that discovered their URL, without fetching duplicate detail pages.
    for source in sources:
        for method in METHODS:
            state = methods[source["id"]][method]
            candidate_urls = set(method_candidates[method][source["id"]])
            verified_jobs = {verified_by_requested_url[url] for url in candidate_urls if url in verified_by_requested_url}
            state["verified_job_ids"] = sorted(verified_jobs)
            state["verified_job_urls"] = sorted(url for url in candidate_urls if url in verified_by_requested_url)
            if state["status"] in {"not_run", "not_run_by_authorized_scope"}:
                continue
            if state["status"] == "blocked":
                continue
            if state["detail_failures"] or state["source_failures"]:
                state["status"] = "partial" if state["status"] != "failed" or state["verified_job_ids"] else "failed"

    valid_by_method = {
        method: {url for source in sources for url in methods[source["id"]][method]["valid_posting_urls"]}
        for method in METHODS
    }
    verified_by_method = {
        method: {
            verified_by_requested_url[url]
            for source in sources
            for url in methods[source["id"]][method]["valid_posting_urls"]
            if url in verified_by_requested_url
        }
        for method in METHODS
    }
    overlap = {}
    for left_index, left in enumerate(METHODS):
        for right in METHODS[left_index + 1:]:
            overlap[f"{left}__{right}"] = {
                "shared_valid_posting_urls": sorted(valid_by_method[left] & valid_by_method[right]),
                "shared_verified_job_ids": sorted(verified_by_method[left] & verified_by_method[right]),
            }
    incremental = {}
    earlier: set[str] = set()
    for method in METHODS:
        current = verified_by_method[method]
        incremental[method] = {
            "standalone_verified_job_ids": sorted(current),
            "standalone_verified_vacancies": len(current),
            "incremental_verified_job_ids": sorted(current - earlier),
            "incremental_verified_vacancies": len(current - earlier),
        }
        earlier |= current

    usage_after = usage()
    usage_keys = ("tinysearch", "tinyfetch_urls", "jev_evaluations", "deepseek_planning", "deepseek_explanations", "tinyagent_runs")
    usage_delta = {key: max(0, int(usage_after.get(key, 0)) - int(usage_before.get(key, 0))) for key in usage_keys}
    estimated_cost_delta = round(max(0.0, float(usage_after.get("estimated_cost_usd", 0.0)) - float(usage_before.get("estimated_cost_usd", 0.0))), 8)
    reserved_cost_delta = round(max(0.0,
        sum(float(value) for value in usage_after.get("reserved_costs", {}).values())
        - sum(float(value) for value in usage_before.get("reserved_costs", {}).values())), 8)
    source_reports = []
    for source in sources:
        method_report = {}
        for method in METHODS:
            state = methods[source["id"]][method]
            method_report[method] = state
        source_reports.append({"id": source["id"], "name": source["name"], "url": source["url"], "methods": method_report})

    recommendation_candidates = [
        {key: value for key, value in record.items() if key in {"job_id", "url", "title", "company", "location", "source_id", "potential_relevance_terms"}}
        for record in verified_records.values() if record["potential_relevance_terms"]
    ]
    report = {
        "benchmark": manifest["benchmark"],
        "started_at": benchmark_started,
        "finished_at": _stamp(),
        "database": str(settings.database_path.relative_to(ROOT)) if settings.database_path.is_relative_to(ROOT) else str(settings.database_path),
        "source_count": len(sources),
        "sources": source_reports,
        "excluded_sources": manifest.get("excluded_sources", []),
        "discovery_method_order": [METHOD_A, METHOD_B, METHOD_C],
        "tinyagent_scope": {
            "source_id": "fpt_software",
            "runs_attempted": sum(state["tinyagent_runs"] for state in methods["fpt_software"].values()),
            "runs_allowed": 1,
            "requested_max_listing_pages": 2,
            "requested_max_postings": MAX_POSTINGS,
            "actual_steps": agent_state["tinyagent_steps"],
            "reported_step_cost_usd": (
                round(agent_state["tinyagent_steps"] * TINYAGENT_USD_PER_STEP, 6)
                if isinstance(agent_state["tinyagent_steps"], int) else None
            ),
            "run_id": agent_state.get("tinyagent_run_id"),
            "latency_ms": agent_state["discovery_latency_ms"],
            "status": agent_state["status"],
            "max_steps_parameter_sent": False,
            "default_max_billed_steps": TINYAGENT_MAX_BILLED_STEPS,
            "maximum_run_cost_usd": round(TINYAGENT_MAX_BILLED_STEPS * TINYAGENT_USD_PER_STEP, 3),
        },
        "acquisition_totals": {
            "discovered_urls_by_method": {method: sum(len(methods[source["id"]][method]["discovered_urls"]) for source in sources) for method in METHODS},
            "valid_posting_urls_by_method": {method: len(valid_by_method[method]) for method in METHODS},
            "standalone_and_incremental_verified": incremental,
            "overlap_between_methods": overlap,
            "unique_verified_vacancies": len(verified_records),
            "substantive_jd_extractions": sum(state["substantive_jd_extractions"] for source in sources for state in methods[source["id"]].values()),
            "substantive_jd_extraction_rate": round(
                sum(state["substantive_jd_extractions"] for source in sources for state in methods[source["id"]].values())
                / max(1, sum(state["detail_fetch_urls"] for source in sources for state in methods[source["id"]].values())), 3
            ),
            "unique_verified_jobs": sorted(verified_records.values(), key=lambda item: (item["source_id"], item["title"].casefold())),
            "verified_publication_dates": sum(1 for item in verified_records.values() if item.get("posted_at")),
            "publication_date_coverage": round(sum(1 for item in verified_records.values() if item.get("posted_at")) / len(verified_records), 3) if verified_records else None,
            "potentially_relevant_verified_vacancies_pending_jev": recommendation_candidates,
            "jev_recommendations": [],
            "jev_recommendations_note": "No live Jev calls were made: the previously authorized Jev request cap is exhausted. New vacancies remain pending the existing Jev matching path.",
            "tinyagent_only_verified_vacancies": sorted(
                [record for job_id, record in verified_records.items() if job_id in verified_by_method[METHOD_C] and job_id not in (verified_by_method[METHOD_A] | verified_by_method[METHOD_B])],
                key=lambda item: (item["source_id"], item["title"].casefold()),
            ),
            "deferred_candidate_urls_after_acquisition": sorted(set(global_candidates) - attempted_urls),
            "detail_failures": [
                {"source_id": source["id"], "method": method, **failure}
                for source in sources for method in METHODS
                for failure in methods[source["id"]][method]["detail_failures"]
            ],
            "total_detail_latency_ms": total_detail_latency_ms,
        },
        "provider_usage": {
            "ledger_before": usage_before,
            "ledger_after": usage_after,
            "ledger_delta": usage_delta,
            "estimated_cost_delta_usd": estimated_cost_delta,
            "reserved_cost_delta_usd": reserved_cost_delta,
            "conservative_cost_ceiling_delta_usd": round(estimated_cost_delta + reserved_cost_delta, 8),
            "tinysearch_max_usd_per_query": TINYSEARCH_MAX_USD_PER_REQUEST,
            "tinyfetch_max_usd_per_url": TINYFETCH_MAX_USD_PER_URL,
            "tinyagent_usd_per_step": TINYAGENT_USD_PER_STEP,
            "tinysearch_and_fetch_cost_basis": "conservative highest wallet rate displayed; Hobby rate may be $0",
        },
        "mcp_preflight_usage_outside_app_ledger": {
            "tinysearch_queries": 9,
            "tinyfetch_urls": 27,
            "conservative_cost_upper_bound_usd": round(9 * TINYSEARCH_MAX_USD_PER_REQUEST + 27 * TINYFETCH_MAX_USD_PER_URL, 3),
        },
        "direct_smartrecruiters_api_requests": 0,
        "direct_public_listing_api_requests": 0,
        "recall_claimed": False,
        "recall_note": "No verified reference inventory exists, so these bounded results do not establish recall.",
    }
    with connect() as conn:
        count = int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
        source_ids = {row[0] for row in conn.execute("SELECT id FROM sources")}
        expected_ids = {source["id"] for source in sources}
        if source_ids != expected_ids:
            raise RuntimeError("Source set changed during the acquisition benchmark")
        if count != len(verified_records):
            raise RuntimeError(f"Global registry has {count} verified rows but report has {len(verified_records)}")
        smart = conn.execute("SELECT COUNT(*) FROM jobs WHERE lower(job_url) LIKE '%smartrecruiters.com%' OR lower(external_namespace) LIKE '%smartrecruiters%' ").fetchone()[0]
        if smart:
            raise RuntimeError("SmartRecruiters vacancy found in the TinyFish-only registry")
    return _jsonable(report)


async def main_async(report_path: Path = REPORT_PATH) -> dict:
    report = await run_benchmark()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temp = report_path.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    temp.replace(report_path)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    args = parser.parse_args()
    if not settings.database_path.exists():
        raise FileNotFoundError("Set DATABASE_PATH to the prepared isolated benchmark database")
    init_db()
    report = asyncio.run(main_async(args.report))
    print(json.dumps({
        "report": str(args.report),
        "unique_verified_vacancies": report["acquisition_totals"]["unique_verified_vacancies"],
        "tinyagent_steps": report["tinyagent_scope"]["actual_steps"],
        "tinyagent_only_verified_vacancies": len(report["acquisition_totals"]["tinyagent_only_verified_vacancies"]),
        "provider_usage_delta": report["provider_usage"]["ledger_delta"],
        "conservative_cost_ceiling_delta_usd": report["provider_usage"]["conservative_cost_ceiling_delta_usd"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
