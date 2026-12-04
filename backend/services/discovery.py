from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

from providers.tinyfish import TinyFishClient
from services.identity import canonicalize_url, validate_public_url


def _recent_search_hint(title: str, snippet: str) -> bool:
    """A snippet-only queue priority hint; never persisted as posting-date evidence."""
    text = f"{title} {snippet}"
    folded = text.casefold()
    if re.search(r"(?:posted|published|ngày đăng|đăng tuyển)\s*(?:today|yesterday|hôm nay|hôm qua)", folded, re.I):
        return True
    relative = re.search(r"(?:posted|published|ngày đăng|đăng tuyển)\s*(\d+)\s+(days?|weeks?|ngày|tuần)\s+(?:ago|trước)", folded, re.I)
    if relative:
        amount = int(relative.group(1))
        unit = relative.group(2).casefold()
        return amount <= (4 if unit.startswith(("week", "tuần")) else 30)
    return False


def _domain_query(source: dict, terms: list[str], preferences: dict, location_aliases: list[str], seniority_aliases: list[str]) -> tuple[str, list[str]]:
    domain = TinyFishClient.domain_for(source["url"])
    locations = location_aliases or preferences.get("location", []) or ["Vietnam"]
    seniority = seniority_aliases or preferences.get("seniority", [])
    location = " OR ".join(dict.fromkeys(value.strip() for value in locations[:3] if value.strip()))
    seniority_text = " OR ".join(dict.fromkeys(value.strip() for value in seniority[:3] if value.strip()))
    company = source["name"] if source["source_type"] == "company" else ""
    company = " ".join(token for token in company.split() if token.casefold() not in {"career", "careers", "jobs", "job", "company", "board"})
    role_terms = " OR ".join(f'"{term}"' for term in terms[:8])
    parts = [role_terms, location, seniority_text]
    parts.append(f'"{company}" jobs careers {domain}' if company else domain)
    return " ".join(part for part in parts if part), [domain]


def _company_source_markers(source: dict) -> list[str]:
    if source.get("source_type") != "company":
        return []
    name = re.sub(r"(?i)\b(careers?|jobs?|job board|company|website)\b", " ", source.get("name", ""))
    return [token.casefold() for token in re.findall(r"[\w]+", name) if len(token) >= 3]


def _matches_company_source(source: dict, title: str, snippet: str, url: str) -> bool:
    markers = _company_source_markers(source)
    return not markers or all(marker in f"{title} {snippet} {url}".casefold() for marker in markers)


def build_queries(source: dict, preferences: dict, plan) -> list[tuple[str, list[str] | None, str, list[str]]]:
    """Keep one deterministic baseline query and add one separately measurable plan expansion."""
    roles = [value.strip() for value in preferences.get("roles", []) if value.strip()]
    work = (preferences.get("desired_work") or "").casefold()
    adjacent = []
    if any(word in work for word in ("llm", "agent", "rag", "genai", "ai ")):
        adjacent.extend(["AI Engineer", "LLM Engineer", "Machine Learning Engineer"])
    if any(word in work for word in ("backend", "api", "service", "python")):
        adjacent.extend(["Backend Engineer", "Software Engineer", "Platform Engineer"])
    if not adjacent:
        adjacent = ["Software Engineer", "Backend Engineer", "Product Engineer"]
    deterministic = list(dict.fromkeys(roles[:5] + adjacent[:3])) or ["Software Engineer", "Backend Engineer"]
    baseline, domains = _domain_query(source, deterministic, preferences, preferences.get("location", []), preferences.get("seniority", []))
    output = [(baseline, domains, "deterministic", deterministic)]

    planned = [keyword.strip() for group in getattr(plan, "role_groups", []) for keyword in getattr(group, "keywords", []) if keyword and keyword.strip()]
    deterministic_norm = {" ".join(term.casefold().split()) for term in deterministic}
    complement = list(dict.fromkeys(term for term in planned if " ".join(term.casefold().split()) not in deterministic_norm))
    # Planner output expands terms and optional locale aliases, but Python keeps the watched domain fixed.
    plan_locations = [value for value in getattr(plan, "location_aliases", []) if value]
    plan_seniority = [value for value in getattr(plan, "seniority_aliases", []) if value]
    if complement:
        query, plan_domains = _domain_query(source, complement[:8], preferences, plan_locations, plan_seniority)
        output.append((query, plan_domains, "planner_complement", complement[:8]))
    return output[:2]


