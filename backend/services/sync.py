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
from providers.deepseek import DeepSeekClient
from providers.jev import JevClient
from providers.tinyfish import ProviderError, TinyFishClient
from validation_budget import remaining
from services.discovery import _individual_job_url, _looks_like_posting, build_refinement_query, discover
from services.identity import (
    canonicalize_url,
    content_fingerprint,
    extract_posted_date,
    external_identity,
    relative_freshness,
    sha256_json,
    validate_public_url,
)
from services.matching import cv_cache_fingerprint, evaluation_fingerprint, explanation_fingerprint
from services.search_planner import get_search_plan

SYNC_LOCK = asyncio.Lock()
CURRENT_PROGRESS = {"run_id": None, "stage": "idle", "message": "Ready", "updated_at": None}
JOB_LINK = re.compile(r"(?i)(/jobs?/|/careers?/|greenhouse\.io/|lever\.co/|workdayjobs|ashbyhq\.com/|smartrecruiters\.com/)")
GENERIC_TITLES = {"careers", "jobs", "job search", "open positions", "all jobs", "search jobs", "job opportunities"}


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


def _source_names(source_ids: list[str]) -> tuple[list[dict], str | None]:
    if not source_ids:
        return [], None
    placeholders = ",".join("?" for _ in source_ids)
    with connect() as conn:
        rows = conn.execute(f"SELECT id,name,source_type,url FROM sources WHERE id IN ({placeholders})", source_ids).fetchall()
    values = [dict(row) for row in rows]
    company = next((row["name"] for row in values if row["source_type"] == "company"), None)
    return values, company


def _clean_page_text(raw: str) -> str:
    text = unescape(raw or "")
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


