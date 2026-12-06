from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from html import unescape
from urllib.parse import urlsplit

from config import settings
from db import connect, json_load
from providers.deepseek import DeepSeekClient, deterministic_explanation
from providers.jev import JevClient
from providers.tinyfish import ProviderError, TinyFishClient
from providers.smartrecruiters import SourceAccessError, company_identifier, discover_postings, fetch_posting_detail
from providers.tinyagent import TinyAgentClient, is_eligible_source
from validation_budget import remaining, usage as budget_usage
from services.discovery import _individual_job_url, _looks_like_posting, discover
from services.identity import (
    canonicalize_url,
    content_fingerprint,
    extract_posted_date,
    external_identity,
    legacy_content_fingerprint,
    relative_freshness,
    sha256_json,
    validate_public_url,
)
from services.publication_dates import inspect_html
from services.matching import (
    EXPLANATION_PROMPT_VERSION,
    JEV_PROMPT_VERSION,
    RUBRIC_VERSION,
    cv_cache_fingerprint,
    evaluation_fingerprint,
    explanation_fingerprint,
    recommendation_group,
    select_cv_evidence,
    legacy_cv_cache_fingerprint,
    legacy_evaluation_fingerprint,
    legacy_explanation_fingerprint,
    normalization_is_legacy_equivalent,
)
from services.evidence import build_evidence_registry, resolve_claim_evidence, upgrade_legacy_explanation
from services.search_planner import get_search_plan

SYNC_LOCK = asyncio.Lock()
CURRENT_PROGRESS = {"run_id": None, "stage": "idle", "message": "Ready", "updated_at": None}
JOB_LINK = re.compile(r"(?i)(/jobs?/|/careers?/|/tuyen-dung/(?:chi-tiet|viec-lam)/|greenhouse\.io/|lever\.co/|workdayjobs|ashbyhq\.com/|smartrecruiters\.com/)")
GENERIC_TITLES = {"careers", "jobs", "job", "job details", "chi tiết", "chi tiet", "job search", "open positions", "all jobs", "search jobs", "job opportunities"}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().isoformat()


def load_preferences() -> dict:
    with connect() as conn:
        row = conn.execute("SELECT data_json FROM preferences WHERE id=1").fetchone()
        if row:
            return json_load(row["data_json"], {})
        default = {
            "roles": [], "desired_work": "", "location": [], "seniority": [],
            "employment_type": [], "daily_refresh_enabled": False,
            "daily_refresh_time": "08:00", "timezone": settings.timezone,
        }
        conn.execute("INSERT INTO preferences(id,data_json,updated_at) VALUES(1,?,?)", (json.dumps(default), now_iso()))
        return default


def _sources(enabled_only: bool = True) -> list[dict]:
    with connect() as conn:
        sql = "SELECT * FROM sources" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY name COLLATE NOCASE"
        return [dict(row) for row in conn.execute(sql).fetchall()]


def _find_job(conn: sqlite3.Connection, url: str):
    row = conn.execute("SELECT * FROM jobs WHERE job_url=?", (url,)).fetchone()
    if not row:
        row = conn.execute("SELECT j.* FROM job_aliases a JOIN jobs j ON j.id=a.job_id WHERE a.url=?", (url,)).fetchone()
    return row


def _find_job_by_external_id(conn: sqlite3.Connection, namespace: str, external_id: str):
    return conn.execute(
        "SELECT * FROM jobs WHERE external_namespace=? AND external_id=?",
        (namespace, external_id),
    ).fetchone()


def _source_names(source_ids: list[str]) -> tuple[list[dict], str | None]:
    if not source_ids:
        return [], None
    placeholders = ",".join("?" for _ in source_ids)
    with connect() as conn:
        rows = conn.execute(f"SELECT id,name,source_type,url FROM sources WHERE id IN ({placeholders})", source_ids).fetchall()
    values = [dict(row) for row in rows]
    company = next((row["name"] for row in values if row["source_type"] == "company"), None)
    return values, company


def _merge_candidate(target: dict[str, dict], candidate: dict) -> dict:
    current = target.setdefault(candidate["canonical_url"], {**candidate})
    current["source_ids"] = sorted(set(current.get("source_ids", [])) | set(candidate.get("source_ids", [])))
    current["query_classes"] = sorted(set(current.get("query_classes", [])) | set(candidate.get("query_classes", [])))
    current["query_terms"] = {**current.get("query_terms", {}), **candidate.get("query_terms", {})}
    by_source = {sid: set(classes) for sid, classes in current.get("query_classes_by_source", {}).items()}
    for sid, classes in candidate.get("query_classes_by_source", {}).items():
        by_source.setdefault(sid, set()).update(classes)
    if candidate.get("source_ids") and not candidate.get("query_classes_by_source"):
        for sid in candidate["source_ids"]:
            by_source.setdefault(sid, set()).update(candidate.get("query_classes", []))
    current["query_classes_by_source"] = {sid: sorted(classes) for sid, classes in by_source.items()}
    current["recent_hint"] = bool(current.get("recent_hint") or candidate.get("recent_hint"))
    current["rank"] = min(int(current.get("rank", 10**6)), int(candidate.get("rank", 10**6)))
    current["priority_score"] = max(float(current.get("priority_score", 0) or 0), float(candidate.get("priority_score", 0) or 0))
    if candidate.get("smartrecruiters"):
        current["smartrecruiters"] = candidate["smartrecruiters"]
    if candidate.get("interactive_job"):
        current["interactive_job"] = candidate["interactive_job"]
    if not current.get("title") and candidate.get("title"):
        current["title"] = candidate["title"]
    if not current.get("snippet") and candidate.get("snippet"):
        current["snippet"] = candidate["snippet"]
    return current


