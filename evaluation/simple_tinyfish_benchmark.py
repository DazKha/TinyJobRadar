#!/usr/bin/env python3
"""Small standalone TinySearch/TinyFetch job benchmark.

This intentionally avoids the app, database, scheduler, Jev, DeepSeek, and
TinyAgent. Archive rechecks are kept separate from live discovery counts.
"""
from __future__ import annotations

import argparse
import asyncio
import html
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings  # noqa: E402
from providers.tinyfish import TinyFishClient  # noqa: E402
from validation_budget import remaining, usage  # noqa: E402

OUT = ROOT / "evaluation" / "tinyfish_back_to_basics"
RAW = OUT / "raw"
ARCHIVE_INPUT = OUT / "archive_revalidation_candidates.json"
LISTING_INPUT = OUT / "source_listings.json"
RESULT_PATH = OUT / "benchmark_results.json"
COMPARISON_RESULT_PATH = OUT / "strategy_comparison_results.json"

QUERY_STRATEGIES = {
    "A_english": [
        {"query": "AI Engineer Fresher Ho Chi Minh", "language": "en"},
        {"query": "AI Intern HCMC", "language": "en"},
        {"query": "Junior LLM Engineer Vietnam", "language": "en"},
    ],
    "B_vietnamese": [
        {"query": "Thực tập sinh AI Hồ Chí Minh", "language": "vi"},
        {"query": "Tuyển dụng AI Engineer Hồ Chí Minh", "language": "vi"},
        {"query": "Lập trình viên Backend Hồ Chí Minh", "language": "vi"},
    ],
    "C_broad_role_location": [
        {"query": "AI Engineer Ho Chi Minh", "language": "en"},
        {"query": "Backend Developer Ho Chi Minh", "language": "en"},
        {"query": "Software Engineer HCMC", "language": "en"},
        {"query": "AI Automation Engineer Vietnam", "language": "en"},
    ],
    "D_domain_restricted": [
        {"query": "AI Engineer Ho Chi Minh", "language": "en", "include_domains": ["topcv.vn"]},
        {"query": "AI Engineer Vietnam", "language": "en", "include_domains": ["jobsgo.vn"]},
        {"query": "Backend Developer Ho Chi Minh", "language": "en", "include_domains": ["vietnamworks.com"]},
        {"query": "AI Engineer HCMC", "language": "en", "include_domains": ["glints.com"]},
    ],
}

ROLE_TERMS = (
    "ai", "llm", "genai", "agent", "automation", "backend", "back-end",
    "software engineer", "software developer", "product engineer", "technical consultant",
    "consultant", "python", "machine learning",
)
LOCATION_TERMS = ("ho chi minh", "hcmc", "hồ chí minh", "vietnam", "remote")
SENIORITY_TERMS = ("intern", "internship", "fresher", "junior", "associate")
TRACKING_KEYS = {
    "fbclid", "gclid", "placement", "qs", "searchtype", "sortby",
    "ta_source", "u_sr_id", "traceinfo", "utm_referrer",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def canonical_url(value: str) -> str | None:
    try:
        parts = urlsplit(value.strip())
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return None
        host = parts.hostname.lower().removeprefix("www.")
        if host == "smartrecruiters.com" or host.endswith(".smartrecruiters.com"):
            return None
        path = re.sub(r"/{2,}", "/", parts.path or "/").rstrip("/") or "/"
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                 if k.casefold() not in TRACKING_KEYS and not k.casefold().startswith("utm_")]
        return urlunsplit((parts.scheme.lower(), host, path, urlencode(query), ""))
    except (TypeError, ValueError):
        return None


def excluded(title: str, company: str, url: str, snippet: str = "") -> bool:
    return "bosch" in f"{title} {company} {url} {snippet}".casefold() or "smartrecruiters" in url.casefold()


