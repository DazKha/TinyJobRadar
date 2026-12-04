"""Compare cached DeepSeek and deterministic query plans on one watched source."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from db import connect
from models import SearchPlan
from providers.tinyfish import TinyFishClient
from services.discovery import _looks_like_posting, build_queries
from services.identity import canonicalize_url
from services.search_planner import deterministic_plan
from services.sync import _sources, load_preferences
from validation_budget import usage

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evaluation" / "search_plan_benchmark.json"


async def run():
    preferences = load_preferences()
    sources = _sources()
    if not sources:
        raise RuntimeError("Add a source before running the search-plan comparison")
    with connect() as conn:
        row = conn.execute("SELECT result_json FROM search_plans ORDER BY created_at DESC LIMIT 1").fetchone()
    if not row:
        raise RuntimeError("A cached DeepSeek plan is required; this script does not make planning calls")
    plans = {
        "deepseek_cached": SearchPlan.model_validate_json(row["result_json"]),
        "deterministic": deterministic_plan(preferences),
    }
    client = TinyFishClient()
    source = sources[0]
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "source": {"name": source["name"], "url": source["url"]}, "plans": {}}

    for name, plan in plans.items():
        unique = {}
        result_counts = []
        for query, domains in build_queries(source, preferences, plan):
            response = await client.search(query, include_domains=domains)
            rows = response.get("results", [])
            result_counts.append(len(rows))
            for item in rows:
                url = item.get("url") or ""
                try:
                    canonical = canonicalize_url(url)
                except ValueError:
                    continue
                host = (urlsplit(canonical).hostname or "").lower()
                source_host = TinyFishClient.domain_for(source["url"])
                if not (host == source_host or host.endswith("." + source_host)):
                    continue
                title = (item.get("title") or "").strip()
                snippet = (item.get("snippet") or "").strip()
                if not _looks_like_posting(title, url, snippet):
                    continue
                unique.setdefault(canonical, {"title": title, "url": canonical})
        report["plans"][name] = {
            "query_count": len(result_counts),
            "search_result_counts": result_counts,
            "valid_individual_posting_urls": len(unique),
            "leads": list(unique.values()),
        }
    a = set(item["url"] for item in report["plans"]["deepseek_cached"]["leads"])
    b = set(item["url"] for item in report["plans"]["deterministic"]["leads"])
    report["comparison"] = {
        "overlap": len(a & b),
        "deepseek_only": len(a - b),
        "deterministic_only": len(b - a),
        "deepseek_unique_urls": len(a),
        "deterministic_unique_urls": len(b),
    }
    report["provider_usage"] = usage()
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(run())