def _select_candidate_budget(high_priority: list[dict], older_unresolved: list[dict], budget: int, run_number: int) -> tuple[list[dict], int]:
    """Balance source coverage while protecting priority work and the older queue."""
    if budget <= 0:
        return [], 0
    reserve = max(1, budget // 4) if budget >= 4 else (1 if run_number % 4 == 0 else 0)
    reserve = min(len(older_unresolved), reserve)

    def fair_prefix(items: list[dict], limit: int, *, already: set[str] | None = None) -> list[dict]:
        if limit <= 0:
            return []
        selected_urls = set(already or ())
        buckets: dict[str, list[dict]] = {}
        for item in items:
            url = item["canonical_url"]
            if url in selected_urls:
                continue
            source_ids = item.get("source_ids") or ["_unscoped"]
            if isinstance(source_ids, str):
                source_ids = [source_ids]
            for source_id in source_ids:
                buckets.setdefault(str(source_id), []).append(item)
        source_order = sorted(buckets)
        if not source_order:
            return []
        offset = run_number % len(source_order)
        source_order = source_order[offset:] + source_order[:offset]
        result: list[dict] = []
        while len(result) < limit:
            made_progress = False
            for source_id in source_order:
                candidate = next((item for item in buckets[source_id] if item["canonical_url"] not in selected_urls), None)
                if candidate is None:
                    continue
                selected_urls.add(candidate["canonical_url"])
                result.append(candidate)
                made_progress = True
                if len(result) >= limit:
                    break
            if not made_progress:
                break
        return result

    chosen = fair_prefix(high_priority, max(0, budget - reserve))
    chosen.extend(fair_prefix(older_unresolved, reserve, already={item["canonical_url"] for item in chosen}))
    if len(chosen) < budget:
        selected = {item["canonical_url"] for item in chosen}
        remainder = [item for item in high_priority + older_unresolved if item["canonical_url"] not in selected]
        chosen.extend(remainder[:budget - len(chosen)])
    return chosen, reserve


def _partition_candidate_queue(queue_items: list[dict], current_canonicals: set[str], run_timestamp: str) -> tuple[list[dict], list[dict], list[dict]]:
    """Split fresh leads, recently hinted rediscoveries, and the unresolved historical queue."""
    unseen, recent_rediscovered, older_unresolved = [], [], []
    for item in queue_items:
        if item["canonical_url"] in current_canonicals and item.get("first_seen_at") == run_timestamp:
            unseen.append(item)
        elif item["canonical_url"] in current_canonicals and item.get("recent_hint"):
            recent_rediscovered.append(item)
        else:
            older_unresolved.append(item)
    rank = lambda item: (-float(item.get("priority_score", 0) or 0), not bool(item.get("recent_hint")), int(item.get("rank", 10**6)))
    unseen.sort(key=rank)
    recent_rediscovered.sort(key=rank)
    older_unresolved.sort(key=lambda item: (item.get("first_seen_at", ""), int(item.get("attempts", 0))))
    return unseen, recent_rediscovered, older_unresolved


def _clean_page_text(raw: str) -> str:
    raw = raw or ""
    if re.search(r"(?is)<(?:!doctype\s+html|html|body|main|article|h1|script)\b", raw):
        text = inspect_html(raw)["visible_text"]
    else:
        text = unescape(raw)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*[-*+]\s+", "", text)
    text = re.sub(r"[`*_~]", "", text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not re.fullmatch(r"[|\-–—\s]+", line)]
    return "\n".join(lines)[:60000]


def _extract_labeled(text: str, labels: str) -> str | None:
    match = re.search(rf"(?im)^\s*(?:{labels})\s*[:\-]\s*(.+?)\s*$", text)
    if match:
        return match.group(1).strip(" -*|#")[:200]
    return None


def _source_company_name(name: str | None) -> str | None:
    if not name:
        return None
    cleaned = re.sub(r"(?i)\b(careers?|jobs?|job board|website)\b", " ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|,;:")
    return cleaned or None


def _vietnamworks_seo_identity(page_title: str | None) -> tuple[str | None, str | None]:
    """Parse the public Vietnamese SEO title pattern; it is evidence for title/employer, not date."""
    if not page_title:
        return None, None
    match = re.match(r"(?i)^\s*tuyển\s+(.+?)\s+tại\s+(.+?)(?:\s+T\d{1,2}/20\d{2})?\s*$", page_title)
    if not match:
        return None, None
    title, company = (value.strip(" -|,;:") for value in match.groups())
    return (title or None, company or None)


def _is_generic_posting_title(title: str | None, sources: list[dict]) -> bool:
    value = re.sub(r"\s+", " ", (title or "").strip()).casefold()
    if (
        not value or value in GENERIC_TITLES or "://" in value
        or re.match(r"^(?:www\.|(?:[a-z0-9-]+\.)+[a-z]{2,}/)", value)
    ):
        return True
    company_terms = []
    for source in sources:
        if source.get("source_type") == "company":
            company = _source_company_name(source.get("name")) or ""
            company_terms.extend(term for term in re.findall(r"[a-z0-9]+", company.casefold()) if len(term) >= 3)
    return bool(company_terms and re.search(r"\b(?:careers?|jobs?|job search)\b", value) and any(term in value for term in company_terms))


def _candidate_title_fallback(candidate: dict, sources: list[dict], page_text: str, structured_title: str | None) -> str | None:
    candidate_title = (candidate.get("title") or "").strip()
    if candidate_title and not _is_generic_posting_title(candidate_title, sources):
        return candidate_title
    if structured_title and not _is_generic_posting_title(structured_title, sources):
        return structured_title.strip()

    snippet = (candidate.get("snippet") or "").strip()
    matches = re.findall(
        r"(?im)([^.\n]{3,140})\.\s*(?:full[\s-]?time|part[\s-]?time|internship|post\s+date|apply\s+before)\b",
        snippet,
    )
    if matches:
        snippet_title = matches[0].strip(" -*|#")
        if not _is_generic_posting_title(snippet_title, sources):
            return snippet_title

    parts = urlsplit(candidate.get("original_url") or candidate.get("canonical_url") or "")
    slug = (parts.path.rstrip("/").rsplit("/", 1)[-1] if parts.path else "").strip()
    slug = re.sub(r"-n-[A-Za-z0-9_-]{12,}$", "", slug)
    slug = re.sub(r"-\d+(?:-\d+)?-jv$", "", slug, flags=re.I)
    slug = re.sub(r"-\d{6,}$", "", slug)
    if (parts.hostname or "").lower().endswith("tma.vn"):
        slug = re.sub(r"-\d{3,5}$", "", slug)
    if (parts.hostname or "").lower().endswith("fpt-software.com"):
        slug = re.sub(r"-(?:nt|tier\d+)$", "", slug, flags=re.I)
        slug = re.sub(r"-tier\d+$", "", slug, flags=re.I)
        slug = re.sub(r"tier\d+$", "", slug, flags=re.I)
    slug_title = re.sub(r"[-_]+", " ", slug).strip().title()
    for original, preferred in (("Ai ", "AI "), ("Llm", "LLM"), ("Genai", "GenAI"), ("Aws", "AWS"), ("Api", "API"), ("Reactjs", "ReactJS"), ("Nodejs", "Node.js"), ("Vuejs", "Vue.js"), ("Java", "Java"), ("Python", "Python")):
        slug_title = slug_title.replace(original, preferred)
    if slug_title and not _is_generic_posting_title(slug_title, sources):
        return slug_title

    role_pattern = re.compile(r"(?i)\b(?:AI|LLM|software|backend|full[- ]?stack|data|machine learning|automation|test|QA|system|technical|cloud).{0,70}\b(?:engineer|developer|architect|consultant|scientist|specialist|tester)\b")
    for line in page_text.splitlines()[:20]:
        value = line.strip(" -*|#")
        if len(value) <= 120 and role_pattern.search(value) and not _is_generic_posting_title(value, sources):
            return value
    return None


def _extract_job(page: dict, candidate: dict, sources: list[dict], observed_at: datetime) -> dict:
    raw_text = page.get("text") or ""
    text = _clean_page_text(raw_text)
    final_url = page.get("final_url") or page.get("url") or candidate["original_url"]
    date_info = extract_posted_date(
        raw_text, observed_at, page_url=final_url, page_title=page.get("title"),
        candidate_title=candidate.get("title"), page_published_date=page.get("published_date"),
        locale=page.get("language"),
    )
    structured = date_info.get("jobposting") if isinstance(date_info.get("jobposting"), dict) else {}
    seo_title, seo_company = _vietnamworks_seo_identity(page.get("title"))
    title = (seo_title or page.get("title") or "").strip()
    if _is_generic_posting_title(title, sources):
        title = _candidate_title_fallback(candidate, sources, text, str(structured.get("title") or "")) or ""
    title = re.sub(r"\s+[|–—-]\s+(?:careers?|jobs?|job search).*?$", "", title, flags=re.I).strip()
    if _is_generic_posting_title(title, sources):
        raise ValueError("Posting page did not provide a job-specific title")
    company = _extract_labeled(text, r"company|employer|hiring organization|legal entity|nhà tuyển dụng|công ty") or seo_company
    hiring_org = structured.get("hiringOrganization")
    if not company and isinstance(hiring_org, dict):
        company = hiring_org.get("name")
    source_company = next((_source_company_name(item["name"]) for item in sources if item["source_type"] == "company"), None)
    posting_host = (urlsplit(page.get("final_url") or page.get("url") or candidate["original_url"]).hostname or "").lower()
    source_host = next((urlsplit(item["url"]).hostname or "" for item in sources if item["source_type"] == "company"), "").lower()
    if not company and source_company and posting_host != source_host:
        company_terms = [term for term in re.findall(r"[\w]+", source_company.casefold()) if term not in {"careers", "career", "jobs", "job", "company", "board"}]
        candidate_evidence = f"{text} {candidate.get('title') or ''} {candidate.get('snippet') or ''}".casefold()
        if company_terms and not any(term in candidate_evidence for term in company_terms):
            raise ValueError("Posting page did not verify the watched employer")
    company = company or source_company
    if not company:
        raise ValueError("Company was not verifiable from the posting page or company watchlist source")
    structured_description = structured.get("description")
    if isinstance(structured_description, str):
        structured_description = _clean_page_text(structured_description)
    description = structured_description if isinstance(structured_description, str) and len(structured_description) >= 450 else text.strip()
    if len(description) < 450:
        raise ValueError("Posting page did not contain a substantive job description")
    location = _extract_labeled(text, r"location|job location|work location|勤務地")
    if not location:
        job_location = structured.get("jobLocation")
        location_items = job_location if isinstance(job_location, list) else [job_location]
        for location_item in location_items:
            address = location_item.get("address") if isinstance(location_item, dict) else None
            if isinstance(address, dict):
                parts = [address.get(key) for key in ("addressLocality", "addressRegion", "addressCountry") if address.get(key)]
                if parts:
                    location = ", ".join(str(part) for part in parts)
                    break
    if not location:
        maybe = re.search(r"(?i)\b(Ho Chi Minh City|HCMC|Hồ Chí Minh City|Hồ Chí Minh|Hanoi|Da Nang)(?:,\s*Vietnam)?\b", text[:6000])
        location = maybe.group(0).strip() if maybe else None
    employment = "Internship" if re.search(r"\bintern(?:ship)?\b", title, flags=re.I) else _extract_labeled(text, r"employment type|job type|work type|employment")
    if not employment and structured.get("employmentType"):
        raw_employment = structured["employmentType"]
        employment = ", ".join(raw_employment) if isinstance(raw_employment, list) else str(raw_employment)
        employment = re.sub(r"(?<!^)(?=[A-Z])", " ", employment).replace("_", " ").title()
    if not employment:
        match = re.search(r"(?i)\b(full[- ]time|part[- ]time|internship|contract|temporary)\b", text[:5000])
        employment = match.group(1) if match else None
    posted = {key: value for key, value in date_info.items() if key not in {"jobposting", "visible_text", "external_identifier", "external_identifier_name", "page_language"}}
    job_url = validate_public_url(final_url)
    external_namespace, external_id = external_identity(
        job_url, date_info.get("external_identifier"), date_info.get("external_identifier_name"), company
    )
    apply_url = None
    for link in page.get("links", []):
        if re.search(r"(?i)/(apply|application)(?:/|\?|$)", link):
            try:
                apply_url = validate_public_url(link)
                break
            except ValueError:
                pass
    return {
        "title": title[:240], "company": company[:240], "location": location,
        "employment_type": employment, "description": description,
        **posted, "job_url": job_url, "apply_url": apply_url,
        "external_namespace": external_namespace, "external_id": external_id,
    }


def _associate_source(conn, job_id: str, source_id: str, timestamp: str) -> None:
    conn.execute(
        "INSERT INTO job_sources(job_id,source_id,first_found_at,last_found_at) VALUES(?,?,?,?) "
        "ON CONFLICT(job_id,source_id) DO UPDATE SET last_found_at=excluded.last_found_at",
        (job_id, source_id, timestamp, timestamp),
    )


def _reuse_fresh_structured_identity(candidate: dict, observed_at: datetime) -> str | None:
    """Attach a fresh structured posting by employer-scoped ID without refetching its JD."""
    identity = candidate.get("smartrecruiters") or {}
    company, external_id = identity.get("company"), identity.get("id")
    if not company or not external_id:
        return None
    namespace = f"smartrecruiters.com:{company.casefold()}"
    timestamp = observed_at.isoformat()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        known = _find_job_by_external_id(conn, namespace, external_id)
        if not known:
            return None
        try:
            verified_age = observed_at - datetime.fromisoformat(known["last_verified_at"])
        except (TypeError, ValueError):
            return None
        if verified_age >= timedelta(days=settings.active_revalidation_days):
            return None
        release_raw = identity.get("releasedDate")
        if not known["posted_at"] or not release_raw:
            return None
        try:
            listed_release = datetime.fromisoformat(release_raw.replace("Z", "+00:00"))
            saved_release = datetime.fromisoformat((known["posted_at_raw"] or "").replace("Z", "+00:00"))
            if listed_release.tzinfo is None:
                listed_release = listed_release.replace(tzinfo=timezone.utc)
            if saved_release.tzinfo is None:
                saved_release = saved_release.replace(tzinfo=timezone.utc)
            if listed_release.astimezone(timezone.utc) != saved_release.astimezone(timezone.utc):
                return None
        except (TypeError, ValueError):
            return None
        if " ".join(str(candidate.get("title") or "").casefold().split()) != " ".join(str(known["title"]).casefold().split()):
            return None
        candidate_location = identity.get("location") or ""
        if candidate_location and known["location"]:
            def normalize_location(value: str) -> str:
                normalized = str(value).casefold().replace("hcmc", "ho chi minh").replace("ho chi minh city", "ho chi minh")
                normalized = re.sub(r"\bviet\s+nam\b", "vietnam", normalized)
                return " ".join(token for token in re.sub(r"[^a-z0-9]+", " ", normalized).split() if token != "vietnam")
            if normalize_location(candidate_location) != normalize_location(known["location"]):
                return None
        candidate_employment = identity.get("employment_type") or ""
        if re.search(r"\bintern\b", str(candidate.get("title") or ""), re.I):
            candidate_employment = "Internship"
        if candidate_employment and known["employment_type"] and str(candidate_employment).casefold() != str(known["employment_type"]).casefold():
            return None
        candidate_url = candidate["canonical_url"]
        if candidate_url != known["job_url"]:
            conn.execute("INSERT OR IGNORE INTO job_aliases(url,job_id,created_at) VALUES(?,?,?)", (candidate_url, known["id"], timestamp))
        conn.execute("UPDATE jobs SET last_seen_at=? WHERE id=?", (timestamp, known["id"]))
        for source_id in candidate.get("source_ids", []):
            _associate_source(conn, known["id"], source_id, timestamp)
        conn.execute("UPDATE candidates SET status='resolved',last_error=NULL,next_attempt_at=NULL,last_seen_at=? WHERE canonical_url=?", (timestamp, candidate_url))
        return known["id"]


def _persist_job(details: dict, candidate: dict, observed_at: datetime) -> tuple[str, str, bool]:
    timestamp = observed_at.isoformat()
    source_ids = candidate.get("source_ids", [])
    sources, _ = _source_names(source_ids)
    fp = content_fingerprint(details["title"], details["company"], details.get("location"), details.get("employment_type"), details["description"])
    aliases = {canonicalize_url(candidate["original_url"]), canonicalize_url(details["job_url"])}
    classification = "newly_discovered"
    is_new = False
    job_id = None
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = None
        matched_alias = False
        for url in aliases:
            existing = _find_job(conn, url)
            if existing:
                matched_alias = existing["job_url"] != url
                break
        if not existing and details.get("external_namespace") and details.get("external_id"):
            existing = conn.execute(
                "SELECT * FROM jobs WHERE external_namespace=? AND external_id=?",
                (details["external_namespace"], details["external_id"]),
            ).fetchone()
            if existing:
                matched_alias = True
        if existing:
            job_id = existing["id"]
            prev_fp = existing["content_fingerprint"]
            if existing["normalization_version"] == "fact-text-v1":
                legacy_fp = legacy_content_fingerprint(details["title"], details["company"], details.get("location"), details.get("employment_type"), details["description"])
                content_changed = prev_fp != legacy_fp
            else:
                content_changed = prev_fp != fp
            old_posted = date.fromisoformat(existing["posted_at"]) if existing["posted_at"] else None
            new_posted = details.get("posted_at")
            publication_conflict = bool(existing["publication_conflict"] or details.get("publication_conflict"))
            repost = False
            if new_posted and new_posted > observed_at.date():
                publication_conflict = True
                new_posted = None
            if new_posted and old_posted and new_posted < old_posted:
                publication_conflict = True
                new_posted = None
            elif new_posted and old_posted and new_posted > old_posted:
                repost = True
                classification = "reposted"
            elif content_changed:
                classification = "updated"
            else:
                classification = "already_known"
            posted_at = new_posted.isoformat() if new_posted else existing["posted_at"]
            posted_at_raw = details.get("posted_at_raw") if new_posted else existing["posted_at_raw"]
            posted_at_source = details.get("posted_at_source") if new_posted else existing["posted_at_source"]
            posted_at_confidence = details.get("posted_at_confidence") if new_posted else existing["posted_at_confidence"]
            posted_at_observed_at = details.get("posted_at_observed_at") if new_posted else existing["posted_at_observed_at"]
            date_evidence_json = json.dumps(details.get("date_evidence") or [], ensure_ascii=False)
            conn.execute(
                "UPDATE jobs SET title=?,company=?,location=?,employment_type=?,description=?,posted_at=?,posted_at_raw=?,posted_at_source=?,posted_at_confidence=?,posted_at_observed_at=?,date_evidence_json=?,page_metadata_published_date=COALESCE(?,page_metadata_published_date),page_metadata_published_date_raw=COALESCE(?,page_metadata_published_date_raw),page_metadata_date_relation=COALESCE(?,page_metadata_date_relation),normalization_version='fact-text-v2',identity_version='vacancy-identity-v2',apply_url=COALESCE(?,apply_url),external_namespace=COALESCE(?,external_namespace),external_id=COALESCE(?,external_id),content_fingerprint=?,last_seen_at=?,last_verified_at=?,content_changed_at=?,publication_conflict=?,lifecycle_status='active' WHERE id=?",
                (details["title"], details["company"], details.get("location"), details.get("employment_type"), details["description"], posted_at, posted_at_raw, posted_at_source, posted_at_confidence, posted_at_observed_at, date_evidence_json, details.get("page_metadata_published_date"), details.get("page_metadata_published_date_raw"), details.get("page_metadata_date_relation"), details.get("apply_url"), details.get("external_namespace"), details.get("external_id"), fp, timestamp, timestamp, timestamp if content_changed else existing["content_changed_at"], int(publication_conflict), job_id),
            )
            if new_posted and new_posted != old_posted:
                conn.execute("INSERT INTO job_publication_history(job_id,posted_at,posted_at_raw,evidence_source,confidence,observed_at,event_type) VALUES(?,?,?,?,?,?,?)", (job_id, new_posted.isoformat(), details.get("posted_at_raw"), details.get("posted_at_source"), details.get("posted_at_confidence") or "low", timestamp, "repost" if repost else "initial"))
            if publication_conflict:
                conn.execute("INSERT INTO job_publication_history(job_id,posted_at,posted_at_raw,evidence_source,confidence,observed_at,event_type) VALUES(?,?,?,?,?,?,?)", (job_id, details.get("posted_at").isoformat() if details.get("posted_at") else None, details.get("posted_at_raw"), details.get("posted_at_source"), "low", timestamp, "conflict"))
        else:
            job_id = str(uuid.uuid4())
            date_value = details.get("posted_at")
            if date_value and date_value > observed_at.date():
                date_value = None
            conn.execute(
                "INSERT INTO jobs(id,title,company,location,employment_type,description,posted_at,posted_at_raw,posted_at_source,posted_at_confidence,posted_at_observed_at,date_evidence_json,page_metadata_published_date,page_metadata_published_date_raw,page_metadata_date_relation,normalization_version,identity_version,job_url,apply_url,external_namespace,external_id,content_fingerprint,first_seen_at,last_seen_at,last_verified_at,content_changed_at,publication_conflict,lifecycle_status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, details["title"], details["company"], details.get("location"), details.get("employment_type"), details["description"], date_value.isoformat() if date_value else None, details.get("posted_at_raw") if date_value else None, details.get("posted_at_source") if date_value else None, details.get("posted_at_confidence") if date_value else None, details.get("posted_at_observed_at") if date_value else None, json.dumps(details.get("date_evidence") or [], ensure_ascii=False), details.get("page_metadata_published_date"), details.get("page_metadata_published_date_raw"), details.get("page_metadata_date_relation"), "fact-text-v2", "vacancy-identity-v2", details["job_url"], details.get("apply_url"), details.get("external_namespace"), details.get("external_id"), fp, timestamp, timestamp, timestamp, None, int(bool(details.get("publication_conflict") or (details.get("posted_at") and not date_value))), "active"),
            )
            is_new = True
            if date_value:
                conn.execute("INSERT INTO job_publication_history(job_id,posted_at,posted_at_raw,evidence_source,confidence,observed_at,event_type) VALUES(?,?,?,?,?,?,?)", (job_id, date_value.isoformat(), details.get("posted_at_raw"), details.get("posted_at_source"), details.get("posted_at_confidence") or "low", timestamp, "initial"))
        for alias in aliases:
            conn.execute("INSERT OR IGNORE INTO job_aliases(url,job_id,created_at) VALUES(?,?,?)", (alias, job_id, timestamp))
        for source_id in source_ids:
            _associate_source(conn, job_id, source_id, timestamp)
        conn.execute("UPDATE candidates SET status='resolved',last_error=NULL,next_attempt_at=NULL,last_seen_at=? WHERE canonical_url=?", (timestamp, candidate["canonical_url"]))
        if classification == "already_known" and matched_alias:
            classification = "duplicate_reconciled"
    return job_id, classification, is_new


def _persist_candidate(candidate: dict, timestamp: str) -> None:
    with connect() as conn:
        row = conn.execute("SELECT source_ids_json,discovery_metadata_json FROM candidates WHERE canonical_url=?", (candidate["canonical_url"],)).fetchone()
        ids = set(json_load(row["source_ids_json"], [])) if row else set()
        ids.update(candidate.get("source_ids", []))
        metadata = json_load(row["discovery_metadata_json"], {}) if row else {}
        metadata.update({key: candidate[key] for key in ("smartrecruiters", "interactive_job", "query_classes_by_source", "query_terms", "strategy_labels_by_source") if candidate.get(key) is not None})
        conn.execute(
            "INSERT INTO candidates(canonical_url,original_url,title,snippet,source_ids_json,status,attempts,last_error,first_seen_at,last_seen_at,recent_hint,priority_score,discovery_metadata_json) VALUES(?,?,?,?,?,'queued',0,NULL,?,?,?,?,?) "
            "ON CONFLICT(canonical_url) DO UPDATE SET title=COALESCE(excluded.title,candidates.title),snippet=COALESCE(excluded.snippet,candidates.snippet),source_ids_json=excluded.source_ids_json,last_seen_at=excluded.last_seen_at,recent_hint=MAX(candidates.recent_hint,excluded.recent_hint),priority_score=MAX(candidates.priority_score,excluded.priority_score),discovery_metadata_json=excluded.discovery_metadata_json,status=CASE WHEN candidates.status IN ('failed','needs_review','possibly_unavailable') AND candidates.attempts<3 AND COALESCE(candidates.next_attempt_at,'')<=excluded.last_seen_at THEN 'queued' ELSE candidates.status END",
            (candidate["canonical_url"], candidate["original_url"], candidate.get("title"), candidate.get("snippet"), json.dumps(sorted(ids)), timestamp, timestamp, int(bool(candidate.get("recent_hint"))), float(candidate.get("priority_score", 0) or 0), json.dumps(metadata, ensure_ascii=False)),
        )


def _cache_listing(source_id: str, links: list[str], status: str, error: str | None, timestamp: str) -> None:
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO source_listing_cache(source_id,fetched_at,links_json,status,error) VALUES(?,?,?,?,?)", (source_id, timestamp, json.dumps(links), status, error))


def _link_candidates(source: dict, links: list[str]) -> list[dict]:
    output = []
    for link in links:
        if not JOB_LINK.search(link) or not _individual_job_url(link):
            continue
        try:
            url = validate_public_url(link)
            canonical = canonicalize_url(url)
        except ValueError:
            continue
        output.append({"canonical_url": canonical, "original_url": url, "title": None, "snippet": "Posting link found on watched listing page", "source_ids": [source["id"]], "query_classes": ["listing"], "query_classes_by_source": {source["id"]: ["listing"]}, "query_terms": {}, "recent_hint": False, "rank": len(output)})
    return output


async def _listing_links(source: dict, client: TinyFishClient, semaphore: asyncio.Semaphore) -> tuple[list[dict], str, str | None, int]:
    with connect() as conn:
        cached = conn.execute("SELECT * FROM source_listing_cache WHERE source_id=?", (source["id"],)).fetchone()
    if cached:
        fetched = datetime.fromisoformat(cached["fetched_at"])
        cache_age = timedelta(days=3) if cached["status"] == "success" else timedelta(hours=1)
        if now_utc() - fetched < cache_age:
            candidates = _link_candidates(source, json_load(cached["links_json"], []))
            if candidates:
                return candidates, "success", None, 0
            return candidates, cached["status"], cached["error"], 0
    try:
        url = validate_public_url(source["url"])
        async with semaphore:
            response = await client.fetch([url], live=False)
        page = next(iter(response.get("results", [])), None)
        error = next(iter(response.get("errors", [])), None)
        if not page:
            code = (error or {}).get("error", "fetch_failed")
            _cache_listing(source["id"], [], "blocked" if code in {"bot_blocked", "login_required"} else "failed", code, now_iso())
            return [], "failed", code, 1
        links = page.get("links", [])
        candidates = _link_candidates(source, links)
        status = "success" if candidates else "partial"
        listing_error = None if candidates else "interaction_required: public listing exposed no individual posting links"
        _cache_listing(source["id"], links, status, listing_error, now_iso())
        return candidates, status, listing_error, 1
    except Exception as exc:
        error = f"{exc.__class__.__name__}: {str(exc)[:180]}"
        _cache_listing(source["id"], [], "failed", error, now_iso())
        return [], "failed", error, 1


def _tinyagent_runs_today(preferences: dict) -> int:
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(preferences.get("timezone") or settings.timezone)
    with connect() as conn:
        rows = conn.execute("SELECT started_at,summary_json FROM sync_runs WHERE status IN ('success','partial','failed','interrupted','running') ORDER BY started_at DESC LIMIT 50").fetchall()
    today = now_utc().astimezone(zone).date()
    runs = 0
    for row in rows:
        try:
            if datetime.fromisoformat(row["started_at"]).astimezone(zone).date() == today:
                summary = json_load(row["summary_json"], {})
                runs += int(summary.get("tinyagent_attempts", summary.get("provider_usage", {}).get("tinyagent_runs", 0)) or 0)
        except (TypeError, ValueError):
            continue
    return runs


def _promote_compatible_explanation_cache(
    conn: sqlite3.Connection,
    job_id: str,
    job: dict,
    evaluation: dict,
    preferences: dict,
    cv_text: str | None,
    new_fingerprint: str,
    evaluation_fp: str,
) -> tuple[bool, int]:
    """Re-key an older explanation only after validating every displayed claim."""
    from pydantic import ValidationError
    from models import GroundedClaim, JobExplanation, ResolvedEvidence

    linked = conn.execute(
        "SELECT e.* FROM job_explanations je JOIN explanations e ON e.fingerprint=je.fingerprint WHERE je.job_id=?",
        (job_id,),
    ).fetchone()
    if not linked or linked["fingerprint"] == new_fingerprint or linked["evaluation_fingerprint"] != evaluation_fp:
        return False, 0
    try:
        previous = JobExplanation.model_validate(json_load(linked["result_json"], {}))
        registry = {
            item.id: item for item in build_evidence_registry(
                job.get("description") or "", select_cv_evidence(cv_text, job, preferences),
                title=job.get("title"), metadata=job, preferences=preferences, evaluation=evaluation,
            )
        }

        def revalidate(claim) -> GroundedClaim:
            evidence = resolve_claim_evidence(
                claim.text, [item.id for item in claim.evidence], registry,
            )
            return GroundedClaim(
                text=claim.text,
                evidence=[ResolvedEvidence(**item.citation_dict()) for item in evidence],
            )

        summary = revalidate(previous.summary)
        recommendation = revalidate(previous.recommendation)
        rejected = 0

        def optional(items):
            nonlocal rejected
            output = []
            for claim in items:
                try:
                    output.append(revalidate(claim))
                except (ValueError, ValidationError):
                    rejected += 1
            return output

        strengths = optional(previous.strengths)
        gaps = optional(previous.gaps)
        if not cv_text and not any(
            evidence.id == "profile:no-consented-cv"
            for claim in gaps for evidence in claim.evidence
        ):
            text = "Qualification evidence is unknown because no consented CV was supplied."
            evidence_ids = ["profile:no-consented-cv"]
            if "jev:qualification_evidence_status" in registry:
                evidence_ids.append("jev:qualification_evidence_status")
            evidence = resolve_claim_evidence(text, evidence_ids, registry)
            gaps.append(GroundedClaim(
                text=text,
                evidence=[ResolvedEvidence(**item.citation_dict()) for item in evidence],
            ))
        compatible = previous.model_copy(update={
            "summary": summary, "strengths": strengths[:3], "gaps": gaps[:3],
            "recommendation": recommendation,
        })
    except (ValueError, ValidationError, TypeError, KeyError):
        return False, 0

    conn.execute(
        "INSERT OR IGNORE INTO explanations(fingerprint,evaluation_fingerprint,result_json,model,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,?)",
        (new_fingerprint, evaluation_fp, compatible.model_dump_json(), linked["model"], EXPLANATION_PROMPT_VERSION,
         linked["input_tokens"], linked["output_tokens"], linked["created_at"], linked["cv_fingerprint"]),
    )
    conn.execute(
        "INSERT OR REPLACE INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)",
        (job_id, new_fingerprint, now_iso()),
    )
    retry = conn.execute("SELECT attempts,next_attempt_at,last_error,updated_at FROM explanation_retry_state WHERE fingerprint=?", (linked["fingerprint"],)).fetchone()
    if retry:
        conn.execute(
            "INSERT OR IGNORE INTO explanation_retry_state(fingerprint,attempts,next_attempt_at,last_error,updated_at) VALUES(?,?,?,?,?)",
            (new_fingerprint, retry["attempts"], retry["next_attempt_at"], retry["last_error"], retry["updated_at"]),
        )
    return True, rejected


def _load_cv() -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT sanitized_text,consented FROM cv_profile WHERE id=1").fetchone()
    if row and row["consented"] and row["sanitized_text"].strip():
        return row["sanitized_text"]
    return None


def _job_for_eval(job_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row) if row else None


def _pending_jobs(limit: int = 100) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY first_seen_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(row) for row in rows]


