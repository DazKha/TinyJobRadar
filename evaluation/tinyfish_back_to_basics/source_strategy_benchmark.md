# TinySearch and TinyFetch source/strategy benchmark — 2026-12-06

## Useful-output result

Strategy E, public listing extraction followed by TinyFetch, produced the clearest HCMC shortlist: Glints yielded two audited HCMC Consider roles (Edtronaut and Reputyze Asia). Both have substantive JDs but unknown current availability. TopCV produced 44 more verified JDs and zero preferred-location Apply/Consider results; its strongest early-career role is a Da Nang internship. TMA produced one explicitly active-at-capture HCMC role, but Judge C says Skip because the JD asks for 5+ years in ML/data science and 2+ years in GenAI.

Simple English Search A added an HCMC LLM/agent post with an undisclosed employer and a junior NLP/on-device role with no stated location. Broad Search C added a middle-level HCMC post. Vietnamese B was represented by one fetched detail, which was expired and non-substantive. Domain-restricted D yielded the most posting URLs but its sampled detail results were mostly closed, out of scope or unresolved. **No strategy produced a verified currently-open HCMC/remote opportunity.**

## Search strategies A–D

All 14 TinySearch requests ran with DeepSeek planning disabled. Each query returned 10 raw results. Search results contained 74 valid posting-URL occurrences and 72 unique URLs after global deduplication (two cross-strategy duplicates). The detail sample allocation was uneven: A/B/C/D = 9/1/6/9. The comparison is descriptive, especially for Vietnamese B, rather than a controlled yield estimate.

| Strategy | TinySearch queries / results | Valid URL occurrences | Unique URLs | TinyFetch attempts / responses / full JDs | Judge B Apply / Consider / Needs Review | Availability in sample | Posting dates | Duplicates | Search latency | Outcome |
|---|---:|---:|---:|---:|---|---|---|---:|---:|---|
| A. Simple English | 3 / 30 | 9 | 9 | 5 / 3 | 0 / 2 / 6 | 8 unknown, 1 expired | 0 | 0 | 6.1 s | Klerio and an HCMC LLM/agent Facebook post are review leads; location/employer/availability remains uncertain. |
| B. Simple Vietnamese | 3 / 30 | 11 | 11 | 1 / 0 | 0 / 0 / 1 | 1 expired | 0 | 0 | 5.6 s | The single fetched CareerViet page was expired and had no substantive JD; sample too small to judge B fairly. |
| C. Broad role + location | 4 / 40 | 23 | 23 | 3 / 3 | 0 / 1 / 3 | 4 unknown, 2 expired | 1 | 0 | 9.6 s | One middle-level HCMC LLM/CV lead; three records were not scoreable. |
| D. Domain-restricted simple queries | 4 / 40 | 31 | 29 net-new after two cross-strategy duplicates | 7 / 7 | 0 / 4 / 2 | 2 unknown, 6 expired, 1 active-at-capture | 0 | 2 | 13.3 s | Highest raw URL yield; all four Consider labels were already expired. |

The 25 Search detail attempts returned 16 pages and 9 failures. They contained 14 individual vacancies and 13 substantive JDs; the remaining results were failed, expired or non-substantive. Across all 70 follow-up details, Judge B scored 58 pages: 12 Consider and 46 Skip, with 12 Needs Review for fetch failures or non-substantive pages. There were zero Apply labels. Consider labels include jobs outside the preferred location or already closed.

## Listing strategy E and sources

The original E pass fetched 10 public listings (801 links). Offline replay fixed TopCV Vietnamese `/viec-lam/` URL parsing and recovered 76 unique individual-posting candidates. The original 31 and all 45 pending listing URLs now have detail fetches; all 76 returned an individual vacancy with substantive JD text. Listing-link counts are not search-result counts.