async def discover(source: dict, preferences: dict, plan, client: TinyFishClient, semaphore: asyncio.Semaphore) -> tuple[list[dict], list[str], int, dict]:
    candidates: dict[str, dict] = {}
    errors: list[str] = []
    query_count = 0
    result_count = 0
    rejected_results = 0
    duplicate_results = 0
    query_metrics: list[dict] = []
    for query, domains, query_class, terms in build_queries(source, preferences, plan):
        metric = {"class": query_class, "terms": terms, "results": 0, "valid_urls": 0, "unique_urls": 0, "duplicates": 0, "rejected": 0, "latency_ms": 0}
        before = asyncio.get_running_loop().time()
        try:
            query_count += 1
            async with semaphore:
                response = await client.search(query, include_domains=domains)
            metric["latency_ms"] = round((asyncio.get_running_loop().time() - before) * 1000)
            results = response.get("results", [])
            metric["results"] = len(results)
            result_count += len(results)
            seen_in_query: set[str] = set()
            for result in results:
                raw_url = result.get("url") or ""
                try:
                    public_url = validate_public_url(raw_url)
                    canonical = canonicalize_url(public_url)
                except ValueError:
                    rejected_results += 1
                    metric["rejected"] += 1
                    continue
                host = (urlsplit(canonical).hostname or "").lower()
                source_host = TinyFishClient.domain_for(source["url"])
                if not (host == source_host or host.endswith("." + source_host)):
                    rejected_results += 1
                    metric["rejected"] += 1
                    continue
                title = (result.get("title") or "").strip()
                snippet = (result.get("snippet") or "").strip()
                if not _matches_company_source(source, title, snippet, raw_url):
                    rejected_results += 1
                    metric["rejected"] += 1
                    continue
                if not _looks_like_posting(title, raw_url, snippet):
                    rejected_results += 1
                    metric["rejected"] += 1
                    continue
                metric["valid_urls"] += 1
                if canonical in seen_in_query:
                    duplicate_results += 1
                    metric["duplicates"] += 1
                    continue
                seen_in_query.add(canonical)
                item = candidates.get(canonical)
                if item is None:
                    item = candidates[canonical] = {
                        "canonical_url": canonical, "original_url": public_url,
                        "title": title, "snippet": snippet, "source_ids": set(),
                        "query_classes": set(), "query_terms": {}, "rank": len(candidates),
                        "query_classes_by_source": {},
                        "recent_hint": _recent_search_hint(title, snippet),
                    }
                    metric["unique_urls"] += 1
                else:
                    duplicate_results += 1
                    metric["duplicates"] += 1
                item["source_ids"].add(source["id"])
                item["query_classes"].add(query_class)
                item["query_terms"].setdefault(query_class, terms)
                item["query_classes_by_source"].setdefault(source["id"], set()).add(query_class)
                item["recent_hint"] = item.get("recent_hint", False) or _recent_search_hint(title, snippet)
        except Exception as exc:
            metric["latency_ms"] = round((asyncio.get_running_loop().time() - before) * 1000)
            errors.append(f"{exc.__class__.__name__}: {str(exc)[:220]}")
        query_metrics.append(metric)
    diagnostics = {
        "search_result_count": result_count,
        "valid_posting_urls": len(candidates),
        "rejected_results": rejected_results,
        "duplicate_result_count": duplicate_results,
        "duplicate_result_ratio": duplicate_results / result_count if result_count else 0.0,
        "rejection_ratio": rejected_results / result_count if result_count else 0.0,
        "queries": query_metrics,
        "deterministic_valid_urls": sum(item["unique_urls"] for item in query_metrics if item["class"] == "deterministic"),
        "planner_valid_urls": sum(item["unique_urls"] for item in query_metrics if item["class"] == "planner_complement"),
        "planner_only_leads": sum(1 for item in candidates.values() if item["query_classes"] == {"planner_complement"}),
    }
    output = []
    for value in candidates.values():
        output.append({
            **value,
            "source_ids": sorted(value["source_ids"]),
            "query_classes": sorted(value["query_classes"]),
            "query_terms": value["query_terms"],
            "query_classes_by_source": {sid: sorted(classes) for sid, classes in value["query_classes_by_source"].items()},
        })
    return output, errors, query_count, diagnostics


def build_refinement_query(source: dict, preferences: dict, keyword: str, plan) -> tuple[str, list[str]]:
    """Build exactly one source-scoped refinement query from a validated keyword."""
    domain = TinyFishClient.domain_for(source["url"])
    location = " OR ".join(plan.location_aliases[:2]) or "Vietnam"
    seniority = " OR ".join(plan.seniority_aliases[:2])
    company = source["name"] if source["source_type"] == "company" else ""
    company = " ".join(token for token in company.split() if token.casefold() not in {"career", "careers", "jobs", "job", "company", "board"})
    parts = [f'"{keyword}"', location]
    if seniority:
        parts.append(seniority)
    if company:
        parts.append(f'"{company}" jobs careers {domain}')
    else:
        parts.append(domain)
    return " ".join(parts), [domain]


def _looks_like_posting(title: str, url: str, snippet: str) -> bool:
    combined = f"{title} {url} {snippet}".lower()
    if any(token in combined for token in ("privacy", "terms of use", "cookie policy", "login", "sign in", "contact us")):
        return False
    if not _individual_job_url(url, title):
        return False
    if any(token in url.lower() for token in ("/jobs/", "/job/", "/careers/", "/career/", "greenhouse.io", "lever.co", "workdayjobs", "ashbyhq.com", "smartrecruiters.com")):
        return True
    return bool(title and re.search(r"\b(engineer|developer|analyst|designer|manager|intern|specialist|scientist|consultant|coordinator)\b", title, re.I))


def _individual_job_url(url: str, title: str = "") -> bool:
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    segments = [segment for segment in path.split("/") if segment]
    host = (parts.hostname or "").lower()
    generic_titles = {"careers", "jobs", "job search", "all jobs", "open positions", "search jobs", "job opportunities"}
    if title.strip().casefold() in generic_titles or not segments:
        return False
    if host.endswith("smartrecruiters.com"):
        return len(segments) >= 2 and bool(re.match(r"\d{6,}", segments[1]))
    if host.endswith("linkedin.com"):
        return len(segments) >= 3 and segments[:2] == ["jobs", "view"]
    if host.endswith("vietnamworks.com") and len(segments) == 1:
        slug = segments[0].casefold()
        if slug.isdigit() or re.search(r"(?:-kv|-v\d+-vn)$", slug):
            return False
    if len(segments) == 1 and segments[0].casefold() in {"jobs", "job", "careers", "career", "positions", "openings"}:
        return False
    if parts.query and len(segments) == 0:
        return False
    return True