def _extract_job(page: dict, candidate: dict, sources: list[dict], observed_at: datetime) -> dict:
    raw_text = page.get("text") or ""
    text = _clean_page_text(raw_text)
    title = (page.get("title") or "").strip()
    if not title or title.casefold() in GENERIC_TITLES:
        title = next((line.strip() for line in raw_text.splitlines() if line.strip().startswith("#")), "").lstrip("# ").strip()
    title = re.sub(r"\s+[|–—-]\s+(?:careers?|jobs?|job search).*?$", "", title, flags=re.I).strip()
    if not title or title.casefold() in GENERIC_TITLES:
        raise ValueError("Posting page did not provide a job-specific title")
    company = _extract_labeled(text, r"company|employer|hiring organization|legal entity")
    source_company = next((item["name"] for item in sources if item["source_type"] == "company"), None)
    posting_host = (urlsplit(page.get("final_url") or page.get("url") or candidate["original_url"]).hostname or "").lower()
    source_host = next((urlsplit(item["url"]).hostname or "" for item in sources if item["source_type"] == "company"), "").lower()
    if not company and source_company and posting_host != source_host:
        company_terms = [term for term in re.findall(r"[\w]+", source_company.casefold()) if term not in {"careers", "career", "jobs", "job", "company", "board"}]
        if company_terms and not any(term in text.casefold() for term in company_terms):
            raise ValueError("Posting page did not verify the watched employer")
    company = company or source_company
    if not company:
        raise ValueError("Company was not verifiable from the posting page or company watchlist source")
    description = text.strip()
    if len(description) < 450:
        raise ValueError("Posting page did not contain a substantive job description")
    location = _extract_labeled(text, r"location|job location|work location|勤務地")
    if not location:
        maybe = re.search(r"(?i)\b(Ho Chi Minh City|HCMC|Hồ Chí Minh City|Hồ Chí Minh|Hanoi|Da Nang)(?:,\s*Vietnam)?\b", text[:6000])
        location = maybe.group(0).strip() if maybe else None
    employment = "Internship" if re.search(r"\bintern(?:ship)?\b", title, flags=re.I) else _extract_labeled(text, r"employment type|job type|work type|employment")
    if not employment:
        match = re.search(r"(?i)\b(full[- ]time|part[- ]time|internship|contract|temporary)\b", text[:5000])
        employment = match.group(1) if match else None
    posted = extract_posted_date(raw_text, observed_at)
    final_url = page.get("final_url") or page.get("url") or candidate["original_url"]
    job_url = validate_public_url(final_url)
    external_namespace, external_id = external_identity(job_url)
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
            content_changed = prev_fp != fp
            old_posted = date.fromisoformat(existing["posted_at"]) if existing["posted_at"] else None
            new_posted = details.get("posted_at")
            publication_conflict = bool(existing["publication_conflict"])
            repost = False
            if new_posted and new_posted > observed_at.date() + timedelta(days=1):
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
            conn.execute(
                "UPDATE jobs SET title=?,company=?,location=?,employment_type=?,description=?,posted_at=?,posted_at_raw=?,posted_at_source=?,posted_at_confidence=?,apply_url=COALESCE(?,apply_url),external_namespace=COALESCE(?,external_namespace),external_id=COALESCE(?,external_id),content_fingerprint=?,last_seen_at=?,last_verified_at=?,content_changed_at=?,publication_conflict=? WHERE id=?",
                (details["title"], details["company"], details.get("location"), details.get("employment_type"), details["description"], posted_at, posted_at_raw, posted_at_source, posted_at_confidence, details.get("apply_url"), details.get("external_namespace"), details.get("external_id"), fp, timestamp, timestamp, timestamp if content_changed else existing["content_changed_at"], int(publication_conflict), job_id),
            )
            if new_posted and new_posted != old_posted:
                conn.execute("INSERT INTO job_publication_history(job_id,posted_at,posted_at_raw,evidence_source,confidence,observed_at,event_type) VALUES(?,?,?,?,?,?,?)", (job_id, new_posted.isoformat(), details.get("posted_at_raw"), details.get("posted_at_source"), details.get("posted_at_confidence") or "low", timestamp, "repost" if repost else "initial"))
            if publication_conflict:
                conn.execute("INSERT INTO job_publication_history(job_id,posted_at,posted_at_raw,evidence_source,confidence,observed_at,event_type) VALUES(?,?,?,?,?,?,?)", (job_id, details.get("posted_at").isoformat() if details.get("posted_at") else None, details.get("posted_at_raw"), details.get("posted_at_source"), "low", timestamp, "conflict"))
        else:
            job_id = str(uuid.uuid4())
            date_value = details.get("posted_at")
            if date_value and date_value > observed_at.date() + timedelta(days=1):
                date_value = None
            conn.execute(
                "INSERT INTO jobs(id,title,company,location,employment_type,description,posted_at,posted_at_raw,posted_at_source,posted_at_confidence,job_url,apply_url,external_namespace,external_id,content_fingerprint,first_seen_at,last_seen_at,last_verified_at,content_changed_at,publication_conflict) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, details["title"], details["company"], details.get("location"), details.get("employment_type"), details["description"], date_value.isoformat() if date_value else None, details.get("posted_at_raw") if date_value else None, details.get("posted_at_source") if date_value else None, details.get("posted_at_confidence") if date_value else None, details["job_url"], details.get("apply_url"), details.get("external_namespace"), details.get("external_id"), fp, timestamp, timestamp, timestamp, None, int(bool(details.get("posted_at") and not date_value))),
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
        row = conn.execute("SELECT source_ids_json FROM candidates WHERE canonical_url=?", (candidate["canonical_url"],)).fetchone()
        ids = set(json_load(row["source_ids_json"], [])) if row else set()
        ids.update(candidate.get("source_ids", []))
        conn.execute(
            "INSERT INTO candidates(canonical_url,original_url,title,snippet,source_ids_json,status,attempts,last_error,first_seen_at,last_seen_at) VALUES(?,?,?,?,?,'queued',0,NULL,?,?) "
            "ON CONFLICT(canonical_url) DO UPDATE SET title=COALESCE(excluded.title,candidates.title),snippet=COALESCE(excluded.snippet,candidates.snippet),source_ids_json=excluded.source_ids_json,last_seen_at=excluded.last_seen_at",
            (candidate["canonical_url"], candidate["original_url"], candidate.get("title"), candidate.get("snippet"), json.dumps(sorted(ids)), timestamp, timestamp),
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
        output.append({"canonical_url": canonical, "original_url": url, "title": None, "snippet": "Posting link found on watched listing page", "source_ids": [source["id"]]})
    return output


async def _listing_links(source: dict, client: TinyFishClient, semaphore: asyncio.Semaphore) -> tuple[list[dict], str, str | None, int]:
    with connect() as conn:
        cached = conn.execute("SELECT * FROM source_listing_cache WHERE source_id=?", (source["id"],)).fetchone()
    if cached:
        fetched = datetime.fromisoformat(cached["fetched_at"])
        cache_age = timedelta(days=3) if cached["status"] == "success" else timedelta(hours=1)
        if now_utc() - fetched < cache_age:
            return _link_candidates(source, json_load(cached["links_json"], [])), cached["status"], cached["error"], 0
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
        listing_error = None if candidates else "Listing page did not expose individual posting links"
        _cache_listing(source["id"], links, status, listing_error, now_iso())
        return candidates, status, listing_error, 1
    except Exception as exc:
        error = f"{exc.__class__.__name__}: {str(exc)[:180]}"
        _cache_listing(source["id"], [], "failed", error, now_iso())
        return [], "failed", error, 1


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


async def _evaluate_and_explain(job_ids: set[str], preferences: dict, cv_text: str | None, summary: dict) -> None:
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
                conn.execute("INSERT OR REPLACE INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, fp, now_iso()))
                if fp not in cached_fingerprints:
                    cached_fingerprints.add(fp)
                    summary["jev_cache_hits"] += 1
                continue
            current = conn.execute("SELECT 1 FROM job_evaluations WHERE job_id=? AND fingerprint=?", (job_id, fp)).fetchone()
            if current:
                continue
            unique_misses.setdefault(fp, {"job": job, "job_ids": []})["job_ids"].append(job_id)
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
                result = await jev.evaluate(item["job"], preferences, cv_text)
                usage = result.pop("usage", {})
                with connect() as conn:
                    conn.execute("INSERT OR REPLACE INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,?)", (fp, json.dumps(result), result.get("model", settings.jev_model), "job-fit-v1", "jev-fit-v1", usage.get("input_tokens"), usage.get("output_tokens"), now_iso(), cv_fingerprint))
                    for jid in item["job_ids"]:
                        conn.execute("INSERT OR REPLACE INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (jid, fp, now_iso()))
                summary["jev_evaluations"] += 1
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
    eligible: dict[str, dict] = {}
    with connect() as conn:
        for jid in job_ids:
            row = conn.execute(
                "SELECT j.*,e.result_json FROM jobs j JOIN job_evaluations je ON je.job_id=j.id "
                "JOIN evaluations e ON e.fingerprint=je.fingerprint WHERE j.id=?",
                (jid,),
            ).fetchone()
            if not row:
                continue
            job = dict(row)
            evaluation = json_load(job.pop("result_json"), {})
            if evaluation.get("decision") not in {"strong", "possible"}:
                continue
            eval_fp = evaluation_fingerprint(job, preferences, cv_text)
            exp_fp = explanation_fingerprint(job, evaluation, cv_text, preferences)
            cached = conn.execute("SELECT 1 FROM explanations WHERE fingerprint=?", (exp_fp,)).fetchone()
            if cached:
                conn.execute("INSERT OR REPLACE INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (jid, exp_fp, now_iso()))
                summary["deepseek_cache_hits"] += 1
            else:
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
                explanation, usage = await deepseek.explain(job, preferences, evaluation, cv_text)
                with connect() as conn:
                    conn.execute("INSERT OR REPLACE INTO explanations(fingerprint,evaluation_fingerprint,result_json,model,prompt_version,input_tokens,output_tokens,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,?,?,?)", (exp_fp, eval_fp, explanation.model_dump_json(), settings.deepseek_model, "deepseek-explanation-v2", usage.get("prompt_tokens"), usage.get("completion_tokens"), now_iso(), cv_fingerprint))
                    for jid in item["job_ids"]:
                        conn.execute("INSERT OR REPLACE INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (jid, exp_fp, now_iso()))
                summary["deepseek_explanations"] += 1
                summary["deepseek_input_tokens"] += int(usage.get("prompt_tokens", 0) or 0)
                summary["deepseek_output_tokens"] += int(usage.get("completion_tokens", 0) or 0)
            except Exception as exc:
                summary["explanation_failures"] += 1
                usage = getattr(exc, "usage", {})
                summary["deepseek_input_tokens"] += int(usage.get("prompt_tokens", 0) or 0)
                summary["deepseek_output_tokens"] += int(usage.get("completion_tokens", 0) or 0)
                summary["errors"].append(f"DeepSeek explanation: {exc.__class__.__name__}: {str(exc)[:180]}")

    await asyncio.gather(*(explain_one(fp, item) for fp, item in explain_items))


async def refresh(trigger_type: str = "manual", source_id: str | None = None) -> dict:
    if SYNC_LOCK.locked():
        raise RuntimeError("A refresh is already running")
    async with SYNC_LOCK:
        return await _refresh_locked(trigger_type, source_id)


async def _refresh_locked(trigger_type: str, source_id: str | None) -> dict:
    started = now_utc()
    run_id = str(uuid.uuid4())
    CURRENT_PROGRESS.update({"run_id": run_id, "stage": "checking", "message": "Checking watched websites", "updated_at": started.isoformat()})
    with connect() as conn:
        conn.execute("INSERT INTO sync_runs(id,status,started_at,summary_json,trigger_type) VALUES(?,?,?,?,?)", (run_id, "running", started.isoformat(), "{}", trigger_type))
    summary = {
        "run_id": run_id, "status": "running", "started_at": started.isoformat(), "sources_checked": 0,
        "sources_incomplete": 0, "new_discoveries": 0, "recently_posted": 0,
        "newly_discovered_older": 0, "new_since_last_refresh": 0, "reposted_jobs": 0,
        "updated_jobs": 0, "already_known_jobs": 0, "new_recommendations": 0,
        "duplicate_reconciliations": 0, "detail_fetches_avoided": 0,
        "listing_fetch_urls": 0, "detail_fetch_urls": 0, "jev_evaluations": 0,
        "refinement_llm_requests": 0, "refinement_search_queries": 0,
        "jev_cache_hits": 0, "deepseek_explanations": 0, "deepseek_cache_hits": 0,
        "evaluation_failures": 0, "explanation_failures": 0, "evaluation_deferred": 0,
        "explanation_deferred": 0, "jev_input_tokens": 0, "jev_output_tokens": 0,
        "deepseek_input_tokens": 0, "deepseek_output_tokens": 0, "errors": [], "source_results": [],
    }
    acquired_job_ids: set[str] = set()
    try:
        preferences = load_preferences()
        sources = _sources(enabled_only=True)
        if source_id:
            sources = [source for source in sources if source["id"] == source_id]
        if not sources:
            summary["status"] = "no_sources"
            summary["message"] = "Add and enable a source to start your radar."
            return _finish(run_id, summary)

        plan, plan_hit, plan_error, plan_usage = await get_search_plan(preferences)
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
        detail_metrics = {source["id"]: {"attempted": 0, "verified": 0} for source in sources}
        detail_failures: dict[str, list[str]] = {}
        # Refresh source listing snapshots before search, within a small per-run fetch budget.
        for source in sources:
            if listing_used < listing_budget:
                before = now_utc()
                links, listing_status, listing_error, attempted = await _listing_links(source, client, listing_sem)
                listing_used += attempted
                summary["listing_fetch_urls"] += attempted
                listing_states[source["id"]] = (listing_status, listing_error)
                for candidate in links:
                    current = global_candidates.setdefault(candidate["canonical_url"], candidate)
                    current["source_ids"] = sorted(set(current.get("source_ids", [])) | set(candidate.get("source_ids", [])))
            else:
                listing_states[source["id"]] = ("partial", "listing fetch budget exhausted")

        async def search_source(source: dict):
            return await discover(source, preferences, plan, client, search_sem)

        search_results = await asyncio.gather(*(search_source(source) for source in sources), return_exceptions=True)
        for source, result in zip(sources, search_results):
            listing_status, listing_error = listing_states.get(source["id"], ("partial", "listing page was not checked"))
            if isinstance(result, Exception):
                source_task_results.append({"source": source, "candidates": [], "errors": [f"{result.__class__.__name__}: {str(result)[:200]}"], "query_count": 0, "listing_status": listing_status, "listing_error": listing_error, "diagnostics": {"search_result_count": 0, "valid_posting_urls": 0, "rejected_results": 0, "rejection_ratio": 0.0}})
                continue
            candidates, errors, query_count, diagnostics = result
            source_task_results.append({"source": source, "candidates": candidates, "errors": errors, "query_count": query_count, "listing_status": listing_status, "listing_error": listing_error, "diagnostics": diagnostics})

        # Refine only when the returned result set contains concrete evidence of poor URL quality.
        # One batched DeepSeek request can suggest at most one role phrase per eligible source.
        eligible_refinements = [
            entry for entry in source_task_results
            if entry["diagnostics"]["search_result_count"] >= 5
            and entry["diagnostics"]["rejection_ratio"] >= 0.60
        ]
        if eligible_refinements and settings.deepseek_api_key:
            if settings.live_validation_mode and remaining("deepseek_planning") <= 0:
                summary["refinement_skipped"] = "approved DeepSeek planning/refinement cap reached"
            else:
                diagnostics = []
                for entry in eligible_refinements:
                    source = entry["source"]
                    diagnostics.append({
                        "source_id": source["id"],
                        "source_name": source["name"],
                        "source_type": source["source_type"],
                        "domain": TinyFishClient.domain_for(source["url"]),
                        **entry["diagnostics"],
                    })
                try:
                    summary["refinement_llm_requests"] = 1
                    suggestions, refinement_usage = await DeepSeekClient().refine_searches(preferences, plan, diagnostics)
                    summary["deepseek_input_tokens"] += int(refinement_usage.get("prompt_tokens", 0) or 0)
                    summary["deepseek_output_tokens"] += int(refinement_usage.get("completion_tokens", 0) or 0)
                    by_id = {entry["source"]["id"]: entry for entry in eligible_refinements}
                    for suggestion in suggestions:
                        entry = by_id.get(suggestion["source_id"])
                        if not entry:
                            continue
                        query, domains = build_refinement_query(entry["source"], preferences, suggestion["keyword"], plan)
                        if settings.live_validation_mode and remaining("tinysearch") <= 0:
                            entry["errors"].append("TinySearch refinement skipped: approved request cap reached")
                            continue
                        entry["query_count"] += 1
                        summary["refinement_search_queries"] += 1
                        try:
                            async with search_sem:
                                response = await client.search(query, include_domains=domains)
                            results = response.get("results", [])
                            entry["diagnostics"]["refinement_result_count"] = len(results)
                            for result in results:
                                raw_url = result.get("url") or ""
                                try:
                                    public_url = validate_public_url(raw_url)
                                    canonical = canonicalize_url(public_url)
                                except ValueError:
                                    entry["diagnostics"]["rejected_results"] += 1
                                    continue
                                host = (urlsplit(canonical).hostname or "").lower()
                                domain = TinyFishClient.domain_for(entry["source"]["url"])
                                if host != domain and not host.endswith("." + domain):
                                    entry["diagnostics"]["rejected_results"] += 1
                                    continue
                                title = (result.get("title") or "").strip()
                                snippet = (result.get("snippet") or "").strip()
                                if not _looks_like_posting(title, raw_url, snippet):
                                    entry["diagnostics"]["rejected_results"] += 1
                                    continue
                                candidate = {
                                    "canonical_url": canonical, "original_url": public_url,
                                    "title": title, "snippet": snippet,
                                    "source_ids": [entry["source"]["id"]],
                                }
                                existing_candidate = next((item for item in entry["candidates"] if item["canonical_url"] == canonical), None)
                                if not existing_candidate:
                                    entry["candidates"].append(candidate)
                                    entry["diagnostics"]["valid_posting_urls"] += 1
                        except Exception as exc:
                            entry["errors"].append(f"Refinement search: {exc.__class__.__name__}: {str(exc)[:180]}")
                except Exception as exc:
                    usage = getattr(exc, "usage", {})
                    summary["deepseek_input_tokens"] += int(usage.get("prompt_tokens", 0) or 0)
                    summary["deepseek_output_tokens"] += int(usage.get("completion_tokens", 0) or 0)
                    error = f"Search refinement: {exc.__class__.__name__}: {str(exc)[:180]}"
                    summary["errors"].append(error)
                    for entry in eligible_refinements:
                        entry["errors"].append(error)
        elif eligible_refinements:
            summary["refinement_skipped"] = "DeepSeek key is not configured"

        for entry in source_task_results:
            for candidate in entry["candidates"]:
                current = global_candidates.setdefault(candidate["canonical_url"], candidate)
                current["source_ids"] = sorted(set(current.get("source_ids", [])) | set(candidate.get("source_ids", [])))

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
                status = "blocked" if listing_error in {"bot_blocked", "login_required"} else "failed"
            error_text = "; ".join(errors + ([listing_error] if listing_error else []))[:500] or None
            with connect() as conn:
                conn.execute("UPDATE sources SET health=?,last_check=?,last_successful_check=?,last_error=?,updated_at=? WHERE id=?", (status, now_iso(), now_iso() if status in {"success", "partial"} else None, error_text, now_iso(), source["id"]))
            summary["sources_checked"] += 1
            summary["sources_incomplete"] += int(status != "success")
            summary["source_results"].append({"id": source["id"], "name": source["name"], "status": status, "search_queries": query_count, "candidate_count": len(candidates), "listing_status": listing_status, "search_diagnostics": entry["diagnostics"], "error": error_text})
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
            queued = conn.execute("SELECT * FROM candidates WHERE status='queued' OR (status='failed' AND attempts<3 AND next_attempt_at<=?) ORDER BY attempts ASC,first_seen_at ASC LIMIT 200", (timestamp,)).fetchall()
        unseen_candidates = [dict(row) for row in queued]
        unseen_candidates = [{**item, "source_ids": json_load(item.get("source_ids_json"), [])} for item in unseen_candidates]
        active_source_ids = {source["id"] for source in sources}
        unseen_candidates = [item for item in unseen_candidates if active_source_ids.intersection(item.get("source_ids", []))]
        work = unseen_candidates + list(existing_due.values())
        # De-duplicate URL aliases globally before any detail request.
        selected: dict[str, dict] = {}
        for item in work:
            selected.setdefault(item["canonical_url"], item)
        budget = max(0, min(80, settings.detail_fetch_budget))
        if settings.live_validation_mode:
            budget = min(budget, remaining("tinyfetch_urls"))
        chosen = list(selected.values())[:budget]
        summary["detail_fetch_urls"] = len(chosen)
        deferred = max(0, len(selected) - len(chosen))
        summary["candidates_deferred"] = deferred
        fetch_sem = asyncio.Semaphore(2)
        for start_idx in range(0, len(chosen), 10):
            batch = chosen[start_idx:start_idx + 10]
            try:
                async with fetch_sem:
                    fetched = await client.fetch([item["original_url"] for item in batch], live=True)
            except Exception as exc:
                fetched = {"results": [], "errors": [{"url": item["original_url"], "error": exc.__class__.__name__} for item in batch]}
            pages = {}
            errors = {}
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
                try:
                    if not page:
                        code = errors.get(key, "fetch_missing")
                        attempts = int(item.get("attempts") or 0) + 1
                        delay = min(24, 2 ** attempts)
                        with connect() as conn:
                            conn.execute("UPDATE candidates SET status='failed',attempts=?,last_error=?,next_attempt_at=? WHERE canonical_url=?", (attempts, code, (now_utc() + timedelta(hours=delay)).isoformat(), key))
                        summary["errors"].append(f"TinyFetch {code}: {key}")
                        for sid in source_ids:
                            detail_failures.setdefault(sid, []).append(f"TinyFetch {code}")
                        continue
                    sources_for_job, _ = _source_names(item.get("source_ids", []))
                    observed = now_utc()
                    details = _extract_job(page, item, sources_for_job, observed)
                    job_id, classification, is_new = _persist_job(details, item, observed)
                    acquired_job_ids.add(job_id)
                    for sid in source_ids:
                        detail_metrics[sid]["verified"] += 1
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
                    elif classification == "updated":
                        summary["updated_jobs"] += 1
                    elif classification == "duplicate_reconciled":
                        summary["duplicate_reconciliations"] += 1
                    else:
                        summary["already_known_jobs"] += 1
                    with connect() as conn:
                        conn.execute("UPDATE candidates SET status='resolved',last_error=NULL,next_attempt_at=NULL WHERE canonical_url=?", (key,))
                except Exception as exc:
                    attempts = int(item.get("attempts") or 0) + 1
                    code = str(exc)[:240]
                    with connect() as conn:
                        conn.execute("UPDATE candidates SET status='needs_review',attempts=?,last_error=?,next_attempt_at=? WHERE canonical_url=?", (attempts, code, (now_utc() + timedelta(hours=24)).isoformat(), key))
                    summary["errors"].append(f"Job verification: {exc.__class__.__name__}: {str(exc)[:180]}")
                    for sid in source_ids:
                        detail_failures.setdefault(sid, []).append(f"Job verification: {exc.__class__.__name__}")

        # A discovery query can succeed while most posting pages remain unverifiable.
        for source_result in summary["source_results"]:
            sid = source_result["id"]
            metrics = detail_metrics.get(sid, {"attempted": 0, "verified": 0})
            source_result["detail_candidates"] = metrics["attempted"]
            source_result["verified_jobs"] = metrics["verified"]
            failures = detail_failures.get(sid, [])
            if failures:
                source_result["status"] = "partial" if source_result["status"] != "failed" else "failed"
                combined_error = "; ".join(filter(None, [source_result.get("error"), f"{len(failures)} posting page(s) could not be verified"]))
                source_result["error"] = combined_error[:500]
                with connect() as conn:
                    conn.execute("UPDATE sources SET health=?,last_error=?,updated_at=? WHERE id=?", (source_result["status"], source_result["error"], now_iso(), sid))
        summary["sources_incomplete"] = sum(1 for result in summary["source_results"] if result["status"] != "success")

        # Evaluate previously persisted pending jobs as well as jobs acquired in this run.
        CURRENT_PROGRESS.update({"run_id": run_id, "stage": "evaluating", "message": "Evaluating job fit", "updated_at": now_iso()})
        pending_ids = {row["id"] for row in _pending_jobs(limit=100)} | acquired_job_ids
        cv_text = _load_cv()
        await _evaluate_and_explain(pending_ids, preferences, cv_text, summary)
        with connect() as conn:
            for row in conn.execute("SELECT DISTINCT j.id,e.result_json FROM jobs j JOIN job_evaluations je ON je.job_id=j.id JOIN evaluations e ON e.fingerprint=je.fingerprint WHERE j.id IN (%s)" % (",".join("?" for _ in acquired_job_ids) or "NULL"), list(acquired_job_ids)).fetchall() if acquired_job_ids else []:
                result = json_load(row["result_json"], {})
                if result.get("decision") in {"strong", "possible"}:
                    summary["new_recommendations"] += 1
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
    ended = now_utc().isoformat()
    summary["ended_at"] = ended
    with connect() as conn:
        conn.execute("UPDATE sync_runs SET status=?,ended_at=?,summary_json=? WHERE id=?", (summary.get("status", "failed"), ended, json.dumps(summary, ensure_ascii=False), run_id))
    CURRENT_PROGRESS.update({"run_id": run_id, "stage": "complete", "message": summary.get("message", "Refresh complete"), "updated_at": ended})
    return summary