| Source | Listing links / posting URLs | Verified substantive JDs | Judge B Apply / Consider (all locations) | HCMC/remote after Judge C audit | Active-at-capture evidence | Posting dates | Listing duplicates | Strategy E TinyFetch listing / detail URLs | Main failure or yield note |
|---|---:|---:|---:|---|---|---:|---:|---:|---|
| **Glints** | 86 / 28 | 28 | 1 / 16 | **2 Consider**; one was B Apply, one B Consider; both availability unknown | 0 explicit active | 0 | 0 | 1 / 28 | HCMC-filtered listing returned 23 Indonesia/Singapore and 3 Hanoi jobs; the two HCMC roles were the strongest audited yield. |
| **TopCV** | 545 / 44 | **44** after follow-up | 0 / 5 | 0; MekongAI is a Da Nang intern role (B88 Consider) | 44 listing pages had active-at-capture evidence | 0 | 0 | 1 / 44 | Excellent extraction yield, low personalized HCMC yield. |
| **TMA Solutions** | 25 / 3 | 3 total after follow-up | 0 / 1 | 0 after Judge C audit | 1 HCMC AI role explicitly active at capture | 0 | 0 | 1 / 3 | AI Engineer deadline Dec 31, 2026; seniority requirement makes it a skip. |
| **FPT Software** | 25 / 1 | 1 | 0 / 1 | 0; role is outside HCMC | 1 outside HCMC | 1 | 0 | 1 / 1 | AI Engineer Tier 2 in Nha Trang; page showed Nov 28, 2026 posting and Feb 26, 2027 deadline. |
| VietnamWorks AI category | 7 / 0 | 0 | 0 / 0 | 0 | — | 0 | 0 | 1 / 0 | No individual posting URLs; bounded references recovered 0/2. |
| JobsGO | 0 / 0 listing URLs | 0 | 0 / 0 | 0 verified | — | — | — | 1 / 0 | Listing page was bot-blocked; three A-D detail attempts also failed; Trivela remains snippet-only. |
| Anduin | 25 / 0 | 0 | 0 / 0 | 0 | — | 0 | 0 | 1 / 0 | Career-page links only. |
| GeoComply | 71 / 0 | 0 | 0 / 0 | 0 | — | 0 | 0 | 1 / 0 | Career-page links only. |
| VNG / Zalo Careers | 5 / 0; 12 / 0 | 0 | 0 / 0 | 0 | — | 0 | 0 | 2 / 0 | No individual target posting URL surfaced. |

The Strategy E table’s TinyFish URL counts are source-attributed. Search A–D counts are reported by strategy above, not reassigned to source rows. TinyFetch listing and detail work was batched, so its provider latency is available per batch rather than attributable to individual sources. Raw response files preserve those batch latencies; no batch time is allocated to a source.

Glints produced the most audited HCMC opportunities: two Consider roles, both with unknown current availability. TopCV produced five overall Consider labels among its 44 pages in the 45-page follow-up sample, but none were in the preferred location; the only early-career match was in Da Nang. TMA and FPT had active-at-capture evidence but failed the target location/seniority mix. VietnamWorks did not recover either archived reference.

**Acquisition choice:** keep public listing extraction followed by detail verification for explicitly watched job boards, and retain the short domain-restricted role/location TinySearch query as a low-cost complement. The listing path found the only HCMC Consider opportunities; domain-restricted search returned more URLs but its four Consider labels were all expired. The uneven search detail sample does not support a claim that English, Vietnamese, broad, or restricted queries have stable comparative yield.

## Freshness, judges and reference limits

Across the 70 follow-up details, Judge A found 59 individual vacancies, 58 substantive JDs, 46 active-at-capture, 14 unknown and 10 expired/unavailable. Only one page showed a publication date; 49 showed application deadlines, which were not treated as posting dates. Judge C independently flagged stale/closed pages, misleading AI titles, failed extraction and three new HCMC leads as review-only. See the structured judge files for evidence and corrections.

The bounded reference set contains two archived VietnamWorks HCMC jobs, kept separate from acquisition input. Current acquisition recovered 0/2. This is a result for those two URLs only and makes no broader recall claim. Judge assessments are model-based reference labels, not hiring ground truth.

## Latency and provider use

- Follow-up TinySearch: 14 requests, 140 results, 34.6 seconds summed query latency.
- Follow-up TinyFetch: 70 URLs in 7 batches, 61 provider responses and 9 failures; 260.0 seconds summed batch latency.
- Combined E + A–D: 14 Search requests and 111 Fetch URLs (10 listing URLs + 31 earlier details + 70 follow-up details); 12 TinyFetch requests total. No Jev, DeepSeek or TinyAgent calls were made in these benchmark phases.
- The authorized follow-up used exactly 14 Search and 70 Fetch units and $0.14 estimated ledger cost. Combined benchmark phase estimate: $0.181.

## Files

- `ranked_opportunities.md`: opportunity details first, with availability and eligibility caveats.
- `strategy_comparison_results.json`: normalized Search/Fetch candidates and usage.
- `source_strategy_benchmark.json`: structured source and query-strategy metrics.
- `judge_a_strategy_comparison.json`, `judge_b_strategy_comparison.json`, `judge_c_strategy_audit.json`: independent structured assessments.
- `raw/`: raw Search responses and TinyFetch batch outputs for inspection and replay.
