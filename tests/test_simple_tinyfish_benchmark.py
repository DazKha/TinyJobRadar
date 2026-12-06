from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))

from simple_tinyfish_benchmark import (  # noqa: E402
    QUERY_STRATEGIES,
    canonical_url,
    individual_posting_url,
    listing_candidates,
)


def test_canonical_url_removes_tracking_and_rejects_excluded_host():
    assert canonical_url("https://www.topcv.vn/viec-lam/ai-engineer/123456.html?utm_source=x&placement=2#apply") == (
        "https://topcv.vn/viec-lam/ai-engineer/123456.html"
    )
    assert canonical_url("https://jobs.smartrecruiters.com/BoschGroup/123") is None
    assert canonical_url("https://topcv.vn/viec-lam/ai-engineer/123456.html?ta_source=x&u_sr_id=abc") == (
        "https://topcv.vn/viec-lam/ai-engineer/123456.html"
    )


def test_individual_posting_url_accepts_topcv_detail_and_rejects_listing():
    assert individual_posting_url("https://topcv.vn/viec-lam/ai-engineer/123456.html")
    assert not individual_posting_url("https://www.topcv.vn/tim-viec-lam-ai")
    assert not individual_posting_url("https://www.topcv.vn/viec-lam")


def test_lever_board_filters_are_not_vacancy_urls():
    from services.discovery import _individual_job_url

    assert not _individual_job_url("https://jobs.lever.co/geocomply-2?team=Engineering", "Geocomply 2")
    assert not _individual_job_url("https://jobs.lever.co/geocomply-2?location=Ho+Chi+Minh%2C+Vietnam", "Geocomply 2")
    assert _individual_job_url("https://jobs.lever.co/geocomply-2/4e25633d-46b5-4d0b-982a-49d75de27e3d", "Software Engineer Intern")


def test_listing_candidates_keep_relevant_job_links_and_exclude_profiles_and_banned_hosts():
    listing = {"source": "TopCV"}
    page = {"links": [
        "https://www.topcv.vn/viec-lam/ai-engineer/123456.html",
        "https://www.topcv.vn/cong-ty/ai-labs/123456.html",
        "https://jobs.smartrecruiters.com/BoschGroup/123456-ai-engineer",
        "https://www.topcv.vn/viec-lam/nhan-vien-kinh-doanh/123456.html",
    ]}
    candidates, links_seen = listing_candidates(listing, page)
    assert links_seen == 4
    assert [x["canonical_url"] for x in candidates] == ["https://topcv.vn/viec-lam/ai-engineer/123456.html"]


def test_search_queries_are_short_and_domain_restrictions_use_parameters():
    all_specs = [spec for batch in QUERY_STRATEGIES.values() for spec in batch]
    assert all(len(spec["query"].split()) <= 8 for spec in all_specs)
    assert all(" OR " not in spec["query"] and "site:" not in spec["query"] for spec in all_specs)
    assert all("include_domains" in spec for spec in QUERY_STRATEGIES["D_domain_restricted"])
