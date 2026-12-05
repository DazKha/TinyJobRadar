# Daily-use readiness report

**Date:** 2026-12-05 (Asia/Ho_Chi_Minh)
**Starting revision:** `526835d5fde4103fb99fbb43ee86253c0a98e555` on `main`
**Live database:** `runtime/daily_use_live.sqlite3` (isolated, gitignored)
**Profile:** synthetic no-CV preferences; no personal CV was used
**TinyAgent:** two bounded requests attempted; both returned HTTP 403 before any run steps were reported

This report separates automated regression evidence, live provider evidence, and labeled but small matching examples. It does not claim discovery recall or a multi-day personal trial.

## Matching benchmark

The reviewer labeled 29 job/profile pairs before Jev calls: 15 without a CV and 14 with a synthetic, consented CV. The sample uses 14 previously verified postings plus one controlled technical-consulting fixture. It includes direct AI/LLM roles, backend and general software roles, technical consulting, adjacent work, embedded/hardware false positives, and explicit qualification conflicts. The synthetic profile is a test fixture, not the user's CV.

| Profile | Pairs | Jev raw-decision agreement | Product-group agreement | Recommendation precision / recall | False positives / negatives | Overconfident qualification cases |
|---|---:|---:|---:|---:|---:|---:|
| No CV | 15 | 86.7% | 93.3% | 100% / 100% | 0 / 0 | 0 |
| Synthetic CV | 14 | 85.7% | 92.9% | 100% / 100% | 0 / 0 | 0 |

These are development/calibration labels, not independent hiring ground truth. In particular, the “Strong” label and display grouping are reviewer judgments. The separate one-case holdout classified a generic-title Bosch software internship as `worth_exploring` with Jev Possible (career 46, qualification 50/unknown); the career score was borderline and the single example does not establish generalization. The earlier 4/8 manual sample and its embedded-role false positives remain documented in [matching_quality_benchmark.md](matching_quality_benchmark.md).

The Bosch AI Engineer Intern result remains appropriately cautious: the current exact posting record includes final-year-student and stamped university-letter eligibility, neither verified by a no-CV profile. A prior Strong score was not comparable because its JD and effective evaluation fingerprint differed materially. The revised policy does not lower Jev thresholds: it keeps raw Jev Choice and Scores, separates career relevance from qualification evidence status, and uses an explicit versioned product group. Unknown candidate evidence is not treated as zero qualification.

The 29-pair run used Jev model `jev-1.14.0`, prompt `jev-fit-v2-career-qualification-evidence`, rubric `job-fit-v2-career-qualification-split`, and policy `recommendation-policy-v4-bench-calibrated-career-first`. It consumed 57,564 input and 4,477 output tokens across those pairs (5,293 ms combined measured profile latency); the held-out case used 2,170 input and 153 output tokens in 435 ms. CV text was synthetic and sanitized; no CV was sent to TinyFish or the search planner.

## Two consecutive mixed-source refreshes

Both runs used the actual `services.sync.refresh` pipeline, the same isolated SQLite database, and identical preferences. Manual and scheduled entry points call this same pipeline. Sources were not accessed around blocks or login requirements.

### Source results

| Source | Run 1: leads / URLs / details | Run 1 verified / dates | Run 2: leads / URLs / details | Run 2 verified / dates | Deduplication and coverage |
|---|---:|---:|---:|---:|---|
| Bosch / SmartRecruiters | 209 inventory / 209 records / 19 details | 19 / 19 | 209 inventory / 209 records / 0 details | 0 / 0 new | 25 postings passed metadata filters; 19 were processed and six remained deferred. The repeat re-read the inventory and avoided all 19 detail requests. Both checks were complete. |
| TinyFish public careers (Dover) | 20 / 6 / 1 | 0 / 0 | 20 / 6 / 5 | 0 / 0 | Five duplicate result URLs per search set; page content was not a substantive JD. TinyAgent attempt on the first run returned 403. Partial. |
| VietnamWorks | 20 / 14 / 0 | 0 / 0 | 20 / 14 / 13 | 3 / 1 | Two duplicate URLs per search set. 3/13 details were substantive; one showed visible `04/11/2026`, normalized to 2026-11-04 with high confidence. Partial. |
| VNG Careers | 20 / 14 / 0 | 0 / 0 | 20 / 14 / 2 | 0 / 0 | Two duplicate URLs per search set. Public detail URLs failed; TinyAgent attempt on the first run returned 403. Partial. |
| ITviec | 0 / 0 / 0 | 0 / 0 | 0 / 0 / 0 | 0 / 0 | Previously remembered terminal `bot_blocked` state prevented another request. Blocked; no bypass attempted. |

Across the 40 individual detail candidates in both runs (19 Bosch and 21 general-web), **22 had verified substantive JDs**: Bosch 19/19, Dover 0/6, VietnamWorks 3/13, VNG 0/2. **20/22 verified details had a trustworthy publication date**: 19/19 Bosch records plus 1/3 VietnamWorks records. The other two VietnamWorks dates remain null; TinyFetch page `published_date`, fetch time, search time, and first-seen time were not used as substitutes.

