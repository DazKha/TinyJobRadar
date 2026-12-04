"""Small first-pass live test of TinySearch and TinyFetch.

Run from the repository root with: PYTHONPATH=backend python evaluation/live_probe.py
Every provider attempt is charged to runtime/live_validation_usage.json before sending.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from providers.tinyfish import TinyFishClient
from services.identity import canonicalize_url, extract_posted_date

from validation_budget import consume, usage

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "runtime" / "live_validation.sqlite3"
REPORT_PATH = ROOT / "evaluation" / "live_validation.json"


def initialize():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as db:
        db.execute("CREATE TABLE IF NOT EXISTS searches(query TEXT, result_count INTEGER, created_at TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS fetched_jobs(url TEXT PRIMARY KEY, title TEXT, company TEXT, posted_at TEXT, posted_at_raw TEXT, posted_at_source TEXT, jd_chars INTEGER, status TEXT, fetched_at TEXT)")


async def run():
    initialize()
    client = TinyFishClient()
    queries = [
        '"AI Engineer" intern "Ho Chi Minh City" Vietnam jobs careers',
        '"Backend Engineer" junior "Ho Chi Minh City" Vietnam job openings',
    ]
    found = {}
    search_summaries = []
    for query in queries:
        consume("tinysearch")
        result = await client.search(query, location="VN", language="en")
        rows = result.get("results", [])
        search_summaries.append({"query": query, "count": len(rows)})
        with sqlite3.connect(DB_PATH) as db:
            db.execute("INSERT INTO searches VALUES(?,?,?)", (query, len(rows), datetime.now(timezone.utc).isoformat()))
        for item in rows:
            url = item.get("url")
            if not url:
                continue
            try:
                canonical = canonicalize_url(url)
            except ValueError:
                continue
            title = item.get("title", "")
            if any(word in f"{title} {url}".lower() for word in ("engineer", "developer", "intern", "jobs", "careers", "job")):
                found.setdefault(canonical, {"url": url, "title": title, "snippet": item.get("snippet", "")})

    selected = list(found.values())[:5]
    if selected:
        consume("tinyfetch_urls", len(selected))
        result = await client.fetch([item["url"] for item in selected], live=True)
    else:
        result = {"results": [], "errors": []}
    response_map = {}
    for page in result.get("results", []):
        try:
            key = canonicalize_url(page.get("url", ""))
        except ValueError:
            continue
        response_map[key] = page
    error_map = {}
    for error in result.get("errors", []):
        try:
            error_map[canonicalize_url(error.get("url", ""))] = error.get("error")
        except ValueError:
            pass

    inspected = []
    now = datetime.now(timezone.utc)
    with sqlite3.connect(DB_PATH) as db:
        for item in selected:
            key = canonicalize_url(item["url"])
            page = response_map.get(key)
            if page:
                text = page.get("text") or ""
                published = extract_posted_date(text, now)
                row = {
                    "url": page.get("final_url") or item["url"],
                    "title": page.get("title") or item["title"],
                    "company": None,
                    "posted_at": str(published["posted_at"]) if published["posted_at"] else None,
                    "posted_at_raw": published["posted_at_raw"],
                    "posted_at_source": published["posted_at_source"],
                    "jd_chars": len(text.strip()),
                    "status": "page_read",
                }
            else:
                row = {"url": item["url"], "title": item["title"], "company": None, "posted_at": None, "posted_at_raw": None, "posted_at_source": None, "jd_chars": 0, "status": error_map.get(key, "fetch_missing")}
            db.execute("INSERT OR REPLACE INTO fetched_jobs VALUES(?,?,?,?,?,?,?,?,?)", (
                row["url"], row["title"], row["company"], row["posted_at"], row["posted_at_raw"],
                row["posted_at_source"], row["jd_chars"], row["status"], now.isoformat(),
            ))
            inspected.append(row)
    report = {
        "checked_at": now.isoformat(),
        "isolated_database": str(DB_PATH.relative_to(ROOT)),
        "search_requests": len(search_summaries),
        "searches": search_summaries,
        "unique_candidates": len(found),
        "fetch_urls": len(selected),
        "fetched_successfully": len(response_map),
        "fetch_errors": len(error_map),
        "jobs": inspected,
        "usage": usage(),
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(run())
