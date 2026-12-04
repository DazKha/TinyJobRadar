from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

from providers.tinyfish import TinyFishClient
from services.identity import canonicalize_url, validate_public_url


def build_queries(source: dict, preferences: dict, plan) -> list[tuple[str, list[str] | None]]:
    user_roles = [value.strip() for value in preferences.get("roles", []) if value.strip()]
    planned_core = plan.role_groups[0].keywords if plan.role_groups else []
    core = list(dict.fromkeys(user_roles[:4] + planned_core))[:4]
    work = (preferences.get("desired_work") or "").lower()
    adjacent = []
    if any(word in work for word in ("llm", "agent", "rag", "genai", "ai ")):
        adjacent.extend(["AI Engineer", "LLM Engineer", "Machine Learning Engineer"])
    if any(word in work for word in ("backend", "api", "service", "python")):
        adjacent.extend(["Backend Engineer", "Software Engineer", "Platform Engineer"])
    if not adjacent:
        adjacent = ["Software Engineer", "Backend Engineer", "Product Engineer"]
    planned_adjacent = [keyword for group in plan.role_groups[1:] for keyword in group.keywords]
    # Keep a few deterministic adjacent terms and use planner aliases to fill the rest.
    adjacent = list(dict.fromkeys(adjacent[:2] + planned_adjacent + adjacent[2:]))[:5]
    if not core:
        core = list(dict.fromkeys(planned_core or adjacent))[:4]
    groups = [core, adjacent]
    domain = TinyFishClient.domain_for(source["url"])
    location = " OR ".join(plan.location_aliases[:2]) or "Vietnam"
    seniority = " OR ".join(plan.seniority_aliases[:2])
    company = source["name"] if source["source_type"] == "company" else ""
    company = " ".join(token for token in company.split() if token.casefold() not in {"career", "careers", "jobs", "job", "company", "board"})
    queries = []
    for group in groups:
        role_terms = " OR ".join(f'"{term}"' for term in group[:5])
        parts = [role_terms, location]
        if seniority:
            parts.append(seniority)
        if company:
            parts.append(f'"{company}" jobs careers {domain}')
        else:
            parts.append(domain)
        queries.append((" ".join(part for part in parts if part), [domain]))
    return queries[:2]


async def discover(source: dict, preferences: dict, plan, client: TinyFishClient, semaphore: asyncio.Semaphore) -> tuple[list[dict], list[str], int, dict]:
    candidates: dict[str, dict] = {}
    errors: list[str] = []
    query_count = 0
    result_count = 0
    rejected_results = 0
    for query, domains in build_queries(source, preferences, plan):
        try:
            async with semaphore:
                response = await client.search(query, include_domains=domains)
            query_count += 1
            results = response.get("results", [])
            result_count += len(results)
            for result in results:
                raw_url = result.get("url") or ""
                try:
                    public_url = validate_public_url(raw_url)
                    canonical = canonicalize_url(public_url)
                except ValueError:
                    rejected_results += 1
                    continue
                host = (urlsplit(canonical).hostname or "").lower()
                # TinySearch is scoped to the configured source. External ATS links are accepted only when
                # they were discovered on the watched listing page itself.
                source_host = TinyFishClient.domain_for(source["url"])
                if not (host == source_host or host.endswith("." + source_host)):
                    rejected_results += 1
                    continue
                title = (result.get("title") or "").strip()
                snippet = (result.get("snippet") or "").strip()
                if not _looks_like_posting(title, raw_url, snippet):
                    rejected_results += 1
                    continue
                item = candidates.setdefault(canonical, {
                    "canonical_url": canonical,
                    "original_url": public_url,
                    "title": title,
                    "snippet": snippet,
                    "source_ids": set(),
                })
                item["source_ids"].add(source["id"])
        except Exception as exc:
            errors.append(f"{exc.__class__.__name__}: {str(exc)[:220]}")
    diagnostics = {
        "search_result_count": result_count,
        "valid_posting_urls": len(candidates),
        "rejected_results": rejected_results,
        "rejection_ratio": rejected_results / result_count if result_count else 0.0,
    }
    return [{**value, "source_ids": sorted(value["source_ids"])} for value in candidates.values()], errors, query_count, diagnostics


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
    if len(segments) == 1 and segments[0].casefold() in {"jobs", "job", "careers", "career", "positions", "openings"}:
        return False
    if parts.query and len(segments) == 0:
        return False
    return True
