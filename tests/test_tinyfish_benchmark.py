from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


benchmark = _load("tinyfish_benchmark_script", "evaluation/run_tinyfish_acquisition_benchmark.py")
prepare_db = _load("tinyfish_benchmark_db_prep", "evaluation/prepare_tinyfish_benchmark_db.py")


def test_manifest_has_only_the_six_approved_public_sources():
    manifest = benchmark._load_manifest()
    assert {source["id"] for source in manifest["sources"]} == {
        "zalo", "fpt_software", "kms", "tma", "elca_vietnam", "vietnamworks",
    }
    assert all("smartrecruiters" not in source["url"].casefold() for source in manifest["sources"])
    assert all("bosch" not in source["url"].casefold() for source in manifest["sources"])


def test_job_board_query_targets_vietnamworks_jobs_not_the_board_as_an_employer():
    source = next(row for row in benchmark._load_manifest()["sources"] if row["id"] == "vietnamworks")
    query = benchmark._search_query(source, benchmark._load_manifest()["preferences"])
    assert query.startswith("site:vietnamworks.com")
    assert '"VietnamWorks"' not in query
    assert "AI Engineer" in query and "Ho Chi Minh City" in query


def test_posting_url_validation_rejects_general_pages_and_excluded_hosts():
    source = next(row for row in benchmark._load_manifest()["sources"] if row["id"] == "fpt_software")
    assert benchmark._is_posting_url(source, "https://career.fpt-software.com/jobs/ai-engineer-tier2-nt", "AI Engineer")
    assert not benchmark._is_posting_url(source, "https://career.fpt-software.com/jobs-search", "Jobs")
    assert not benchmark._is_posting_url(source, "https://jobs.smartrecruiters.com/FPT/1234567", "AI Engineer")


def test_production_listing_link_parser_accepts_tma_public_postings(isolated_db):
    import asyncio

    from db import connect
    from services.sync import _cache_listing, _link_candidates, _listing_links, now_iso

    source = {"id": "tma", "url": "https://www.tma.vn/tuyen-dung/viec-lam", "source_type": "company"}
    urls = ["https://www.tma.vn/tuyen-dung/chi-tiet/ai-engineer-1091"]
    assert [item["original_url"] for item in _link_candidates(source, urls)] == urls
    stamp = now_iso()
    with connect() as conn:
        conn.execute("INSERT INTO sources(id,name,url,source_type,enabled,health,created_at,updated_at) VALUES('tma','TMA Solutions',?,'company',1,'partial',?,?)", (source["url"], stamp, stamp))
    _cache_listing("tma", urls, "partial", "interaction_required: public listing exposed no individual posting links", stamp)

    class NoFetch:
        async def fetch(self, *_args, **_kwargs):
            raise AssertionError("Fresh cached listing links should be reparsed without a network call")

    candidates, status, error, attempted = asyncio.run(_listing_links(source, NoFetch(), asyncio.Semaphore(1)))
    assert candidates and status == "success" and error is None and attempted == 0


def test_tinyfetch_extraction_recovers_specific_titles_and_fpt_post_date():
    from datetime import datetime, timezone
    from services.sync import _extract_job

    source = {"id": "fpt_software", "name": "FPT Software Careers", "source_type": "company", "url": "https://career.fpt-software.com/jobs-search"}
    url = "https://career.fpt-software.com/jobs/ai-engineer-tier2-nt"
    body = "Post Date: November 28, 2026\nFull-time\nResponsibilities\n" + ("Build AI applications, RAG systems, and production software for customers. " * 12)
    candidate = {"canonical_url": url, "original_url": url, "title": "career.fpt-software.com/jobs/ai-engineer-tier2-nt", "snippet": "AI Engineer - Full-time Post Date: November 28, 2026", "source_ids": ["fpt_software"]}
    details = _extract_job({"url": url, "final_url": url, "title": "Career FPT Software - FPT Software", "text": body}, candidate, [source], datetime(2026, 12, 6, tzinfo=timezone.utc))
    assert details["title"] == "AI Engineer"
    assert details["posted_at"].isoformat() == "2026-11-28"
    assert details["posted_at_source"] == "visible_text"
    assert details["date_evidence"][0]["raw"] == "November 28, 2026"


def test_tma_tinyfetch_title_uses_the_public_posting_slug():
    from datetime import datetime, timezone
    from services.sync import _extract_job

    source = {"id": "tma", "name": "TMA Solutions Careers", "source_type": "company", "url": "https://www.tma.vn/tuyen-dung/viec-lam"}
    url = "https://www.tma.vn/tuyen-dung/chi-tiet/ai-engineer-1091"
    body = "TMA Solutions\n4,000 engineers\nAI Engineer\nJob Summary\n" + ("Build and deploy LLM applications, RAG systems, AI agents, and workflow automation. " * 12)
    candidate = {"canonical_url": url, "original_url": url, "title": None, "snippet": "Posting link found on watched listing page", "source_ids": ["tma"]}
    details = _extract_job({"url": url, "final_url": url, "title": "Chi tiết", "text": body}, candidate, [source], datetime(2026, 12, 6, tzinfo=timezone.utc))
    assert details["title"] == "AI Engineer"


def test_strategy_overlap_is_preserved_in_candidate_registry(monkeypatch):
    persisted = []
    monkeypatch.setattr(benchmark, "_persist_candidate", lambda candidate, timestamp: persisted.append(candidate.copy()))
    source = next(row for row in benchmark._load_manifest()["sources"] if row["id"] == "fpt_software")
    global_candidates = {}
    first = benchmark._candidate_for(source, "https://career.fpt-software.com/jobs/ai-engineer-tier2-nt", title="AI Engineer", snippet="LLM", method=benchmark.METHOD_A, rank=0)
    second = benchmark._candidate_for(source, "https://career.fpt-software.com/jobs/ai-engineer-tier2-nt", title="AI Engineer", snippet="LLM", method=benchmark.METHOD_B, rank=0)
    benchmark._merge_candidates(global_candidates, [first], benchmark.METHOD_A, "2026-12-06T00:00:00+00:00")
    benchmark._merge_candidates(global_candidates, [second], benchmark.METHOD_B, "2026-12-06T00:00:01+00:00")
    stored = next(iter(global_candidates.values()))
    assert stored["strategy_labels_by_source"]["fpt_software"] == [benchmark.METHOD_A, benchmark.METHOD_B]
    assert len(persisted) == 2


def test_isolated_database_seeds_only_sources_and_refuses_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(prepare_db, "ROOT", tmp_path)
    monkeypatch.setattr(prepare_db, "SOURCE_MANIFEST", ROOT / "evaluation" / "tinyfish_benchmark_sources.json")
    database = tmp_path / "runtime" / "benchmark.sqlite3"
    result = prepare_db.prepare(database)
    assert result["counts"] == {"sources": 6, "jobs": 0, "candidates": 0, "evaluations": 0, "explanations": 0}
    from config import settings
    from db import connect

    previous_path = settings.database_path
    try:
        settings.database_path = database
        with connect() as conn:
            rows = conn.execute("SELECT id,url FROM sources ORDER BY id").fetchall()
            assert len(rows) == 6
            assert all("smartrecruiters" not in row["url"].casefold() for row in rows)
            assert all("bosch" not in row["url"].casefold() for row in rows)
    finally:
        settings.database_path = previous_path
    with pytest.raises(FileExistsError):
        prepare_db.prepare(database)