The Bosch public inventory reported 209 records and all 209 were retrieved across three pages per run. The adapter selected candidates using the resolved location scope, release-date window, employment/seniority constraints, and preference-driven ranking. It used 22 direct public API GETs in the first sync (three listing pages plus posting details), and three listing GETs in the second; it fetched no detail pages on the repeat. The 19 listed `releasedDate` values agreed with their corresponding detail records. They represent SmartRecruiters posting-release dates, not the original creation date of an evergreen vacancy.

Actual verified examples:

- Bosch [AI Engineer Intern](https://jobs.smartrecruiters.com/BoschGroup/744000164986785-ai-engineer-intern): official SmartRecruiters release evidence; substantive description and eligibility sections.
- VietnamWorks [Backend Engineer (Generative AI)](https://www.vietnamworks.com/backend-engineer-generative-ai-1793843397252231380-2127940-jv?placement=2127941&qs=0&searchType=2&sortBy=date): 5,882 JD characters, Hồ Chí Minh, visible raw date `04/11/2026`; no independent date source was available to cross-check the locale interpretation.
- VietnamWorks [Back-end Developer (Java, SQL, Spring)](https://www.vietnamworks.com/back-end-developer-java-sql-spring-english-chinese-1791273443144157080-2115859-jv): 3,215 JD characters; posting date unavailable.
- VietnamWorks [Junior/Middle Fullstack Developer](https://www.vietnamworks.com/junior-middle-fullstack-developer-1796287063674379830-2138360-jv): 3,453 JD characters; posting date unavailable.

The repeat refresh created no duplicate Bosch vacancy identities and did not turn historical postings into new posts. It found two additional verified records that had been leads during the prior run, one recommendation, one material update, and 26 known jobs. No repost was observed. General search result duplicate counts were source-local; the global vacancy queue created zero duplicate candidate records and zero identity reconciliations in these two runs. No recall is reported because the sources do not provide a manually verified full relevant-job inventory.

### Errors and coverage limitations

- SmartRecruiters was the reliable acquisition path: complete inventory, high-quality JDs, and vacancy-level release evidence.
- VietnamWorks was the only general source to produce verified jobs, but 10 of 13 candidate pages failed substantive extraction or employer/page verification. One passed date extraction. The result does not establish what share of its full listing inventory was discovered.
- VNG detail URLs returned HTTP/proxy errors; no CAPTCHA, login, or access restriction was bypassed.
- Dover pages yielded leads but not substantive job text. Its six repeated/duplicate search URLs were not treated as postings.
- ITviec remained terminally blocked from a prior provider response, so no new request was spent.
- All source statuses were partial or blocked except Bosch. The global refresh correctly reported incomplete source coverage.

### Search strategy

Across these two runs, TinySearch made 12 requests and TinyFetch used 24 URLs. The cached DeepSeek planner made **zero new calls**; deterministic role queries and deterministic expansions supplied general-web search. Therefore this sprint measured no marginal yield for newly generated LLM terms and does not claim they improved discovery. Search results were globally deduplicated before detail verification. In the second run, VietnamWorks had verified jobs attributed to both deterministic and deterministic-expansion queries, but query attribution does not prove which unique jobs were incremental to planner terms.

## TinyAgent experiment and account limit

The app contains a bounded, public-source-only TinyAgent integration for Dover and VNG, with a strict output schema, at most three listing pages/five postings, no CV input, Python URL/domain validation, and reuse of the normal verification/persistence path. Two authorized calls were attempted, one per source. Both returned HTTP 403 when `agent_config.max_steps` was supplied; neither reported a run ID or steps. Official TinyFish cookbook documentation says `max_steps` is beta-gated and non-beta accounts receive 403. The app now remembers this as a provider capability limitation and keeps the setting off unless the account confirms support. No additional runs were issued because the spend of an unbounded run could not be capped. At $0.016 per step, the two rejected requests recorded $0 estimated usage in the local ledger; the TinyFish wallet invoice was not inspected.

## Evidence-grounded explanations and cache behavior

The first three actual pipeline passes used 23 DeepSeek explanation requests: first refresh 0/9 accepted, second refresh 3/9 accepted, and evaluation-only pass 2/5 accepted. Across iterations, rejected responses included unsupported JD quotations, title-only role-fit claims, unsupported metadata/score combinations, and a seniority preference mistakenly treated as job employment type. A targeted retry on the Full-Stack AI Developer posting was accepted; a zero-change repetition took 5.72 ms and used one Jev cache hit and one DeepSeek explanation cache hit with **zero provider calls**. That explanation used 3,999 input/266 output tokens, took 1,561 ms, and all 14 references passed an independent re-resolution against exact source segments.

The remaining live explanation budget was exhausted before the last VNG validator change could be exercised against DeepSeek. The VNG model output showed why: it repeatedly described a title-only AI Engineer match as a strength. The new policy rejects such a claim, drops unsupported optional strengths/gaps individually, preserves strict summary/recommendation validation, and adds the explicit unknown-qualification gap when no CV is consented. Regression fixtures now verify role-title-only rejection, “Intern” seniority versus “Internship” employment-type separation, experience ranges, exact dates/locations, and promotion of compatible cache entries. The controlled fixture passes; this is **not** live-provider confirmation of the final explanation validator.

The evidence segmentation and explanation fingerprint were versioned (`evidence-segments-v4-career-duty-grounding`, `explanation-v7-career-duty-claims`). Jev evaluation fingerprints were not invalidated by explanation changes. Five older explanation caches passed the new validator and were re-keyed without calls; two optional claims were removed. The final evaluation-only pipeline pass took 27.84 ms, recorded 14 Jev cache hits, zero Jev calls, three DeepSeek cache hits, two fallback cache hits, five explanation inputs deferred because the authorized request cap was exhausted, and one stale Jev input skipped. No provider calls or cost were added.

In the final version's controlled sample, the title-only claim was rejected and other supported claims were retained; nonexistent evidence IDs are never accepted. The live validation target of at least 90% new explanation acceptance was **not established** for the final version. Successful responses and unsupported claim counts are retained separately from failures and deterministic fallback; an accepted quotation must resolve to the exact stored source passage.

## Daily refresh and dogfooding readiness

The scheduler is opt-in, uses `Asia/Ho_Chi_Minh` by default, tracks last/next scheduled runs, catches up after process restarts, and relies on the same locked sync pipeline as manual refresh. Tests cover interrupted runs, per-source terminal restriction, transient retry eligibility, individual vacancy 404 handling, and overlap prevention. Local scheduling requires the API process and host to stay running; the app cannot refresh while the machine is offline.

Preference-only changes invalidate affected evaluations and search plans as appropriate while preserving verified JD content. Synthetic-CV and no-CV cases were benchmarked separately. No multi-day personal trial was run. The README contains a reproducible 5–7 day daily log protocol.

## Provider usage and current pricing reconciliation

The cumulative local ledger after this sprint:

| Operation | Baseline count | Current count | Sprint increment | Authorized increment | Status |
|---|---:|---:|---:|---:|---|
| TinySearch | 49 | 61 | 12 | 50 | Within limit |
| TinyFetch URLs | 151 | 175 | 24 | 100 | Within limit |
| Jev evaluations | 42 | 102 | 60 | 60 | Cap reached |
| DeepSeek planning/refinement | 7 | 7 | 0 | 15 | No new calls; cached plan/fallback used |
| DeepSeek explanations | 81 | 111 | 30 | 30 | Cap reached |
| TinyAgent runs | 0 | 2 | 2 | 5 | Both returned 403 before steps; further runs not bounded |

The usage ledger's earlier DeepSeek output-token estimate used a retired $1.20/M price. The current official pricing page lists `deepseek-flash` peak cache-miss rates of $0.30/M input and $3.96/M output, with lower off-peak/cache-hit rates. The validation guard and ledger have been corrected to use peak rates and reprice recorded tokens. The current cumulative token totals are 183,499 DeepSeek input, 32,924 DeepSeek output, and 161,700 Jev input. At official peak rates the cumulative token estimate is **$0.19222**, of which **$0.07147** is attributable to the sprint from the recorded baseline; estimated room under the approved $2 additional-spend cap is **$1.92853**. Request-count caps for Jev and DeepSeek were already exhausted, so no more billable calls were made. These are conservative token estimates, not wallet receipts or invoices. TinySearch and TinyFetch are currently free within published limits. [Official DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) and [TinyFish pricing](https://www.tinyfish.ai/pricing).

## Automated validation and browser verification

- Targeted readiness/evidence/Jev tests: **47 passed** before the final default-feed fix; the focused readiness suite then passed **20 tests** including the combined-feed regression.
- Complete backend regression suite after the final feed change: **104 passed** (four FastAPI lifecycle deprecation warnings).
- Project-only Python compilation with `backend/.venv/bin/python`: **passed**. The initial attempt used system Python and accidentally traversed dependency sources; this was corrected and no project syntax error was found.
- Frontend production build: **passed** with `tsc -b` and Vite.
- Live-backed Chrome check: the actual local application was connected to `runtime/daily_use_live.sqlite3`. The default **For you** view rendered six Priority/Worth exploring recommendations after the final fix; All jobs rendered 35 stored records. A Bosch detail drawer showed the substantive JD and official SmartRecruiters release-date provenance. Watchlist rendered Bosch Healthy, ITviec Blocked, and three Partial sources; Settings rendered preference, CV consent, TinyAgent fallback, and daily schedule controls; Saved rendered its real empty state. The browser check caused no provider calls. The default-feed regression is covered by `test_default_for_you_feed_includes_priority_and_worth_exploring_only`.
- Refreshed desktop/mobile screenshots are stored in [screenshots/](screenshots/). The Playwright capture workflow also passed against six live-backed rows and reported no browser runtime errors.

The complete live raw record, including both refreshes, evaluation-only passes, targeted retries, and isolated job snapshots, is [daily_use_live_pipeline.json](daily_use_live_pipeline.json). No provider calls were made during browser verification or final build/tests.