def relevance(title: str, snippet: str, url: str) -> int:
    value = f"{title} {snippet} {url}".casefold()
    return sum(bool(re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", value)) for term in ROLE_TERMS)


def individual_posting_url(url: str) -> bool:
    path = urlsplit(url).path.strip("/").casefold()
    if not path or path in {"job", "jobs", "career", "careers", "job-search", "jobs-search", "ai-kv", "it-jobs"}:
        return False
    segments = path.split("/")
    last = segments[-1]
    if last.endswith(("-jv", "-jd")) or re.search(r"(?:^|[-_/])\d{5,}(?:$|[-_/])", last):
        return True
    return any(part in {"job", "jobs", "detail", "chi-tiet", "viec-lam"} for part in segments[:-1])


def listing_candidates(listing: dict, page: dict) -> tuple[list[dict], int]:
    links = page.get("links", []) if isinstance(page, dict) else []
    found = []
    for position, value in enumerate(links):
        original = str(value or "").strip()
        job_url = canonical_url(original)
        if not job_url or excluded("", str(listing.get("source") or ""), job_url):
            continue
        slug = urlsplit(job_url).path.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
        if relevance(slug, "", job_url) == 0 or not individual_posting_url(job_url):
            continue
        found.append({"canonical_url": job_url, "original_url": original, "title": None,
                      "snippet": "URL extracted from public listing", "source": listing.get("source"),
                      "priority": relevance(slug, "", job_url), "rank": position,
                      "origin": "tinyfetch_listing", "strategy": "E_tinyfetch_listing"})
    return found, len(links)


def search_results(response: dict, strategy: str, query: str) -> list[dict]:
    results = response.get("results", []) if isinstance(response, dict) else []
    out = []
    for item in results:
        title = str(item.get("title") or "").strip()
        snippet = str(item.get("snippet") or "").strip()
        url = str(item.get("url") or "").strip()
        canonical = canonical_url(url)
        if not canonical or excluded(title, "", canonical, snippet) or not individual_posting_url(canonical):
            continue
        score = relevance(title, snippet, canonical)
        if score == 0:
            continue
        out.append({
            "canonical_url": canonical,
            "original_url": url,
            "title": title or None,
            "snippet": snippet,
            "strategy": strategy,
            "query": query,
            "rank": item.get("position"),
            "priority": score + (2 if any(t in title.casefold() for t in SENIORITY_TERMS) else 0)
                       + (1 if any(t in f"{title} {snippet} {url}".casefold() for t in LOCATION_TERMS) else 0),
        })
    return out


def page_text(page: dict) -> str:
    content = page.get("content") or page.get("markdown") or page.get("text") or ""
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    content = html.unescape(re.sub(r"<[^>]+>", " ", content))
    return re.sub(r"\s+", " ", content).strip()


def explicit_posting_date(text: str) -> str | None:
    patterns = (
        r"(?:post(?:ed)?\s*date|published\s*date|date\s*posted)\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})",
        r"(?:ngày\s*đăng|đăng\s*ngày)\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return match.group(1)
    return None


def normalize_detail(candidate: dict, page: dict | None, error: dict | None) -> dict:
    if not page:
        return {**candidate, "fetch_status": "failed", "fetch_error": error, "jd_text": ""}
    text = page_text(page)
    title = candidate.get("title") or page.get("title") or page.get("page_title")
    has_jd_section = bool(re.search(
        r"responsibilit|what you(?:'|’)ll do|job description|mô tả công việc|trách nhiệm|nhiệm vụ|yêu cầu công việc|qualifications",
        text, re.I,
    ))
    return {
        **candidate,
        "fetch_status": "fetched",
        "final_url": page.get("final_url") or page.get("url") or candidate.get("original_url"),
        "title": title,
        "company": candidate.get("company"),
        "location": candidate.get("location"),
        "posting_date_evidence": explicit_posting_date(text),
        "tinyfetch_page_published_date": page.get("published_date"),
        "page_title": page.get("title") or page.get("page_title"),
        "jd_characters": len(text),
        "has_jd_section_heading": has_jd_section,
        "jd_text": text,
        "fetch_error": None,
    }


def merge_candidates(target: dict[str, dict], incoming: list[dict], method: str) -> None:
    for item in incoming:
        key = item["canonical_url"]
        current = target.get(key)
        if current is None:
            current = {**item, "methods": [method], "strategies": [item["strategy"]] if item.get("strategy") else []}
            target[key] = current
            continue
        if method not in current["methods"]:
            current["methods"].append(method)
        strategy = item.get("strategy")
        if strategy and strategy not in current["strategies"]:
            current["strategies"].append(strategy)
        if not current.get("title") and item.get("title"):
            current["title"] = item["title"]
        if len(item.get("snippet") or "") > len(current.get("snippet") or ""):
            current["snippet"] = item["snippet"]
        current["priority"] = max(current.get("priority", 0), item.get("priority", 0))


async def fetch_batches(client: TinyFishClient, candidates: list[dict], *, label: str) -> list[dict]:
    output = []
    for start in range(0, len(candidates), 10):
        batch = candidates[start:start + 10]
        begun = time.perf_counter()
        response = await client.fetch([x["original_url"] for x in batch], live=True, format="markdown")
        latency = round((time.perf_counter() - begun) * 1000)
        raw_path = RAW / f"{label}_fetch_{start // 10 + 1:02d}.json"
        write_json(raw_path, {"captured_at": now_iso(), "input": batch, "latency_ms": latency, "response": response})
        by_url = {canonical_url(str(page.get("url") or page.get("final_url") or "")): page
                  for page in response.get("results", []) if isinstance(page, dict)}
        err_by_url = {canonical_url(str(err.get("url") or "")): err
                      for err in response.get("errors", []) if isinstance(err, dict)}
        for candidate in batch:
            output.append(normalize_detail(candidate, by_url.get(candidate["canonical_url"]), err_by_url.get(candidate["canonical_url"])))
    return output


async def run_archive_revalidation(max_details: int) -> dict:
    candidates = json.loads(ARCHIVE_INPUT.read_text())
    unique: dict[str, dict] = {}
    for item in candidates:
        url = str(item.get("original_url") or item.get("url") or "")
        canonical = canonical_url(url)
        if not canonical or excluded(str(item.get("title") or ""), str(item.get("company") or ""), canonical):
            continue
        item = {**item, "canonical_url": canonical, "original_url": url, "origin": "archive_revalidation"}
        unique.setdefault(canonical, item)
    selected = sorted(unique.values(), key=lambda x: (-int(x.get("priority", 0)), x["canonical_url"]))[:max_details]
    before = usage()
    details = await fetch_batches(TinyFishClient(), selected, label="archive_revalidation")
    after = usage()
    report = {
        "benchmark": "tinyfish_back_to_basics_archive_revalidation",
        "captured_at": now_iso(),
        "discovery_counts_as_success": False,
        "input_candidates": len(candidates),
        "unique_candidate_urls": len(unique),
        "detail_urls_attempted": len(selected),
        "details": details,
        "provider_usage_before": before,
        "provider_usage_after": after,
        "provider_usage_delta": {k: after.get(k, 0) - before.get(k, 0) for k in ("tinysearch", "tinyfetch_urls")},
    }
    write_json(RESULT_PATH, report)
    return report


async def run_discovery(max_details: int) -> dict:
    if remaining("tinysearch") <= 0:
        raise RuntimeError("TinySearch allowance is exhausted; discovery is skipped before making a request")
    before = usage()
    client = TinyFishClient()
    candidates: dict[str, dict] = {}
    strategy_counts: dict[str, dict] = {}
    all_search_results = 0
    queries_run = 0
    for strategy, queries in QUERY_STRATEGIES.items():
        stats = strategy_counts[strategy] = {"queries": 0, "search_results": 0, "unique_candidate_urls": 0, "duplicate_result_urls": 0}
        strategy_urls: set[str] = set()
        for index, spec in enumerate(queries, start=1):
            if remaining("tinysearch") <= 0:
                stats["budget_exhausted_before_remaining_queries"] = len(queries) - index + 1
                break
            params = {k: spec[k] for k in ("include_domains", "language") if k in spec}
            started = time.perf_counter()
            response = await client.search(spec["query"], location="VN", **params)
            latency = round((time.perf_counter() - started) * 1000)
            raw_file = RAW / f"search_{strategy}_{index:02d}.json"
            write_json(raw_file, {"captured_at": now_iso(), "strategy": strategy, "request": spec, "latency_ms": latency, "response": response})
            raw_results = response.get("results", []) if isinstance(response, dict) else []
            results = search_results(response, strategy, spec["query"])
            stats["queries"] += 1
            stats["search_results"] += len(raw_results)
            all_search_results += len(raw_results)
            queries_run += 1
            stats["duplicate_result_urls"] += sum(1 for item in results if item["canonical_url"] in candidates or item["canonical_url"] in strategy_urls)
            strategy_urls.update(item["canonical_url"] for item in results)
            merge_candidates(candidates, results, "tinysearch")
            stats["unique_candidate_urls"] = len(strategy_urls)

    listings = json.loads(LISTING_INPUT.read_text()) if LISTING_INPUT.exists() else []
    listing_metrics = []
    listing_candidates: dict[str, dict] = {}
    for index, listing in enumerate(listings, start=1):
        canonical = canonical_url(listing["url"])
        if not canonical or excluded(listing.get("source", ""), "", canonical):
            continue
        started = time.perf_counter()
        response = await client.fetch([listing["url"]], live=True, format="markdown")
        latency = round((time.perf_counter() - started) * 1000)
        write_json(RAW / f"listing_{index:02d}.json", {"captured_at": now_iso(), "source": listing, "latency_ms": latency, "response": response})
        pages = response.get("results", []) if isinstance(response, dict) else []
        page = pages[0] if pages else {}
        links = page.get("links", []) if isinstance(page, dict) else []
        found = []
        for position, url in enumerate(links):
            value = str(url or "").strip()
            item_url = canonical_url(value)
            if not item_url or excluded("", listing.get("source", ""), item_url):
                continue
            tail = urlsplit(item_url).path.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
            # Keep this broad: it's only a shortlist for TinyFetch JD verification.
            if relevance(tail, "", item_url) == 0 or not individual_posting_url(item_url):
                continue
            found.append({"canonical_url": item_url, "original_url": value, "title": None,
                          "snippet": "URL extracted from public listing", "source": listing.get("source"),
                          "priority": relevance(tail, "", item_url), "rank": position, "origin": "tinyfetch_listing"})
        before_n = len(listing_candidates)
        merge_candidates(listing_candidates, found, "tinyfetch_listing")
        listing_metrics.append({"source": listing.get("source"), "listing_url": listing["url"],
                                "links_returned": len(links), "valid_relevant_posting_urls": len(found),
                                "unique_relevant_posting_urls": len(listing_candidates) - before_n, "latency_ms": latency})

    for key, value in listing_candidates.items():
        current = candidates.get(key)
        if current:
            current["methods"].append("tinyfetch_listing")
        else:
            candidates[key] = value
    selected = sorted(candidates.values(), key=lambda x: (-int(x.get("priority", 0)), x["canonical_url"]))[:max_details]
    details = await fetch_batches(client, selected, label="discovery_details") if selected else []
    after = usage()
    report = {
        "benchmark": "tinyfish_back_to_basics",
        "captured_at": now_iso(),
        "search_planning": "disabled",
        "tinyagent_runs": 0,
        "excluded_sources": ["Bosch", "SmartRecruiters"],
        "strategy_metrics": strategy_counts,
        "total_search_results": all_search_results,
        "search_queries_run": queries_run,
        "global_unique_candidate_urls": len(candidates),
        "globally_deduplicated_candidates": selected,
        "listing_metrics": listing_metrics,
        "detail_urls_attempted": len(details),
        "details": details,
        "provider_usage_before": before,
        "provider_usage_after": after,
        "provider_usage_delta": {k: after.get(k, 0) - before.get(k, 0) for k in ("tinysearch", "tinyfetch_urls")},
    }
    write_json(RESULT_PATH, report)
    return report


async def run_listing_discovery(max_details: int) -> dict:
    """Run the TinyFetch-listing strategy alone; useful when Search has no allowance."""
    listings = json.loads(LISTING_INPUT.read_text())
    before = usage()
    listing_metrics = []
    candidates: dict[str, dict] = {}
    client = TinyFishClient()
    listings = [item for item in listings
                if canonical_url(str(item.get("url") or ""))
                and not excluded(str(item.get("source") or ""), "", str(item.get("url") or ""))]
    if len(listings) > 10:
        raise ValueError("TinyFetch listing stage accepts at most 10 source listing URLs per run")
    started = time.perf_counter()
    response = await client.fetch([str(item["url"]) for item in listings], live=True, format="markdown") if listings else {"results": [], "errors": []}
    latency = round((time.perf_counter() - started) * 1000)
    write_json(RAW / "listing_pages.json", {"captured_at": now_iso(), "sources": listings, "latency_ms": latency, "response": response})
    pages_by_url = {}
    for page in response.get("results", []) if isinstance(response, dict) else []:
        if not isinstance(page, dict):
            continue
        for raw_url in (page.get("url"), page.get("final_url")):
            key = canonical_url(str(raw_url or ""))
            if key:
                pages_by_url[key] = page
    errors = response.get("errors", []) if isinstance(response, dict) else []
    errors_by_url = {canonical_url(str(e.get("url") or "")): e for e in errors if isinstance(e, dict)}
    for listing in listings:
        url = str(listing["url"])
        canonical = canonical_url(url)
        page = pages_by_url.get(canonical, {})
        found, link_count = listing_candidates(listing, page)
        before_count = len(candidates)
        merge_candidates(candidates, found, "tinyfetch_listing")
        listing_metrics.append({"source": listing.get("source"), "listing_url": url,
                                "search_results": None, "listing_links": link_count,
                                "valid_individual_posting_urls": len(found),
                                "unique_posting_urls": len(candidates) - before_count,
                                "shared_batch_latency_ms": latency,
                                "error": errors_by_url.get(canonical)})
    selected = sorted(candidates.values(), key=lambda x: (-int(x.get("priority", 0)), x["canonical_url"]))[:max_details]
    details = await fetch_batches(client, selected, label="listing_details") if selected else []
    after = usage()
    report = {
        "benchmark": "tinyfish_back_to_basics_listing_only",
        "captured_at": now_iso(),
        "search_planning": "disabled",
        "tinyagent_runs": 0,
        "excluded_sources": ["Bosch", "SmartRecruiters"],
        "strategy": "E_tinyfetch_listing",
        "listing_url_count": len(listings),
        "listing_batch_latency_ms": latency,
        "listing_errors": errors,
        "listing_metrics": listing_metrics,
        "globally_unique_posting_urls": len(candidates),
        "detail_urls_attempted": len(details),
        "details": details,
        "provider_usage_before": before,
        "provider_usage_after": after,
        "provider_usage_delta": {k: after.get(k, 0) - before.get(k, 0) for k in ("tinysearch", "tinyfetch_urls")},
    }
    write_json(RESULT_PATH, report)
    return report


def pending_listing_rank(candidate: dict) -> tuple[int, str]:
    """Prioritize engineering and early-career listing leads for detail fetch."""
    path = unquote(urlsplit(candidate["canonical_url"]).path).casefold().replace("_", "-")
    score = int(candidate.get("priority", 0)) * 2
    for term, weight in (
        ("ai-engineer", 8), ("llm", 7), ("agentic-ai", 6), ("ai-developer", 6),
        ("backend", 4), ("software-engineer", 4), ("automation", 3),
        ("intern", 5), ("fresher", 5), ("junior", 5), ("associate", 3),
        ("ho-chi-minh", 3), ("hcmc", 3), ("tphcm", 3), ("remote", 2),
    ):
        if term in path:
            score += weight
    for term in ("senior", "expert", "lead", "manager", "truong-phong"):
        if term in path:
            score -= 4
    for term in ("marketing", "content", "video", "sales", "designer", "photo", "product-owner", "admin"):
        if term in path:
            score -= 8
    return (-score, candidate["canonical_url"])


async def run_strategy_comparison(max_details: int) -> dict:
    """Run A–D, merge saved E leads, then globally deduplicate before detail fetch."""
    if not remaining("tinysearch"):
        raise RuntimeError("TinySearch allowance is exhausted; no search request was made")
    replay_path = OUT / "listing_replay.json"
    if not replay_path.exists():
        raise SystemExit("Run offline-replay-listings first to recover saved listing candidates")

    before = usage()
    client = TinyFishClient()
    pending_report = json.loads(replay_path.read_text())
    pending_raw = pending_report.get("candidate_urls_not_previously_fetched", [])
    pending: dict[str, dict] = {}
    for item in pending_raw:
        canonical = canonical_url(str(item.get("canonical_url") or item.get("original_url") or ""))
        original = str(item.get("original_url") or canonical or "")
        if not canonical or excluded(str(item.get("title") or ""), str(item.get("source") or ""), canonical):
            continue
        pending.setdefault(canonical, {**item, "canonical_url": canonical, "original_url": original,
                                       "strategy": "E_tinyfetch_listing", "origin": "tinyfetch_listing"})

    previous = json.loads(RESULT_PATH.read_text()) if RESULT_PATH.exists() else {}
    previously_verified = {
        canonical_url(str(item.get("canonical_url") or item.get("final_url") or ""))
        for item in previous.get("details", [])
        if canonical_url(str(item.get("canonical_url") or item.get("final_url") or ""))
    }

    candidates: dict[str, dict] = {}
    for item in pending.values():
        merge_candidates(candidates, [item], "tinyfetch_listing")
    search_seen: set[str] = set()
    strategy_metrics: dict[str, dict] = {}
    query_metrics = []
    total_search_results = 0
    total_search_candidates = 0
    for strategy, queries in QUERY_STRATEGIES.items():
        stats = strategy_metrics[strategy] = {
            "queries_run": 0,
            "total_search_results": 0,
            "valid_individual_posting_urls": 0,
            "unique_candidate_urls": 0,
            "duplicate_candidate_urls": 0,
            "overlap_with_listing_or_prior_search": 0,
        }
        strategy_urls: set[str] = set()
        for index, spec in enumerate(queries, start=1):
            if not remaining("tinysearch"):
                stats["budget_exhausted_before_remaining_queries"] = len(queries) - index + 1
                break
            params = {k: spec[k] for k in ("include_domains", "language") if k in spec}
            started = time.perf_counter()
            response = await client.search(spec["query"], location="VN", **params)
            latency = round((time.perf_counter() - started) * 1000)
            raw_file = RAW / f"search_{strategy}_{index:02d}.json"
            write_json(raw_file, {"captured_at": now_iso(), "strategy": strategy,
                                  "request": spec, "latency_ms": latency, "response": response})
            raw_results = response.get("results", []) if isinstance(response, dict) else []
            normalized = search_results(response, strategy, spec["query"])
            stats["queries_run"] += 1
            stats["total_search_results"] += len(raw_results)
            stats["valid_individual_posting_urls"] += len(normalized)
            total_search_results += len(raw_results)
            total_search_candidates += len(normalized)
            duplicates = 0
            overlaps = 0
            for item in normalized:
                url = item["canonical_url"]
                if url in candidates or url in search_seen:
                    duplicates += 1
                    overlaps += 1
                strategy_urls.add(url)
                search_seen.add(url)
                merge_candidates(candidates, [item], "tinysearch")
            stats["duplicate_candidate_urls"] += duplicates
            stats["overlap_with_listing_or_prior_search"] += overlaps
            stats["unique_candidate_urls"] = len(strategy_urls)
            query_metrics.append({
                "strategy": strategy,
                "query": spec["query"],
                "language": spec.get("language", "en"),
                "include_domains": spec.get("include_domains", []),
                "total_search_results": len(raw_results),
                "valid_individual_posting_urls": len(normalized),
                "duplicate_candidate_urls": duplicates,
                "latency_ms": latency,
                "raw_file": str(raw_file.relative_to(ROOT)),
            })

    pending_urls = set(pending)
    fresh_search = [item for key, item in candidates.items()
                    if key not in pending_urls and key not in previously_verified
                    and "tinysearch" in item.get("methods", [])]
    fresh_search.sort(key=lambda item: (-int(item.get("priority", 0)), item["canonical_url"]))
    pending_ordered = sorted(pending.values(), key=pending_listing_rank)
    fetch_allowance = remaining("tinyfetch_urls")
    detail_limit = min(max_details, fetch_allowance)
    selected = (pending_ordered + fresh_search)[:detail_limit]
    details = await fetch_batches(client, selected, label="strategy_comparison_details") if selected else []
    after = usage()
    result = {
        "benchmark": "tinyfish_back_to_basics_strategy_comparison",
        "captured_at": now_iso(),
        "search_planning": "disabled",
        "tinyagent_runs": 0,
        "excluded_sources": ["Bosch", "SmartRecruiters"],
        "search_queries_run": sum(row["queries_run"] for row in strategy_metrics.values()),
        "total_search_results": total_search_results,
        "valid_search_candidate_occurrences": total_search_candidates,
        "unique_search_candidate_urls": len(search_seen),
        "search_candidates_matching_pending_listing_urls": len(search_seen & pending_urls),
        "search_candidates_matching_previously_verified_urls": len(search_seen & previously_verified),
        "strategy_metrics": strategy_metrics,
        "query_metrics": query_metrics,
        "pending_listing_candidates": len(pending),
        "pending_listing_candidates_selected": min(len(pending_ordered), detail_limit),
        "new_search_candidates_selected": max(0, len(selected) - min(len(pending_ordered), detail_limit)),
        "globally_unique_candidates_before_fetch": len(candidates),
        "globally_deduplicated_candidates": sorted(candidates.values(), key=lambda item: item["canonical_url"]),
        "detail_urls_attempted": len(selected),
        "unique_unverified_candidate_urls_not_fetched": max(
            0, sum(1 for key in candidates if key not in previously_verified) - len(selected)
        ),
        "details": details,
        "provider_usage_before": before,
        "provider_usage_after": after,
        "provider_usage_delta": {k: after.get(k, 0) - before.get(k, 0)
                                  for k in ("tinysearch", "tinyfetch_urls")},
    }
    write_json(COMPARISON_RESULT_PATH, result)
    return result


def run_listing_replay() -> dict:
    """Replay the saved listing response through the current URL normalizer; no calls."""
    raw_file = RAW / "listing_pages.json"
    raw = json.loads(raw_file.read_text())
    pages_by_url = {}
    for page in raw.get("response", {}).get("results", []):
        for raw_url in (page.get("url"), page.get("final_url")):
            key = canonical_url(str(raw_url or ""))
            if key:
                pages_by_url[key] = page
    candidates: dict[str, dict] = {}
    metrics = []
    for listing in raw.get("sources", []):
        key = canonical_url(str(listing.get("url") or ""))
        found, link_count = listing_candidates(listing, pages_by_url.get(key, {}))
        old_count = len(candidates)
        merge_candidates(candidates, found, "tinyfetch_listing")
        metrics.append({"source": listing.get("source"), "listing_url": listing.get("url"),
                        "listing_links": link_count, "valid_individual_posting_urls": len(found),
                        "unique_individual_posting_urls": len(candidates) - old_count})
    prior = json.loads(RESULT_PATH.read_text()) if RESULT_PATH.exists() else {}
    fetched = {
        canonical_url(str(item.get("canonical_url") or item.get("final_url") or item.get("original_url") or ""))
        for item in prior.get("details", [])
        if canonical_url(str(item.get("canonical_url") or item.get("final_url") or item.get("original_url") or ""))
    }
    report = {
        "mode": "offline_replay_from_saved_tinyfetch_output",
        "provider_calls": 0,
        "replayed_at": now_iso(),
        "source_metrics": metrics,
        "total_listing_links": sum(item["listing_links"] for item in metrics),
        "global_unique_candidate_urls": len(candidates),
        "candidate_urls_not_previously_fetched": [item for key, item in candidates.items() if key not in fetched],
    }
    write_json(OUT / "listing_replay.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("discovery", "listing-discovery", "archive-revalidation", "offline-replay-listings", "strategy-comparison"))
    parser.add_argument("--max-details", type=int, default=30)
    args = parser.parse_args()
    if args.mode == "offline-replay-listings":
        if not (RAW / "listing_pages.json").exists():
            raise SystemExit("No saved TinyFetch listing response to replay")
        report = run_listing_replay()
        print(json.dumps({k: v for k, v in report.items() if k != "candidate_urls_not_previously_fetched"}, indent=2))
        return
    if not settings.live_validation_mode:
        raise SystemExit("Set LIVE_VALIDATION_MODE=true so the existing provider ledger guards every request")
    if not settings.tinyfish_api_key:
        raise SystemExit("TINYFISH_API_KEY is not configured")
    if args.mode == "archive-revalidation" and not ARCHIVE_INPUT.exists():
        raise SystemExit(f"Missing archive revalidation input: {ARCHIVE_INPUT}")
    if args.mode in {"discovery", "listing-discovery"} and not LISTING_INPUT.exists():
        raise SystemExit(f"Missing public listing input: {LISTING_INPUT}")
    if args.mode == "listing-discovery" and remaining("tinyfetch_urls") <= 0:
        raise SystemExit("TinyFetch URL allowance is exhausted; no listing request was made")
    if args.mode == "strategy-comparison" and remaining("tinyfetch_urls") <= 0:
        raise SystemExit("TinyFetch URL allowance is exhausted; no detail requests were made")
    runners = {"archive-revalidation": run_archive_revalidation,
               "listing-discovery": run_listing_discovery,
               "discovery": run_discovery,
               "strategy-comparison": run_strategy_comparison}
    report = asyncio.run(runners[args.mode](args.max_details))
    print(json.dumps({k: report[k] for k in report if k not in {"details", "globally_deduplicated_candidates"}}, indent=2))


if __name__ == "__main__":
    main()
