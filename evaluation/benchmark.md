# Live validation benchmark

- **Run date:** 2026-12-04 (Asia/Ho_Chi_Minh)
- **Test source:** [Bosch SmartRecruiters careers](https://jobs.smartrecruiters.com/BoschGroup)
- **Database:** isolated `runtime/live_validation_product.sqlite3`
- **Mode:** real TinyFish, Jev, and DeepSeek Flash calls; no TinyAgent runs.

## Results

| Run | Elapsed | Discovery / verification | Jev | DeepSeek explanations | Notes |
|---|---:|---|---|---|---|
| Initial discovery, 09:34 UTC | 6.53 s | 4 posting pages verified; 4 new vacancies | 4 evaluations, 0 cache hits | 2 new explanations | Listing page was partial; all four publication dates unknown |
| Incremental, 09:42 UTC | 6.98 s | 10 detail URLs attempted, 4 verified, 6 not substantive; 3 new vacancies, 1 same-requisition URL reconciled | 3 evaluations, 4 cache hits | 3 explanations, 2 cache hits | Source remained partial |
| Immediate repeat, 09:42 UTC | 2.15 s | 0 detail URLs fetched; 5 known vacancies; 5 detail fetches avoided | 0 evaluations, 7 cache hits | 0 explanations, 5 cache hits | Search plan reused; listing snapshot reused |

The immediate repeat confirmed that unchanged job and preference inputs do not trigger Jev or explanation calls. TinySearch still runs to discover changes, while known verified details are reused until their revalidation policy is due.

Seven verified vacancies are stored in the product test database. **0/7 had reliable posting-date evidence**, so all are displayed with “Posting date unavailable”; no job was classified as recently posted. The live pages did not provide evidence adequate to measure posting-date accuracy.

### Example verified postings

- [AI Engineer Intern — Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000164986785-ai-engineer-intern): Jev **Strong**, 77/100; DeepSeek explanation cites exact JD phrases. Posting date unavailable.
- [AI Engineer Intern, Q1 2027 — Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000159329040--internship-program-q1-2027-ai-engineer-intern): Jev **Strong**, 75/100; qualification alignment was low, so the explanation surfaced that uncertainty. Posting date unavailable.
- [Software Developer Intern, Backend / APIs — Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000158706539--bd-software-developer-intern-backend-javascript-apis-ci-cd-): Jev **Possible**, 58/100, with backend alignment and AI/LLM gaps explained. Posting date unavailable.

These are page observations made on 2026-12-04, not a guarantee that the vacancies remain open. The score is an evidence-based fit scale, not a hiring probability. Jev's Choice remains authoritative even when component Scores are low.

## Discovery and coverage

The Bosch SmartRecruiters listing URL redirected to a general careers page that did not expose individual posting links. TinySearch found individual posting URLs, but six URLs from the incremental run did not yield a substantive JD. The backend correctly reported partial source coverage. A separate five-URL provider probe read two pages; three errors included inaccessible or blocked pages. No login or CAPTCHA restrictions were bypassed.

The bounded search-plan comparison used two TinySearch queries for each plan on the same source:

- Cached DeepSeek-assisted terms: **11** valid posting URLs.
- Deterministic terms: **14** valid posting URLs.
- Overlap: **9** URLs; DeepSeek-only: **2**; deterministic-only: **5**.

This sample does not show improved total coverage from the LLM plan. It adds some complementary leads, while deterministic terms find more total URLs. The app keeps user-entered roles and deterministic adjacent terms in the query builder. No complete vacancy inventory was available, so recall is not claimed.

One SmartRecruiters ID appeared with two URL slugs and was reconciled into one vacancy using an employer-scoped requisition ID. Distinct URLs with identical descriptions remain separate in regression fixtures. The live sample is too small to claim a general duplicate rate or recall figure.

## Recorded provider usage and estimated costs

The cumulative local validation ledger records attempts against the user-approved caps:

| Provider operation | Recorded | Authorized cap |
|---|---:|---:|
| TinySearch requests | 26 | 30 |
| TinyFetch URL fetches | 56 | 80 |
| Jev candidate evaluations | 15 | 30 |
| DeepSeek planning / refinement requests | 5 | 5 |
| DeepSeek explanations | 14 | 15 |
| TinyAgent runs | 0 | 0 without separate approval |

Persisted product sync summaries contain **13,039 Jev input tokens / 741 output tokens** and **6,738 DeepSeek prompt tokens / 854 completion tokens**. These totals cover the recorded product syncs, not every standalone search-plan comparison or failed provider attempt. Token usage for failed or standalone planner calls was unavailable in the saved summaries.

At the published usage rates, assuming every TinyFish attempt was billable, the 26 searches plus 56 URL fetches would be about **$0.062**. Persisted Jev tokens correspond to about **$0.00055**. Persisted DeepSeek tokens correspond to roughly **$0.0015–$0.0031** at published cache-miss rates, depending on peak/off-peak pricing. A combined estimate for those accounted items is approximately **$0.064–$0.066**; it is not a billing receipt and excludes unrecorded planner/error usage. TinyFish free-tier allowances and DeepSeek cache hits can lower actual charges.

## Search planner and refinement

The cached search plan was reused during normal syncs. The bounded one-round refinement path is implemented: Python only invokes it when at least five search results include a high rejected-link ratio, asks DeepSeek for role phrases only, constructs the actual query in Python, restricts it to the watched domain, and allows at most one extra query per eligible source. The five-call DeepSeek planning/refinement budget was exhausted before the final run, and the live sample did not meet the refinement trigger. **The refinement request path was not exercised with a real provider call.**

## Local and visual verification

- Backend regression suite: **14 tests** (identity, dates, cache fingerprints, CV sanitization and targeted cache deletion, URL refinement constraints, and duplicate identity).
- Python compile check: passed.
- Frontend TypeScript/Vite build: passed.
- Rendered screenshots: Radar desktop and mobile, Watchlist, Settings, and job detail drawer under `evaluation/screenshots/`.

Run outputs and full plan-comparison lead lists: [search_plan_benchmark.json](search_plan_benchmark.json). A separate first provider probe is recorded in [live_validation.json](live_validation.json).