def _cache_created_after_verification(cache_created_at: str, last_verified_at: str) -> bool:
    try:
        created = datetime.fromisoformat(cache_created_at)
        verified = datetime.fromisoformat(last_verified_at)
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if verified.tzinfo is None:
            verified = verified.replace(tzinfo=timezone.utc)
        return created >= verified
    except (TypeError, ValueError):
        return False


def _promote_compatible_legacy_evaluation(conn, job_id: str, job: dict, preferences: dict, cv_text: str | None, new_fp: str):
    """Re-key v1 results only when saved links and current normalized inputs prove compatibility."""
    if not normalization_is_legacy_equivalent(job, preferences, cv_text):
        return None
    old_fp = legacy_evaluation_fingerprint(job, preferences, cv_text)
    cached = conn.execute("SELECT * FROM evaluations WHERE fingerprint=?", (old_fp,)).fetchone()
    if not cached or cached["model"] != settings.jev_model or cached["rubric_version"] != "job-fit-v1" or cached["prompt_version"] != "jev-fit-v1":
        return None
    if cached["cv_fingerprint"] != legacy_cv_cache_fingerprint(cv_text):
        return None
    linked = conn.execute(
        "SELECT j.* FROM job_evaluations je JOIN jobs j ON j.id=je.job_id WHERE je.fingerprint=?",
        (old_fp,),
    ).fetchall()
    if not linked:
        return None
    for row in linked:
        linked_job = dict(row)
        if not normalization_is_legacy_equivalent(linked_job, preferences, cv_text):
            return None
        if evaluation_fingerprint(linked_job, preferences, cv_text) != new_fp:
            return None
        if not _cache_created_after_verification(cached["created_at"], linked_job["last_verified_at"]):
            return None
    conn.execute(
        "INSERT OR IGNORE INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,?)",
        (new_fp, cached["result_json"], cached["model"], cached["rubric_version"], cached["prompt_version"], cached["input_tokens"], cached["output_tokens"], cached["created_at"], cv_cache_fingerprint(cv_text)),
    )
    for row in linked:
        conn.execute("INSERT OR REPLACE INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (row["id"], new_fp, now_iso()))
    return cached


def _promote_compatible_legacy_explanation(conn, job_id: str, job: dict, evaluation: dict, preferences: dict, cv_text: str | None, new_fp: str, new_eval_fp: str):
    if not normalization_is_legacy_equivalent(job, preferences, cv_text):
        return None
    old_eval_fp = legacy_evaluation_fingerprint(job, preferences, cv_text)
    old_exp_fp = legacy_explanation_fingerprint(job, evaluation, cv_text, preferences)
    cached = conn.execute("SELECT * FROM explanations WHERE fingerprint=?", (old_exp_fp,)).fetchone()
    if not cached or cached["model"] != settings.deepseek_model or cached["prompt_version"] != "deepseek-explanation-v2":
        return None
    if cached["evaluation_fingerprint"] != old_eval_fp or cached["cv_fingerprint"] != legacy_cv_cache_fingerprint(cv_text):
        return None
    legacy_value = json_load(cached["result_json"], {})
    upgraded = upgrade_legacy_explanation(
        legacy_value,
        build_evidence_registry(job.get("description") or "", cv_text, title=job.get("title"), metadata=job, preferences=preferences, evaluation=evaluation),
    )
    if not upgraded:
        return None
    linked = conn.execute(
        "SELECT j.* FROM job_explanations je JOIN jobs j ON j.id=je.job_id WHERE je.fingerprint=?",
        (old_exp_fp,),
    ).fetchall()
    if not linked:
        return None
    for row in linked:
        linked_job = dict(row)
        if not normalization_is_legacy_equivalent(linked_job, preferences, cv_text):
            return None
        if evaluation_fingerprint(linked_job, preferences, cv_text) != new_eval_fp:
            return None
        if explanation_fingerprint(linked_job, evaluation, cv_text, preferences) != new_fp:
            return None
        if not _cache_created_after_verification(cached["created_at"], linked_job["last_verified_at"]):
            return None
        linked_upgrade = upgrade_legacy_explanation(
            legacy_value,
            build_evidence_registry(linked_job.get("description") or "", cv_text, title=linked_job.get("title"), metadata=linked_job, preferences=preferences, evaluation=evaluation),
        )
        if not linked_upgrade or linked_upgrade.model_dump() != upgraded.model_dump():
            return None
    conn.execute(
        "INSERT OR IGNORE INTO explanations(fingerprint,evaluation_fingerprint,result_json,model,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,?)",
        (new_fp, new_eval_fp, upgraded.model_dump_json(), cached["model"], EXPLANATION_PROMPT_VERSION, cached["input_tokens"], cached["output_tokens"], cached["created_at"], cv_cache_fingerprint(cv_text)),
    )
    for row in linked:
        conn.execute("INSERT OR REPLACE INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (row["id"], new_fp, now_iso()))
    return cached


async def _evaluate_and_explain(job_ids: set[str], preferences: dict, cv_text: str | None, summary: dict, *, include_explanations: bool = True) -> None:
    if not job_ids:
        return
    jev = JevClient()
    deepseek = DeepSeekClient()
    sem = asyncio.Semaphore(max(1, min(settings.sync_concurrency, 5)))
    unique_misses: dict[str, dict] = {}
    cached_fingerprints: set[str] = set()
    with connect() as conn:
        for job_id in job_ids:
            job_row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not job_row:
                continue
            job = dict(job_row)
            if not job["description"] or len(job["description"]) < 450:
                continue
            fp = evaluation_fingerprint(job, preferences, cv_text)
            cached = conn.execute("SELECT result_json FROM evaluations WHERE fingerprint=?", (fp,)).fetchone()
            if cached:
                cached_result = recommendation_group(json_load(cached["result_json"], {}), job, preferences)
                conn.execute("UPDATE evaluations SET result_json=? WHERE fingerprint=?", (json.dumps(cached_result, ensure_ascii=False), fp))
                conn.execute("INSERT OR REPLACE INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, fp, now_iso()))
                if fp not in cached_fingerprints:
                    cached_fingerprints.add(fp)
                    summary["jev_cache_hits"] += 1
                continue
            current = conn.execute("SELECT 1 FROM job_evaluations WHERE job_id=? AND fingerprint=?", (job_id, fp)).fetchone()
            if current:
                continue
            item = unique_misses.setdefault(fp, {"job": job, "cv_text": select_cv_evidence(cv_text, job, preferences), "job_ids": []})
            item["job_ids"].append(job_id)
    summary["unique_jev_inputs"] = len(unique_misses)
    cv_fingerprint = cv_cache_fingerprint(cv_text)
    available = max(0, min(30, settings.jev_evaluation_budget))
    if settings.live_validation_mode:
        available = min(available, remaining("jev_evaluations"))
    work = list(unique_misses.items())[:available]
    if len(work) < len(unique_misses):
        summary["evaluation_deferred"] += len(unique_misses) - len(work)

    async def evaluate_one(fp: str, item: dict):
        async with sem:
            try:
                result = await jev.evaluate(item["job"], preferences, item.get("cv_text"))
                usage = result.pop("usage", {})
                result = recommendation_group(result, item["job"], preferences)
                with connect() as conn:
                    conn.execute("INSERT OR REPLACE INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,?)", (fp, json.dumps(result, ensure_ascii=False), result.get("model", settings.jev_model), RUBRIC_VERSION, JEV_PROMPT_VERSION, usage.get("input_tokens"), usage.get("output_tokens"), now_iso(), cv_fingerprint))
                    for jid in item["job_ids"]:
                        conn.execute("INSERT OR REPLACE INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (jid, fp, now_iso()))
                summary["jev_evaluations"] += 1
                summary["_jev_call_fingerprints"].append(fp)
                summary["jev_input_tokens"] += int(usage.get("input_tokens", 0) or 0)
                summary["jev_output_tokens"] += int(usage.get("output_tokens", 0) or 0)
                return item["job_ids"], result
            except Exception as exc:
                summary["evaluation_failures"] += 1
                usage = getattr(exc, "usage", {})
                summary["jev_input_tokens"] += int(usage.get("input_tokens", 0) or 0)
                summary["jev_output_tokens"] += int(usage.get("output_tokens", 0) or 0)
                summary["errors"].append(f"Jev: {exc.__class__.__name__}: {str(exc)[:180]}")
                return [], None

    outcomes = await asyncio.gather(*(evaluate_one(fp, item) for fp, item in work))
    if not include_explanations:
        return
    eligible: dict[str, dict] = {}
    retry_deferred_fingerprints: set[str] = set()
    with connect() as conn:
        for jid in job_ids:
            row = conn.execute(
                "SELECT j.*,e.result_json,je.fingerprint AS linked_evaluation_fingerprint FROM jobs j JOIN job_evaluations je ON je.job_id=j.id "
                "JOIN evaluations e ON e.fingerprint=je.fingerprint WHERE j.id=?",
                (jid,),
            ).fetchone()
            if not row:
                continue
            job = dict(row)
            evaluation = json_load(job.pop("result_json"), {})
            linked_eval_fp = job.pop("linked_evaluation_fingerprint")
            eval_fp = evaluation_fingerprint(job, preferences, cv_text)
            if linked_eval_fp != eval_fp:
                summary["explanation_skipped_pending_evaluation"] = summary.get("explanation_skipped_pending_evaluation", 0) + 1
                continue
            evaluation = recommendation_group(evaluation, job, preferences)
            conn.execute("UPDATE evaluations SET result_json=? WHERE fingerprint=?", (json.dumps(evaluation, ensure_ascii=False), eval_fp))
            if evaluation.get("recommendation_group") not in {"priority", "worth_exploring", "adjacent"}:
                continue
            exp_fp = explanation_fingerprint(job, evaluation, cv_text, preferences)
            promoted, rejected_claims = _promote_compatible_explanation_cache(
                conn, jid, job, evaluation, preferences, cv_text, exp_fp, eval_fp,
            )
            if rejected_claims:
                summary["deepseek_optional_claims_rejected"] = summary.get("deepseek_optional_claims_rejected", 0) + rejected_claims
            if promoted:
                summary["deepseek_compatible_cache_promotions"] = summary.get("deepseek_compatible_cache_promotions", 0) + 1
            cached = conn.execute("SELECT result_json FROM explanations WHERE fingerprint=?", (exp_fp,)).fetchone()
            cached_result = json_load(cached["result_json"], {}) if cached else {}
            if cached and not cached_result.get("fallback"):
                conn.execute("INSERT OR REPLACE INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (jid, exp_fp, now_iso()))
                summary["deepseek_cache_hits"] += 1
                continue
            retry_state = conn.execute("SELECT next_attempt_at FROM explanation_retry_state WHERE fingerprint=?", (exp_fp,)).fetchone()
            if retry_state:
                try:
                    next_attempt = datetime.fromisoformat(retry_state["next_attempt_at"])
                    if next_attempt > now_utc():
                        if cached and cached_result.get("fallback"):
                            conn.execute("INSERT OR REPLACE INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (jid, exp_fp, now_iso()))
                            summary["deepseek_fallback_cache_hits"] = summary.get("deepseek_fallback_cache_hits", 0) + 1
                        if exp_fp not in retry_deferred_fingerprints:
                            retry_deferred_fingerprints.add(exp_fp)
                            summary["deepseek_retry_deferred"] = summary.get("deepseek_retry_deferred", 0) + 1
                            summary["explanation_deferred"] += 1
                        continue
                except (TypeError, ValueError):
                    pass
            item = eligible.setdefault(exp_fp, {"job": job, "evaluation": evaluation, "eval_fp": eval_fp, "job_ids": []})
            item["job_ids"].append(jid)
    summary["unique_explanation_inputs"] = len(eligible)
    remaining_explanations = max(0, 15 - summary.get("deepseek_explanations", 0))
    if settings.live_validation_mode:
        remaining_explanations = min(remaining_explanations, remaining("deepseek_explanations"))
    explain_items = list(eligible.items())[:remaining_explanations]
    summary["explanation_deferred"] += max(0, len(eligible) - len(explain_items))

    async def explain_one(exp_fp: str, item: dict):
        job, evaluation, eval_fp = item["job"], item["evaluation"], item["eval_fp"]
        async with sem:
            try:
                summary["deepseek_explanation_attempts"] = summary.get("deepseek_explanation_attempts", 0) + 1
                explanation, usage = await deepseek.explain(job, preferences, evaluation, cv_text)
                rejected_optional = int((getattr(deepseek, "last_explanation_diagnostic", {}) or {}).get("dropped_optional_claim_count", 0) or 0)
                if rejected_optional:
                    summary["deepseek_optional_claims_rejected"] = summary.get("deepseek_optional_claims_rejected", 0) + rejected_optional
                with connect() as conn:
                    conn.execute("INSERT OR REPLACE INTO explanations(fingerprint,evaluation_fingerprint,result_json,model,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,?)", (exp_fp, eval_fp, explanation.model_dump_json(), settings.deepseek_model, EXPLANATION_PROMPT_VERSION, usage.get("prompt_tokens"), usage.get("completion_tokens"), now_iso(), cv_fingerprint))
                    for jid in item["job_ids"]:
                        conn.execute("INSERT OR REPLACE INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (jid, exp_fp, now_iso()))
                    conn.execute("DELETE FROM explanation_retry_state WHERE fingerprint=?", (exp_fp,))
                summary["deepseek_explanations"] += 1
                summary["_deepseek_call_fingerprints"].append(exp_fp)
                summary["deepseek_input_tokens"] += int(usage.get("prompt_tokens", 0) or 0)
                summary["deepseek_output_tokens"] += int(usage.get("completion_tokens", 0) or 0)
            except Exception as exc:
                summary["explanation_failures"] += 1
                usage = getattr(exc, "usage", {})
                summary["deepseek_input_tokens"] += int(usage.get("prompt_tokens", 0) or 0)
                summary["deepseek_output_tokens"] += int(usage.get("completion_tokens", 0) or 0)
                summary["errors"].append(f"DeepSeek explanation: {exc.__class__.__name__}: {str(exc)[:180]}")
                failed_at = now_utc()
                with connect() as conn:
                    try:
                        fallback = deterministic_explanation(job, preferences, evaluation, cv_text)
                        conn.execute("INSERT OR REPLACE INTO explanations(fingerprint,evaluation_fingerprint,result_json,model,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,?)", (exp_fp, eval_fp, fallback.model_dump_json(), "deterministic-fallback", EXPLANATION_PROMPT_VERSION, 0, 0, failed_at.isoformat(), cv_fingerprint))
                        for jid in item["job_ids"]:
                            conn.execute("INSERT OR REPLACE INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (jid, exp_fp, failed_at.isoformat()))
                        summary["explanation_fallbacks"] = summary.get("explanation_fallbacks", 0) + 1
                    except Exception as fallback_exc:
                        summary["errors"].append(f"Deterministic explanation fallback: {fallback_exc.__class__.__name__}: {str(fallback_exc)[:120]}")
                    previous = conn.execute("SELECT attempts FROM explanation_retry_state WHERE fingerprint=?", (exp_fp,)).fetchone()
                    attempts = (int(previous["attempts"]) if previous else 0) + 1
                    retry_minutes = min(24 * 60, 30 * (2 ** min(attempts - 1, 5)))
                    retry_after = (failed_at + timedelta(minutes=retry_minutes)).isoformat()
                    conn.execute(
                        "INSERT INTO explanation_retry_state(fingerprint,attempts,next_attempt_at,last_error,updated_at) VALUES(?,?,?,?,?) "
                        "ON CONFLICT(fingerprint) DO UPDATE SET attempts=excluded.attempts,next_attempt_at=excluded.next_attempt_at,last_error=excluded.last_error,updated_at=excluded.updated_at",
                        (exp_fp, attempts, retry_after, f"{exc.__class__.__name__}: {str(exc)[:180]}", failed_at.isoformat()),
                    )

    await asyncio.gather(*(explain_one(fp, item) for fp, item in explain_items))


async def refresh(trigger_type: str = "manual", source_id: str | None = None, *, force_recheck: bool = False, evaluation_only: bool = False) -> dict:
    if SYNC_LOCK.locked():
        raise RuntimeError("A refresh is already running")
    async with SYNC_LOCK:
        return await _refresh_locked(trigger_type, source_id, force_recheck=force_recheck, evaluation_only=evaluation_only)


async def _refresh_locked(trigger_type: str, source_id: str | None, *, force_recheck: bool = False, evaluation_only: bool = False) -> dict:
    started = now_utc()
    run_id = str(uuid.uuid4())
    CURRENT_PROGRESS.update({"run_id": run_id, "stage": "checking", "message": "Checking watched websites", "updated_at": started.isoformat()})
    with connect() as conn:
        conn.execute("INSERT INTO sync_runs(id,status,started_at,summary_json,trigger_type) VALUES(?,?,?,?,?)", (run_id, "running", started.isoformat(), "{}", trigger_type))
    summary = {
        "_usage_before": budget_usage(),
        "run_id": run_id, "status": "running", "started_at": started.isoformat(), "sources_checked": 0,
        "sources_incomplete": 0, "new_discoveries": 0, "recently_posted": 0,
        "newly_discovered_older": 0, "new_since_last_refresh": 0, "reposted_jobs": 0,
        "updated_jobs": 0, "already_known_jobs": 0, "new_recommendations": 0,
        "duplicate_reconciliations": 0, "detail_fetches_avoided": 0,
        "listing_fetch_urls": 0, "detail_fetch_urls": 0, "jev_evaluations": 0,
        "refinement_llm_requests": 0, "refinement_search_queries": 0,
        "jev_cache_hits": 0, "deepseek_explanations": 0, "deepseek_explanation_attempts": 0, "deepseek_cache_hits": 0,
        "explanation_skipped_pending_evaluation": 0,
        "evaluation_failures": 0, "explanation_failures": 0, "deepseek_retry_deferred": 0, "evaluation_deferred": 0,
        "explanation_deferred": 0, "jev_input_tokens": 0, "jev_output_tokens": 0,
        "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "errors": [], "source_results": [],
        "detail_observations": [],
        "search_requests": 0, "search_latency_ms": 0, "detail_latency_ms": 0,
        "detail_fetch_failures": 0, "date_verified_jobs": 0, "candidate_duplicates": 0,
        "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": [],
    }
    acquired_job_ids: set[str] = set()
    try:
        preferences = load_preferences()
        if evaluation_only:
            CURRENT_PROGRESS.update({"run_id": run_id, "stage": "evaluating", "message": "Refreshing fit against saved jobs", "updated_at": now_iso()})
            jobs = _pending_jobs(limit=500)
            cv_text = _load_cv()
            await _evaluate_and_explain({row["id"] for row in jobs}, preferences, cv_text, summary)
            summary["status"] = "partial" if summary["evaluation_failures"] or summary["explanation_failures"] else "success"
            summary["message"] = "Saved job fit refreshed without rediscovering or refetching job details."
            return _finish(run_id, summary)
        sources = _sources(enabled_only=True)
        if source_id:
            sources = [source for source in sources if source["id"] == source_id]
        if not sources:
            summary["status"] = "no_sources"
            summary["message"] = "Add and enable a source to start your radar."
            return _finish(run_id, summary)

        needs_search_plan = any(not company_identifier(source['url']) for source in sources)
        if needs_search_plan:
            plan, plan_hit, plan_error, plan_usage = await get_search_plan(preferences)
            plan_source = "deterministic_fallback" if plan_error else "cached_deepseek" if plan_hit else "deepseek_generated"
        else:
            plan, plan_hit, plan_error, plan_usage = None, True, None, {}
            plan_source = "not_used"
        summary["search_plan_cache_hit"] = plan_hit
        summary["deepseek_input_tokens"] += int(plan_usage.get("prompt_tokens", 0) or 0)
        summary["deepseek_output_tokens"] += int(plan_usage.get("completion_tokens", 0) or 0)
        if plan_error:
            summary["errors"].append(plan_error)
        client = TinyFishClient()
        search_sem = asyncio.Semaphore(max(1, min(settings.sync_concurrency, 5)))
        listing_sem = asyncio.Semaphore(3)
        global_candidates: dict[str, dict] = {}
        source_task_results = []
        listing_budget = min(10, len(sources))
        listing_used = 0
        listing_states: dict[str, tuple[str, str | None]] = {}
        structured_metrics: dict[str, dict] = {}
        detail_metrics = {source["id"]: {"attempted": 0, "verified": 0, "dated": 0, "date_conflicts": 0, "fetch_failures": 0, "latency_ms": 0, "listing_fetch_urls": 0, "tinyfetch_attempts": 0, "direct_api_requests": 0, "tinyagent_attempts": 0, "tinyagent_steps": 0, "tinyagent_latency_ms": 0, "recommendations": 0, "planner_only_verified": 0, "planner_only_relevant": 0, "verified_by_query": {}} for source in sources}
        detail_failures: dict[str, list[str]] = {}
        # Refresh source listing snapshots before search, within a small per-run fetch budget.
        for source in sources:
            previous_error = (source.get('last_error') or '').casefold()
            terminal_codes = ('bot_blocked', 'login_required', 'access_denied', 'source_not_found')
            if not force_recheck and source.get('health') == 'blocked' and any(code in previous_error for code in terminal_codes):
                code = next(code for code in terminal_codes if code in previous_error)
                listing_states[source['id']] = ('failed', code)
                continue
            if company_identifier(source['url']):
                listing_states[source['id']] = ('success', None)
                continue
            if listing_used < listing_budget:
                before = now_utc()
                links, listing_status, listing_error, attempted = await _listing_links(source, client, listing_sem)
                listing_used += attempted
                summary["listing_fetch_urls"] += attempted
                detail_metrics[source["id"]]["listing_fetch_urls"] += attempted
                listing_states[source["id"]] = (listing_status, listing_error)
                for candidate in links:
                    _merge_candidate(global_candidates, candidate)
            else:
                listing_states[source["id"]] = ("partial", "listing fetch budget exhausted")

        async def search_source(source: dict):
            prior_error = (source.get('last_error') or '').casefold()
            terminal_codes = ('bot_blocked', 'login_required', 'access_denied', 'source_not_found')
            if not force_recheck and source.get('health') == 'blocked' and any(code in prior_error for code in terminal_codes):
                code = next(code for code in terminal_codes if code in prior_error)
                return [], ['Source previously returned a terminal access restriction'], 0, {
                    'search_result_count': 0, 'valid_posting_urls': 0, 'rejected_results': 0,
                    'duplicate_result_count': 0, 'rejection_ratio': 0.0, 'queries': [],
                    'terminal_source_error': code,
                }
            if company_identifier(source['url']):
                candidates, metrics = await discover_postings(source, preferences, client, settings.max_posting_age_days)
                structured_metrics[source['id']] = metrics
                return candidates, [], 0, {
                    'search_result_count': metrics['inventory_reported'],
                    'valid_posting_urls': metrics['metadata_candidates'], 'rejected_results': 0,
                    'duplicate_result_count': 0, 'rejection_ratio': 0.0, 'queries': [],
                    'structured_inventory_reported': metrics['inventory_reported'],
                    'structured_records_retrieved': metrics['records_retrieved'],
                    'structured_metadata_candidates': metrics['metadata_candidates'],
                    'structured_pages': metrics['pages'],
                }
            return await discover(source, preferences, plan, client, search_sem, plan_source=plan_source)

        search_results = await asyncio.gather(*(search_source(source) for source in sources), return_exceptions=True)
        for source, result in zip(sources, search_results):
            listing_status, listing_error = listing_states.get(source["id"], ("partial", "listing page was not checked"))
            if isinstance(result, Exception):
                code = getattr(result, 'code', None)
                if code:
                    listing_status = 'failed' if code in {'access_denied', 'source_not_found'} else 'partial'
                    listing_error = code
                source_task_results.append({"source": source, "candidates": [], "errors": [f"{result.__class__.__name__}: {str(result)[:200]}"], "query_count": 0, "listing_status": listing_status, "listing_error": listing_error, "diagnostics": {"search_result_count": 0, "valid_posting_urls": 0, "rejected_results": 0, "duplicate_result_count": 0, "rejection_ratio": 0.0, "queries": []}})
                continue
            candidates, errors, query_count, diagnostics = result
            if source['id'] in structured_metrics:
                pages_fetched = structured_metrics[source['id']]['pages']
                summary['listing_fetch_urls'] += pages_fetched
                detail_metrics[source['id']]['listing_fetch_urls'] += pages_fetched
                method = structured_metrics[source['id']].get('acquisition_method')
                if method:
                    with connect() as conn:
                        conn.execute("UPDATE sources SET acquisition_method=?,failure_category=NULL,access_restricted=0,retry_eligible=1,coverage_complete=0 WHERE id=?", (method, source['id']))
            source_task_results.append({"source": source, "candidates": candidates, "errors": errors, "query_count": query_count, "listing_status": listing_status, "listing_error": listing_error, "diagnostics": diagnostics})
            summary["search_requests"] += query_count
            summary["search_latency_ms"] += sum(item.get("latency_ms", 0) for item in diagnostics.get("queries", []))

        # Bounded opt-in fallback is limited to the two known public interactive sources.
        # A zero-job result alone never triggers a browser run.
        tinyagent_remaining_today = max(0, settings.tinyagent_daily_run_limit - _tinyagent_runs_today(preferences))
        tinyagent_runs_this_sync = 0
        if preferences.get("interactive_fallback_enabled") and tinyagent_remaining_today:
            for entry in source_task_results:
                source = entry["source"]
                listing_error = (entry.get("listing_error") or "").casefold()
                interaction_expected = bool(source.get("interaction_required"))
                extraction_gap = listing_error.startswith("interaction_required:")
                if not is_eligible_source(source) or not (interaction_expected or extraction_gap):
                    continue
                if source.get("access_restricted"):
                    continue
                if source.get("failure_category") == "provider_capability_unavailable" and not force_recheck:
                    continue
                if tinyagent_runs_this_sync >= tinyagent_remaining_today or (settings.live_validation_mode and remaining("tinyagent_runs") <= 0):
                    break
                tinyagent_runs_this_sync += 1
                summary["tinyagent_runs"] = tinyagent_runs_this_sync
                summary["tinyagent_attempts"] = tinyagent_runs_this_sync
                detail_metrics[source["id"]]["tinyagent_attempts"] += 1
                # Persist the reservation marker before the external call so a
                # process crash cannot reset the per-day interaction allowance.
                with connect() as conn:
                    conn.execute("UPDATE sync_runs SET summary_json=? WHERE id=?", (json.dumps(summary, ensure_ascii=False), run_id))
                started_agent = now_utc()
                try:
                    agent_result = await TinyAgentClient().discover(source, preferences)
                    summary["tinyagent_steps"] = summary.get("tinyagent_steps", 0) + int(agent_result.get("num_of_steps") or 0)
                    summary["tinyagent_latency_ms"] = summary.get("tinyagent_latency_ms", 0) + round((now_utc() - started_agent).total_seconds() * 1000)
                    detail_metrics[source["id"]]["tinyagent_steps"] += int(agent_result.get("num_of_steps") or 0)
                    detail_metrics[source["id"]]["tinyagent_latency_ms"] += round((now_utc() - started_agent).total_seconds() * 1000)
                    if agent_result.get("status") == "blocked":
                        entry["listing_status"] = "failed"
                        entry["listing_error"] = "access_denied: interactive source explicitly reported a restriction"
                        entry["errors"].append("TinyAgent stopped at access restriction; no workaround attempted")
                        with connect() as conn:
                            conn.execute("UPDATE sources SET access_restricted=1,retry_eligible=0,failure_category='access_restriction',interaction_required=0 WHERE id=?", (source["id"],))
                        continue
                    for index, posting in enumerate(agent_result.get("postings", [])):
                        try:
                            canonical = canonicalize_url(posting["url"])
                            candidate = {
                                "canonical_url": canonical, "original_url": posting["url"],
                                "title": posting.get("title"), "snippet": posting.get("location") or "Public interactive listing",
                                "source_ids": [source["id"]], "query_classes": ["tinyagent_interactive"],
                                "query_classes_by_source": {source["id"]: ["tinyagent_interactive"]},
                                "query_terms": {}, "recent_hint": False,
                                "priority_score": 0.0, "rank": index,
                                "interactive_job": posting,
                            }
                            candidate["priority_score"] = sum(
                                1 for term in re.findall(r"[\w+#]+", (" ".join(preferences.get("roles", [])) + " " + (preferences.get("desired_work") or "")).casefold())
                                if len(term) > 2 and term in (posting.get("title", "") + " " + (posting.get("company") or "")).casefold()
                            )
                            _merge_candidate(global_candidates, candidate)
                            entry["candidates"].append(candidate)
                        except (KeyError, ValueError):
                            continue
                    entry["listing_status"] = "partial"
                    entry["listing_error"] = agent_result.get("coverage_note") or "bounded interactive coverage"
                    entry["interaction_required"] = True
                    if agent_result.get("status") in {"partial", "empty"}:
                        entry["errors"].append("TinyAgent covered only a bounded public listing subset")
                    with connect() as conn:
                        conn.execute("UPDATE sources SET acquisition_method='tinyagent_public',interaction_required=1,coverage_complete=0,failure_category=NULL,access_restricted=0,retry_eligible=1 WHERE id=?", (source["id"],))
                except Exception as exc:
                    summary["tinyagent_failures"] = summary.get("tinyagent_failures", 0) + 1
                    entry["listing_status"] = "partial"
                    entry["listing_error"] = f"TinyAgent: {type(exc).__name__}"
                    entry["interaction_required"] = True
                    entry["errors"].append(f"TinyAgent fallback failed: {type(exc).__name__}: {str(exc)[:160]}")
                    if "403" in str(exc):
                        entry["provider_capability_failure"] = True
                        with connect() as conn:
                            conn.execute("UPDATE sources SET failure_category='provider_capability_unavailable',retry_eligible=0,interaction_required=1 WHERE id=?", (source["id"],))

        # The live refinement sample added no verified employer-matched vacancy.
        # Keep the cheaper cached plan expansion and deterministic baseline only.
        summary["refinement_skipped"] = "Disabled after zero verified yield in live validation"

        structured_known_urls: set[str] = set()
        counted_known_job_ids: set[str] = set()
        for entry in source_task_results:
            source = entry['source']
            if source['id'] not in structured_metrics:
                continue
            for candidate in entry['candidates']:
                job_id = _reuse_fresh_structured_identity(candidate, now_utc())
                if not job_id:
                    continue
                structured_known_urls.add(candidate['canonical_url'])
                metric = structured_metrics[source['id']]
                metric['known_posting_ids'] = metric.get('known_posting_ids', 0) + 1
                metric['known_details_avoided'] = metric.get('known_details_avoided', 0) + 1
                detail_metrics[source['id']]['known_ids_avoided'] = detail_metrics[source['id']].get('known_ids_avoided', 0) + 1
                if job_id not in counted_known_job_ids:
                    counted_known_job_ids.add(job_id)
                    summary['already_known_jobs'] += 1
                    summary['detail_fetches_avoided'] += 1
                else:
                    summary['candidate_duplicates'] += 1
                    metric['duplicate_known_ids'] = metric.get('duplicate_known_ids', 0) + 1
        for entry in source_task_results:
            for candidate in entry["candidates"]:
                if candidate['canonical_url'] not in structured_known_urls:
                    _merge_candidate(global_candidates, candidate)

        CURRENT_PROGRESS.update({"run_id": run_id, "stage": "verifying", "message": "Verifying posting pages", "updated_at": now_iso()})

        search_successes = 0
        for entry in source_task_results:
            source = entry["source"]
            candidates = entry["candidates"]
            errors = entry["errors"]
            query_count = entry["query_count"]
            listing_status = entry["listing_status"]
            listing_error = entry["listing_error"]
            search_successes += query_count
            status = "success" if not errors and listing_status == "success" else "partial"
            if query_count == 0 and errors:
                status = "failed"
            if listing_status == "failed" and not query_count:
                status = "blocked" if listing_error in {"bot_blocked", "login_required", "access_denied", "source_not_found"} else "failed"
            error_text = "; ".join(errors + ([listing_error] if listing_error else []))[:500] or None
            terminal_access = listing_error in {"bot_blocked", "login_required", "access_denied", "source_not_found"} or bool(source.get("access_restricted") and not force_recheck)
            interaction_required = bool(entry.get("interaction_required")) or str(listing_error or "").casefold().startswith("interaction_required:") or bool(source.get("interaction_required")) or source.get("acquisition_method") == "tinyagent_public"
            provider_capability_failure = bool(entry.get("provider_capability_failure")) or (source.get("failure_category") == "provider_capability_unavailable" and not force_recheck)
            failure_category = "access_restriction" if terminal_access else "provider_capability_unavailable" if provider_capability_failure else "interaction_required" if interaction_required else "transient" if status in {"partial", "failed"} else None
            last_success = now_iso() if status == "success" else source.get("last_successful_check")
            structured_scope = structured_metrics.get(source["id"], {}).get("country_scope")
            checked_scope = structured_scope or source.get("country_scope") or (", ".join(preferences.get("location", [])) if preferences.get("location") else "No location restriction")
            with connect() as conn:
                conn.execute("UPDATE sources SET health=?,last_check=?,last_successful_check=?,last_error=?,failure_category=?,interaction_required=?,access_restricted=?,retry_eligible=?,coverage_complete=?,last_checked_scope=?,updated_at=? WHERE id=?", (status, now_iso(), last_success, error_text, failure_category, int(interaction_required), int(terminal_access), int(not terminal_access and not provider_capability_failure), int(status == "success"), checked_scope, now_iso(), source["id"]))
            summary["sources_checked"] += 1
            summary["sources_incomplete"] += int(status != "success")
            summary["source_results"].append({
                "id": source["id"], "name": source["name"], "status": status,
                "failure_category": failure_category, "interaction_required": interaction_required,
                "access_restricted": terminal_access, "retry_eligible": not terminal_access and not provider_capability_failure,
                "coverage_complete": status == "success", "checked_scope": checked_scope,
                "search_queries": query_count, "search_leads": entry["diagnostics"].get("search_result_count", 0),
                "valid_posting_urls": entry["diagnostics"].get("valid_posting_urls", len(candidates)),
                "duplicate_count": entry["diagnostics"].get("duplicate_result_count", 0),
                "candidate_count": len(candidates), "listing_status": listing_status,
                "search_latency_ms": sum(query.get("latency_ms", 0) for query in entry["diagnostics"].get("queries", [])),
                "search_diagnostics": entry["diagnostics"], "error": error_text,
            })
            if source['id'] in structured_metrics:
                summary['source_results'][-1]['structured_acquisition'] = structured_metrics[source['id']]
            summary["errors"].extend(f"{source['name']}: {error}" for error in errors)

        timestamp = now_iso()
        existing_due: dict[str, dict] = {}
        for canonical, candidate in global_candidates.items():
            with connect() as conn:
                existing = _find_job(conn, canonical)
                if existing:
                    age = now_utc() - datetime.fromisoformat(existing["last_verified_at"])
                    if age >= timedelta(days=settings.active_revalidation_days):
                        existing_due[canonical] = {**candidate, "canonical_url": canonical, "original_url": existing["job_url"], "known_job_id": existing["id"]}
                    else:
                        conn.execute("UPDATE jobs SET last_seen_at=? WHERE id=?", (timestamp, existing["id"]))
                        for sid in candidate.get("source_ids", []):
                            _associate_source(conn, existing["id"], sid, timestamp)
                        summary["already_known_jobs"] += 1
                        summary["detail_fetches_avoided"] += 1
                    continue
            _persist_candidate(candidate, timestamp)

        with connect() as conn:
            queued = conn.execute(
                "SELECT * FROM candidates WHERE status='queued' OR (status IN ('failed','needs_review','possibly_unavailable') AND attempts<3 AND COALESCE(next_attempt_at,'')<=?) ORDER BY priority_score DESC,recent_hint DESC,first_seen_at ASC LIMIT 1000",
                (timestamp,),
            ).fetchall()
        queue_items = []
        current_canonicals = set(global_candidates)
        active_source_ids = {source["id"] for source in sources}
        for row in queued:
            item = dict(row)
            item["source_ids"] = json_load(item.get("source_ids_json"), [])
            discovery_metadata = json_load(item.get("discovery_metadata_json"), {})
            item.update({key: discovery_metadata[key] for key in ("smartrecruiters", "interactive_job", "query_classes_by_source", "query_terms") if key in discovery_metadata})
            item["priority_score"] = float(item.get("priority_score") or 0)
            if not active_source_ids.intersection(item.get("source_ids", [])):
                continue
            current = global_candidates.get(item["canonical_url"])
            if current:
                item = {**item, **current}
                item["first_seen_at"] = row["first_seen_at"]
                item["attempts"] = row["attempts"]
                item["recent_hint"] = bool(item.get("recent_hint") or row["recent_hint"])
            queue_items.append(item)

        new_current, recent_rediscovered, old_backlog = _partition_candidate_queue(queue_items, current_canonicals, timestamp)

        known_recent, known_other = [], []
        for canonical, item in existing_due.items():
            row = _job_for_eval(item["known_job_id"])
            item["verified_posted_at"] = row.get("posted_at") if row else None
            target = known_recent if row and relative_freshness(row.get("posted_at"), now_utc(), settings.max_posting_age_days) == "recently_posted" else known_other
            target.append(item)
        known_recent.sort(key=lambda item: item.get("verified_posted_at") or "", reverse=True)

        priority = new_current + known_recent + recent_rediscovered + known_other
        work = priority + old_backlog
        selected: dict[str, dict] = {}
        for item in work:
            selected.setdefault(item["canonical_url"], item)
        budget = max(0, min(80, settings.detail_fetch_budget))
        if settings.live_validation_mode:
            budget = min(budget, remaining("tinyfetch_urls"))
        old_unique = [selected[item["canonical_url"]] for item in old_backlog if item["canonical_url"] in selected]
        with connect() as conn:
            run_number = int(conn.execute("SELECT COUNT(*) FROM sync_runs").fetchone()[0])
        chosen, backlog_quota = _select_candidate_budget(priority, old_unique, budget, run_number)
        reserved_old = old_unique[:backlog_quota]
        summary["candidate_queue_backlog"] = len(old_backlog)
        summary["older_candidate_fetch_reserve"] = len(reserved_old)
        summary["detail_fetch_urls"] = len(chosen)
        deferred = max(0, len(selected) - len(chosen))
        summary["candidates_deferred"] = deferred
        summary["candidate_duplicates"] = sum(1 for item in global_candidates.values() if len(item.get("source_ids", [])) > 1)
        for item in global_candidates.values():
            if len(item.get("source_ids", [])) > 1:
                for sid in item["source_ids"]:
                    if sid in detail_metrics:
                        detail_metrics[sid]["duplicate_count"] = detail_metrics[sid].get("duplicate_count", 0) + 1
        job_provenance: dict[str, dict] = {}
        fetch_sem = asyncio.Semaphore(2)
        for start_idx in range(0, len(chosen), 10):
            batch = chosen[start_idx:start_idx + 10]
            batch_started = asyncio.get_running_loop().time()
            pages = {}
            errors = {}
            structured_details = {}
            ordinary_items = []
            for item in batch:
                if item.get('smartrecruiters'):
                    try:
                        details, acquisition = await fetch_posting_detail(item, client)
                        for sid in item.get('source_ids', []):
                            if sid in detail_metrics:
                                detail_metrics[sid]['tinyfetch_attempts'] += int(acquisition.get('tinyfetch_attempts', 0))
                                detail_metrics[sid]['direct_api_requests'] += int(acquisition.get('direct_api_requests', 0))
                        key = item['canonical_url']
                        structured_details[key] = details
                        pages[key] = {
                            'url': item['original_url'], 'final_url': item['original_url'],
                            'title': details['title'], 'text': details['description'],
                            'latency_ms': acquisition['latency_ms'], 'format': acquisition['transport'],
                            'links': [details['apply_url']] if details.get('apply_url') else [],
                            '_structured_acquisition': acquisition,
                        }
                    except Exception as exc:
                        for sid in item.get('source_ids', []):
                            if sid in detail_metrics:
                                if item['smartrecruiters'].get('acquisition_method') == 'smartrecruiters_public_api':
                                    detail_metrics[sid]['direct_api_requests'] += 1
                                else:
                                    detail_metrics[sid]['tinyfetch_attempts'] += 1
                                    if isinstance(exc, SourceAccessError):
                                        detail_metrics[sid]['direct_api_requests'] += 1
                        errors[item['canonical_url']] = getattr(exc, 'code', None) or f'smartrecruiters_detail:{type(exc).__name__}'
                else:
                    ordinary_items.append(item)
            try:
                if ordinary_items:
                    async with fetch_sem:
                        fetched = await client.fetch([item["original_url"] for item in ordinary_items], live=True, format="html")
                else:
                    fetched = {"results": [], "errors": []}
            except Exception as exc:
                fetched = {"results": [], "errors": [{"url": item["original_url"], "error": exc.__class__.__name__} for item in ordinary_items]}
            batch_elapsed_ms = round((asyncio.get_running_loop().time() - batch_started) * 1000)
            for page in fetched.get("results", []):
                try:
                    pages[canonicalize_url(page.get("url", ""))] = page
                except ValueError:
                    continue
            for error in fetched.get("errors", []):
                try:
                    errors[canonicalize_url(error.get("url", ""))] = error.get("error", "fetch_failed")
                except ValueError:
                    continue
            for item in batch:
                key = item["canonical_url"]
                page = pages.get(key)
                source_ids = [sid for sid in item.get("source_ids", []) if sid in detail_metrics]
                for sid in source_ids:
                    detail_metrics[sid]["attempted"] += 1
                    detail_metrics[sid]["latency_ms"] += round((page or {}).get("latency_ms") or batch_elapsed_ms / max(len(batch), 1))
                if page and page.get("latency_ms") is not None:
                    summary["detail_latency_ms"] += int(page["latency_ms"])
                else:
                    summary["detail_latency_ms"] += round(batch_elapsed_ms / max(len(batch), 1))
                try:
                    if not page:
                        summary["detail_fetch_failures"] += 1
                        code = errors.get(key, "fetch_missing")
                        attempts = int(item.get("attempts") or 0) + 1
                        delay = min(24, 2 ** attempts)
                        unavailable = str(code).casefold() in {"vacancy_not_found", "http_404", "not_found", "404"}
                        candidate_status = "possibly_unavailable" if unavailable else "failed"
                        if unavailable and item.get("smartrecruiters"):
                            metadata = item["smartrecruiters"]
                            with connect() as conn:
                                conn.execute("UPDATE jobs SET lifecycle_status='possibly_unavailable' WHERE external_namespace=? AND external_id=? AND lifecycle_status!='closed'", (f"smartrecruiters.com:{str(metadata.get('company') or '').casefold()}", metadata.get("id")))
                        with connect() as conn:
                            retry_after = now_utc() + (timedelta(days=3) if unavailable else timedelta(hours=delay))
                            conn.execute("UPDATE candidates SET status=?,attempts=?,last_error=?,next_attempt_at=? WHERE canonical_url=?", (candidate_status, attempts, code, retry_after.isoformat(), key))
                        summary["errors"].append(f"TinyFetch {code}: {key}")
                        summary["detail_observations"].append({
                            "requested_url": item["original_url"], "url": item["original_url"], "source_ids": source_ids,
                            "provider_response_keys": [], "error": code, "verified": False,
                        })
                        for sid in source_ids:
                            detail_metrics[sid]["fetch_failures"] += 1
                            detail_failures.setdefault(sid, []).append(f"TinyFetch {code}")
                        continue
                    sources_for_job, _ = _source_names(item.get("source_ids", []))
                    observed = now_utc()
                    details = structured_details.get(key) or _extract_job(page, item, sources_for_job, observed)
                    visible = inspect_html(page.get("text") or "")["visible_text"]
                    summary["detail_observations"].append({
                        "requested_url": item["original_url"], "url": details["job_url"], "source_ids": source_ids,
                        "provider_response_keys": sorted(page.keys()),
                        "format": page.get("format"), "page_title": page.get("title"),
                        "page_language": page.get("language"),
                        "tinyfetch_published_date": page.get("published_date"),
                        "final_url": page.get("final_url"), "latency_ms": page.get("latency_ms"),
                        "visible_text_characters": len(visible),
                        "verified_title": details["title"], "verified_company": details["company"],
                        "location": details.get("location"), "job_description_characters": len(details["description"]),
                        "posted_at": details.get("posted_at").isoformat() if details.get("posted_at") else None,
                        "posted_at_source": details.get("posted_at_source"),
                        "posted_at_raw": details.get("posted_at_raw"),
                        "page_metadata_published_date": details.get("page_metadata_published_date"),
                        "page_metadata_date_relation": details.get("page_metadata_date_relation"),
                        "publication_conflict": details.get("publication_conflict", False),
                        "date_evidence": details.get("date_evidence", []),
                        "external_id": details.get("external_id"),
                        "acquisition": page.get("_structured_acquisition"),
                        "verified": True,
                    })
                    job_id, classification, is_new = _persist_job(details, item, observed)
                    acquired_job_ids.add(job_id)
                    source_classes = item.get("query_classes_by_source", {})
                    job_provenance.setdefault(job_id, {"sources": set(), "query_classes": {}})
                    for sid in source_ids:
                        job_provenance[job_id]["sources"].add(sid)
                        classes = source_classes.get(sid) or item.get("query_classes") or ["historical_queue"]
                        job_provenance[job_id]["query_classes"][sid] = set(job_provenance[job_id]["query_classes"].get(sid, set())) | set(classes)
                    for sid in source_ids:
                        detail_metrics[sid]["verified"] += 1
                        if details.get("posted_at") and not details.get("publication_conflict"):
                            detail_metrics[sid]["dated"] += 1
                        if details.get("publication_conflict"):
                            detail_metrics[sid]["date_conflicts"] += 1
                        classes = source_classes.get(sid) or item.get("query_classes") or ["historical_queue"]
                        for query_class in classes:
                            counts = detail_metrics[sid]["verified_by_query"]
                            counts[query_class] = counts.get(query_class, 0) + 1
                        if set(classes) == {"planner_complement"}:
                            detail_metrics[sid]["planner_only_verified"] += 1
                    if details.get("posted_at") and not details.get("publication_conflict"):
                        summary["date_verified_jobs"] += 1
                    if details.get("publication_conflict"):
                        summary["publication_date_conflicts"] = summary.get("publication_date_conflicts", 0) + 1
                    if is_new:
                        summary["new_discoveries"] += 1
                        freshness = relative_freshness(details.get("posted_at"), observed, settings.max_posting_age_days)
                        if freshness == "recently_posted":
                            summary["recently_posted"] += 1
                            summary["new_since_last_refresh"] += 1
                        elif freshness == "older_posting":
                            summary["newly_discovered_older"] += 1
                    elif classification == "reposted":
                        summary["reposted_jobs"] += 1
                        summary["recently_posted"] += int(relative_freshness(details.get("posted_at"), observed, settings.max_posting_age_days) == "recently_posted")
                        for sid in source_ids:
                            detail_metrics[sid]["reposted"] = detail_metrics[sid].get("reposted", 0) + 1
                    elif classification == "updated":
                        summary["updated_jobs"] += 1
                        for sid in source_ids:
                            detail_metrics[sid]["updated"] = detail_metrics[sid].get("updated", 0) + 1
                    elif classification == "duplicate_reconciled":
                        summary["duplicate_reconciliations"] += 1
                        for sid in source_ids:
                            detail_metrics[sid]["identity_reconciliations"] = detail_metrics[sid].get("identity_reconciliations", 0) + 1
                    else:
                        summary["already_known_jobs"] += 1
                    with connect() as conn:
                        conn.execute("UPDATE candidates SET status='resolved',last_error=NULL,next_attempt_at=NULL WHERE canonical_url=?", (key,))
                except Exception as exc:
                    summary["detail_fetch_failures"] += 1
                    attempts = int(item.get("attempts") or 0) + 1
                    code = str(exc)[:240]
                    with connect() as conn:
                        conn.execute("UPDATE candidates SET status='needs_review',attempts=?,last_error=?,next_attempt_at=? WHERE canonical_url=?", (attempts, code, (now_utc() + timedelta(hours=24)).isoformat(), key))
                    summary["errors"].append(f"Job verification: {exc.__class__.__name__}: {str(exc)[:180]}")
                    if page:
                        summary["detail_observations"].append({
                            "requested_url": item["original_url"],
                            "url": page.get("final_url") or page.get("url") or item["original_url"],
                            "source_ids": source_ids, "provider_response_keys": sorted(page.keys()),
                            "format": page.get("format"), "page_title": page.get("title"),
                            "page_language": page.get("language"),
                            "tinyfetch_published_date": page.get("published_date"),
                            "final_url": page.get("final_url"), "latency_ms": page.get("latency_ms"),
                            "visible_text_characters": len(inspect_html(page.get("text") or "")["visible_text"]),
                            "verified": False, "error": f"{exc.__class__.__name__}: {str(exc)[:220]}",
                        })
                    for sid in source_ids:
                        detail_metrics[sid]["fetch_failures"] += 1
                        detail_failures.setdefault(sid, []).append(f"Job verification: {exc.__class__.__name__}")

        # A discovery query can succeed while most posting pages remain unverifiable.
        for source_result in summary["source_results"]:
            sid = source_result["id"]
            metrics = detail_metrics.get(sid, {"attempted": 0, "verified": 0})
            source_result["detail_candidates"] = metrics["attempted"]
            source_result["verified_jobs"] = metrics["verified"]
            source_result["substantive_jd_extraction_rate"] = round(metrics["verified"] / metrics["attempted"], 3) if metrics["attempted"] else None
            source_result["publication_dates_verified"] = metrics.get("dated", 0)
            source_result["publication_date_coverage"] = round(metrics.get("dated", 0) / metrics["verified"], 3) if metrics["verified"] else None
            source_result["publication_date_conflicts"] = metrics.get("date_conflicts", 0)
            source_result["relevant_recommendations"] = 0
            source_result["verified_jobs_by_query_class"] = metrics.get("verified_by_query", {})
            source_result["recommendations_by_query_class"] = {}
            source_result["marginal_planner_verified_jobs"] = metrics.get("planner_only_verified", 0)
            source_result["marginal_planner_relevant_jobs"] = 0
            source_result["identity_reconciliations"] = metrics.get("identity_reconciliations", 0)
            source_result["reposted_jobs"] = metrics.get("reposted", 0)
            source_result["updated_jobs"] = metrics.get("updated", 0)
            source_result["detail_latency_ms"] = metrics.get("latency_ms", 0)
            source_result["detail_fetch_failures"] = metrics.get("fetch_failures", 0)
            source_result["tinyagent_attempts"] = metrics.get("tinyagent_attempts", 0)
            source_result["tinyagent_steps"] = metrics.get("tinyagent_steps", 0)
            source_result["tinyagent_latency_ms"] = metrics.get("tinyagent_latency_ms", 0)
            source_result["duplicate_count"] = source_result.get("duplicate_count", 0) + metrics.get("duplicate_count", 0)
            structured = structured_metrics.get(sid, {})
            tinyfetch_attributed = (
                metrics.get("tinyfetch_attempts", 0) + structured.get("tinyfetch_attempts", 0)
                if sid in structured_metrics
                else metrics["attempted"] + metrics.get("listing_fetch_urls", 0)
            )
            source_result["provider_usage"] = {
                "tinysearch_requests": source_result.get("search_queries", 0),
                "tinyfetch_urls_attributed": tinyfetch_attributed,
                "direct_public_api_requests": metrics.get("direct_api_requests", 0) + structured.get('direct_api_pages', 0),
                "jev_evaluations_attributed": 0,
                "deepseek_explanations_attributed": 0,
                "tinyagent_runs": metrics.get("tinyagent_attempts", 0),
            }
            failures = detail_failures.get(sid, [])
            if failures:
                source_result["status"] = "partial" if source_result["status"] != "failed" else "failed"
                combined_error = "; ".join(filter(None, [source_result.get("error"), f"{len(failures)} posting page(s) could not be verified"]))
                terminal_codes = ('bot_blocked', 'login_required', 'access_denied', 'source_not_found')
                terminal_code = next((code for code in terminal_codes if any(error.endswith(code) for error in failures)), None)
                terminal_block = metrics.get('verified', 0) == 0 and terminal_code is not None and all(
                    any(error.endswith(code) for code in terminal_codes) for error in failures
                )
                source_result['status'] = 'blocked' if terminal_block else 'partial'
                if terminal_block and terminal_code and terminal_code not in combined_error:
                    combined_error = f"{combined_error}; terminal access status: {terminal_code}"
                source_result["error"] = combined_error[:500]
                terminal_codes = ("bot_blocked", "login_required", "access_denied", "source_not_found")
                terminal_access = source_result["status"] == "blocked" and any(code in source_result["error"].casefold() for code in terminal_codes)
                initial_source = next((item for item in sources if item["id"] == sid), {})
                with connect() as conn:
                    conn.execute("UPDATE sources SET health=?,last_successful_check=?,last_error=?,failure_category=?,access_restricted=?,retry_eligible=?,coverage_complete=0,updated_at=? WHERE id=?", (source_result["status"], initial_source.get("last_successful_check"), source_result["error"], "access_restriction" if terminal_access else "detail_or_coverage_failure", int(terminal_access), int(not terminal_access), now_iso(), sid))
        summary["sources_incomplete"] = sum(1 for result in summary["source_results"] if result["status"] != "success")

        # Evaluate previously persisted pending jobs as well as jobs acquired in this run.
        CURRENT_PROGRESS.update({"run_id": run_id, "stage": "evaluating", "message": "Evaluating job fit", "updated_at": now_iso()})
        pending_ids = {row["id"] for row in _pending_jobs(limit=100)} | acquired_job_ids
        cv_text = _load_cv()
        await _evaluate_and_explain(pending_ids, preferences, cv_text, summary)
        with connect() as conn:
            for row in conn.execute("SELECT DISTINCT j.id,e.fingerprint,e.result_json,jx.fingerprint AS explanation_fingerprint FROM jobs j JOIN job_evaluations je ON je.job_id=j.id JOIN evaluations e ON e.fingerprint=je.fingerprint LEFT JOIN job_explanations jx ON jx.job_id=j.id WHERE j.id IN (%s)" % (",".join("?" for _ in acquired_job_ids) or "NULL"), list(acquired_job_ids)).fetchall() if acquired_job_ids else []:
                result = json_load(row["result_json"], {})
                if result.get("recommendation_group") in {"priority", "worth_exploring", "adjacent"}:
                    summary["new_recommendations"] += 1
                    if result.get("recommendation_group") == "adjacent":
                        summary["adjacent_recommendations"] = summary.get("adjacent_recommendations", 0) + 1
                    provenance = job_provenance.get(row["id"], {})
                    for sid in provenance.get("sources", set()):
                        source_result = next((item for item in summary["source_results"] if item["id"] == sid), None)
                        if not source_result:
                            continue
                        source_result["relevant_recommendations"] += 1
                        source_result["provider_usage"]["jev_evaluations_attributed"] += int(row["fingerprint"] in summary["_jev_call_fingerprints"])
                        source_result["provider_usage"]["deepseek_explanations_attributed"] += int(row["explanation_fingerprint"] in summary["_deepseek_call_fingerprints"])
                        classes = provenance.get("query_classes", {}).get(sid, set())
                        for query_class in classes:
                            values = source_result["recommendations_by_query_class"]
                            values[query_class] = values.get(query_class, 0) + 1
                        if classes == {"planner_complement"}:
                            source_result["marginal_planner_relevant_jobs"] += 1
        summary["status"] = "partial" if summary["sources_incomplete"] or summary["errors"] else "success"
        if summary["new_discoveries"] == 0 and summary["sources_incomplete"] == 0:
            summary["message"] = "No new jobs found."
        elif summary["new_discoveries"] and summary["new_recommendations"] == 0 and summary["sources_incomplete"] == 0:
            summary["message"] = "New jobs found, but none match your preferences."
        elif summary["sources_incomplete"]:
            summary["message"] = "No new jobs found so far. Some sources could not be fully checked." if not summary["new_discoveries"] else "Some sources could not be fully checked."
        CURRENT_PROGRESS.update({"run_id": run_id, "stage": "finalizing", "message": "Finalizing recommendations", "updated_at": now_iso()})
        return _finish(run_id, summary)
    except Exception as exc:
        summary["status"] = "failed"
        summary["errors"].append(f"Sync: {exc.__class__.__name__}: {str(exc)[:300]}")
        return _finish(run_id, summary)


def _finish(run_id: str, summary: dict) -> dict:
    before = summary.pop("_usage_before", {})
    summary.pop("_jev_call_fingerprints", None)
    summary.pop("_deepseek_call_fingerprints", None)
    after = budget_usage()
    count_keys = ("tinysearch", "tinyfetch_urls", "jev_evaluations", "deepseek_planning", "deepseek_explanations", "tinyagent_runs")
    provider_usage = {key: max(0, int(after.get(key, 0)) - int(before.get(key, 0))) for key in count_keys}
    provider_usage["jev_input_tokens"] = max(0, int(after.get("jev_input_tokens", 0)) - int(before.get("jev_input_tokens", 0)))
    provider_usage["jev_output_tokens"] = max(0, int(after.get("jev_output_tokens", 0)) - int(before.get("jev_output_tokens", 0)))
    provider_usage["deepseek_input_tokens"] = max(0, int(after.get("deepseek_input_tokens", 0)) - int(before.get("deepseek_input_tokens", 0)))
    provider_usage["deepseek_output_tokens"] = max(0, int(after.get("deepseek_output_tokens", 0)) - int(before.get("deepseek_output_tokens", 0)))
    provider_usage["estimated_cost_usd"] = round(max(0.0, float(after.get("estimated_cost_usd", 0.0)) - float(before.get("estimated_cost_usd", 0.0))), 8)
    reserved = sum(float(value) for value in after.get("reserved_costs", {}).values())
    previous_reserved = sum(float(value) for value in before.get("reserved_costs", {}).values())
    provider_usage["reserved_cost_usd"] = round(max(0.0, reserved - previous_reserved), 8)
    provider_usage["conservative_cost_ceiling_usd"] = round(provider_usage["estimated_cost_usd"] + provider_usage["reserved_cost_usd"], 8)
    provider_usage["tinyfish_pricing_basis"] = "TinySearch and TinyFetch published as free within current daily/rate allowances"
    summary["provider_usage"] = provider_usage
    ended = now_utc().isoformat()
    summary["ended_at"] = ended
    with connect() as conn:
        conn.execute("UPDATE sync_runs SET status=?,ended_at=?,summary_json=? WHERE id=?", (summary.get("status", "failed"), ended, json.dumps(summary, ensure_ascii=False), run_id))
    CURRENT_PROGRESS.update({"run_id": run_id, "stage": "complete", "message": summary.get("message", "Refresh complete"), "updated_at": ended})
    return summary
