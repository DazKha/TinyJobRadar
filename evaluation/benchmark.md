# Discovery quality benchmark

## Daily-use readiness update — 2026-12-05

The current sprint's mixed-source syncs, reviewer-labeled matching sample, explanation retry/cache results, pricing reconciliation, and limitations are documented in [daily_use_readiness.md](daily_use_readiness.md). Highlights: two consecutive actual-pipeline refreshes verified 22/40 detail candidates (19 Bosch, three VietnamWorks); 20/22 verified jobs had vacancy-level publication-date evidence; repeat Bosch detail fetches were avoided; Jev made zero calls on the repeat; all four general-web sources aside from Bosch remained partial or blocked. A 29-pair reviewer-labeled development set was calibrated separately with and without synthetic CV evidence. No discovery recall or multi-day dogfooding claim is made.

The default Radar view is now labeled **For you** and includes both `priority` and `worth_exploring` product groups; it excludes `adjacent` by default. The live-backed Chrome check rendered six recommendation rows, 35 stored job records in All jobs, vacancy-level Bosch release evidence in details, and source health/settings state. The screenshot capture workflow targets the evidence-backed Full-Stack AI Developer record and matches the current fit-detail copy.

- **Validation window:** 2026-12-04 to 2026-12-05 (Asia/Ho_Chi_Minh)
- **Database:** isolated `runtime/live_validation_discovery_sprint.sqlite3`
- **Pipeline:** application `services.sync.refresh`, with the same seeded preferences across all runs
- **TinyAgent:** disabled; zero runs
- **Recall:** not reported. No complete manually verified source inventory was available.
- **Full run evidence:** [live_discovery_sprint.json](live_discovery_sprint.json), including request summaries, URLs, page metadata, dates, per-source failures, and job assessment summaries. Full JDs were inspected during extraction but are not copied into this report.
- **Original provider responses:** The benchmark stores derived date metadata and public source URLs rather than full provider payloads or JDs. The historical seven-job Bosch report did not retain its original responses, so its 0/7 dates cannot be re-parsed retrospectively.

## Live refreshes

| Refresh | Scope | Wall time | Search | TinyFetch URLs | Verified jobs | Recommendations | Jev calls / cache hits | DeepSeek explanation calls / cache hits | Date coverage |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | All five sources, cold start | 95.28 s | 10 | 30 (5 listing + 25 detail) | 4 | 4 | 4 / 0 | 4 / 0 | 0/4 |
| 2 | All five sources, same database | 26.21 s | 11 (one bounded refinement) | 25 detail | 4 new; 4 previous jobs skipped | 4 new | 4 / 4 | 5 / 3 | 0/8 total |
| 3 | VietnamWorks only, same database | 50.97 s | 2 | 13 detail | 4 new | 3 | 4 / 8 | 3 / 8 | 0/12 total |

The repeat full refresh reused the cached search plan and listing snapshots. It made no detail request for the four already verified jobs, recorded four Jev cache hits, and reused three successful explanations. It processed additional unresolved candidates and discovered four more Bosch vacancies; those new records correctly required Jev. The targeted VietnamWorks run used the same database and preferences and reused eight Jev assessments and eight explanations.

Across the three runs, the isolated database holds **12 distinct vacancy records**, **12 Jev evaluations**, and **11 successful explanation cache entries**. One DeepSeek explanation was rejected because its evidence quote was not present in the supplied JD; it was not cached, and the next refresh generated a validated replacement. Repeated known jobs did not add duplicate vacancy rows. No live cross-source identity collision or repost was observed, so those cases are measured with regression fixtures instead.

## Per-source results

“Filtered leads” are individual posting URLs after source-domain checks and URL deduplication, counted per sync. A candidate can recur across refreshes. “Detail time” is TinyFetch's per-URL latency sum; requests run concurrently, so it can exceed end-to-end wall time.

| Source | Search results / filtered leads | Detail attempts | Verified JDs | Date coverage | Relevant recommendations | Duplicate search hits | Detail failures | Search time | TinyFetch per-URL time | Main limitation |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| [Bosch SmartRecruiters](https://jobs.smartrecruiters.com/BoschGroup) | 40 / 30 | 15 | 7 (46.7%) | 0/7 | 7 | 6 | 8 | 10.12 s | 15.93 s | Eight search results resolved to short/non-substantive pages; career listing exposed no individual links. |
| [ITviec](https://itviec.com/it-jobs) | 40 / 31 | 17 | 0 (0%) | N/A | 0 | 3 | 17 | 15.01 s | 18.34 s | Every detail fetch returned `bot_blocked`. No access-control workaround was attempted. |
| [TinyFish via public Dover board](https://app.dover.com/apply/tinyfish) | 26 / 15, plus 10 refinement results | 8 | 0 (0%) | N/A | 0 | 0 baseline; 5 refinement repeats | 8 | 11.44 s + 1.71 s refinement | 10.14 s | Dover search included other employers; three target pages exposed only 447 visible characters, not a substantive JD. Refinement added no verified job. |
| [VietnamWorks](https://www.vietnamworks.com/) | 60 / 41 | 18 | 4 (22.2%) | 0/4 | 3 | 4 | 14 | 16.90 s | 292.24 s | SEO title parsing recovered role and employer; other leads redirected to generic `/410` pages or unrelated community content. |
| [VNG Careers](https://career.vng.com.vn/en/job-search) | 40 / 20 | 5 | 1 (20%) | 0/1 | 1 | 8 | 4 | 17.29 s | 8.50 s | Four detail fetches returned `proxy_error`; listing exposed no individual links. |
| **Total** | **206 / 137** | **63** | **12 (19.0%)** | **0/12** | **11** | **21** | **51** | **70.75 s summed** | **345.15 s summed** | All five sources were partial. Search snippets were never counted as verified postings. |

The 12 verified records include seven Bosch roles, one GreenNode AI Engineer role from VNG, and four VietnamWorks roles. Examples inspected on their original public pages:

- [AI Engineer Intern — Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000164986785-ai-engineer-intern), Jev Strong, 80/100, Ho Chi Minh City; posting date unknown.
- [AI Engineer, GreenNode — VNG](https://career.vng.com.vn/tim-kiem-viec-lam/chi-tiet/6879-ai-engineer-greennode-vi), Jev Possible, 44/100; posting date unknown. The initial observation used the source label “VNG Careers” as company fallback; new extraction normalizes that label to “VNG.”
- [AI Developer, Full-Stack / AI Agent Applications — VietnamWorks](https://www.vietnamworks.com/ai-developer-full-stack-ai-agent-applications-1795674985249999531-2135279-jv), Jev Strong, 74/100, Ho Chi Minh City; posting date unknown.
- [AI Developer — Suntek on VietnamWorks](https://www.vietnamworks.com/ai-developer-1795684799384775452-2135404-jv), Jev Strong, 77/100; posting date unknown.

The product-fit score is an evidence-based ranking scale, not a probability of being hired. One additional VietnamWorks Software/AI Agent vacancy was verified but Jev returned `needs_review`, so it was not counted as a recommendation.

### Search-class yield and identity outcomes

Lead totals below are summed per refresh, so the same lead may recur in a later refresh. “Planner-only” means the candidate appeared in a planner-complement query and not in the deterministic query during that refresh. Planner-only recommendation is the measured marginal yield; query-class counters for a lead seen in both classes are attributed to both, so those attribution counts are not additive.

| Source | Deterministic lead URLs | Planner-only lead URLs | Planner-only verified | Planner-only recommended | Identity reconciliations / reposts |
|---|---:|---:|---:|---:|---:|
| Bosch | 20 | 10 | 2 | 2 | 0 / 0 |
| ITviec | 16 | 15 | 0 | 0 | 0 / 0 |
| TinyFish / Dover | 12 | 0 | 0 | 0 | 0 / 0 |
| VietnamWorks | 23 | 18 | 3 | 2 | 0 / 0 |
| VNG | 16 | 4 | 0 | 0 | 0 / 0 |

The single live VNG job was returned by both query classes; its yield is not marginal planner value. Conditional refinement on TinyFish/Dover added three candidate links, but none verified as relevant. No live historical resurfacing, repost, or cross-source identity collision occurred. The replay suite covers these identity paths; live identity merges/reposts were zero for every source.

## Posting-date root-cause analysis

The earlier Bosch-only benchmark had seven stored jobs and 0/7 reliable dates, but it did not preserve each raw TinyFetch response. That historical set cannot now be re-audited page by page. In this sprint's 12 verified pages, the date path was instrumented:

- All 12 actual vacancy pages returned TinyFetch's `published_date` response field as `null`.
- None contained an associated `JobPosting.datePosted` or an explicit visible posting date accepted by the parser.
- All 12 therefore remain `posted_at=null`, with “Posting date unavailable”; date accuracy cannot be measured because no valid source dates were present.
- TinyFetch did return `published_date=2026-11-12T00:06:38Z` for a VietnamWorks community/profile page among failed candidates. The page was not a vacancy, and that value was kept as page metadata rather than assigned to a job.
- VietnamWorks pages displayed `T12/2026` in SEO titles, but the title month is not a posting date and was not used.

For the current sample, the evidence points to **missing vacancy-level source metadata**, rather than a non-null TinyFetch date being dropped during parsing. TinyFetch documents `published_date` as page-level metadata and returns it separately from page content; the contract does not equate it with Schema.org `JobPosting.datePosted` ([TinyFetch API reference](https://docs.tinyfish.ai/tinyfetch/reference)). The implementation now preserves the page field separately, associates structured dates with the fetched vacancy URL, accepts explicit English/Vietnamese publication labels, anchors relative dates in the configured timezone, and rejects unrelated, conflicting, or future evidence. This improves correctness; it does **not** solve the observed 0/12 date coverage.

## Deterministic and planner search

Deterministic title aliases remained the baseline; DeepSeek terms ran as a separate cached complement. Counts below are unique valid posting-URL leads from the corresponding query class, per refresh:

| Refresh | Deterministic leads | Planner-only leads | Planner-only verified jobs | Planner-only recommendations |
|---|---:|---:|---:|---:|
| Cold five-source sync | 43 | 21 | 0 | 0 |
| Repeat five-source sync | 37 | 20 | 2 (Bosch) | 2 |
| VietnamWorks source run | 7 | 6 | 3 | 2 |

Deterministic queries returned more total leads in each comparison. Planner expansion nevertheless contributed **five planner-only verified postings, four of which Jev recommended** in this small sample. That is enough marginal value to keep the cached planner terms as a complement, not as a replacement for deterministic queries. There is no complete inventory, so these counts do not establish recall.

One real conditional refinement was triggered by poor URL/employer quality. It made one DeepSeek request and one additional TinySearch request, yielded three new URL candidates, and produced **zero verified relevant jobs**; one candidate belonged to another employer and two pages were too thin. The application now disables that extra refinement round. Cached planner expansion remains enabled because its measured verified recommendation yield was nonzero.

## Identity, freshness, and repeat efficiency

- The two full refreshes created eight unique records; the repeat discovered four new ones and skipped detail fetches for all four existing verified jobs.
- The same isolated database ends with 12 job rows and no live identity reconciliation, repost, or materially updated vacancy. No live event exercised those rare cases.
- Tracking-query and `www` host handling, URL aliases, employer-scoped structured identifiers, reposts, historical resurfacing, identical JD but distinct vacancies, numeric/negation-sensitive changes, and concurrent writes are covered by deterministic replay tests.
- Unseen candidates are sorted ahead of known work. The second full sync reserved six of 25 detail slots for the oldest unresolved candidates; rediscovered old unresolved URLs remain in that reserved queue.
- The live duplicate-hit count was 21 across 206 baseline/planner search results (10.2%); the separate refinement query had five repeats among ten results. These are search-result duplicates, not a false-merge rate.

## Provider usage, latency, and estimated cost

The approved *additional* budget for this sprint was 100 TinySearch requests, 250 TinyFetch URLs, 100 Jev evaluations, 15 DeepSeek planning/refinement calls, and 50 DeepSeek explanations. Actual additional usage was:

| Operation | Actual additional usage | Approved additional cap |
|---|---:|---:|
| TinySearch | 23 requests | 100 |
| TinyFetch | 68 URLs (5 listing + 63 detail) | 250 |
| Jev | 12 unique evaluations | 100 |
| DeepSeek planning/refinement | 2 requests (1 plan + 1 measured refinement) | 15 |
| DeepSeek explanations | 12 requests (11 validated/cached, 1 rejected evidence quote) | 50 |
| TinyAgent | 0 runs | Disabled |

Recorded incremental usage was **23,366 Jev input / 1,261 output tokens** and **19,361 DeepSeek input / 2,316 output tokens**. At current published peak prices ($0.042/M Jev input; $0.30/M DeepSeek input and $1.20/M output), the conservative usage estimate is **$0.00957 total** ([Jev pricing](https://help.typesafe.ai/articles/5187202169-how-much-does-jev-cost), [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)). TinySearch and TinyFetch are $0 within their current published allowances ([TinyFish pricing](https://www.tinyfish.ai/pricing)). This is a token-based estimate, not a provider billing statement. The test stopped far below the $1 ceiling; the local guard stops at $0.90.

End-to-end sync wall times were 95.28s, 26.21s, and 50.97s. Source-specific search and TinyFetch latency sums are in the JSON evidence. TinyFetch URL timings are concurrent and should not be summed as wall time.

## Regression and product validation

- Regression suite: **37 passed**.
- Python syntax check: **23 project files compiled** (excluding the local virtual environment).
- Frontend production build: **passed** (`tsc -b` and Vite production build).
- Browser rendering: **passed** against the isolated live-validation database using the repository Playwright capture flow. It rendered 11 recommended rows from 12 stored jobs and captured Radar, job detail, Watchlist, Settings, and mobile Radar. The CUA browser host was unavailable in this session; the local Chromium run and inspected screenshots provide the rendered UI verification.
- Controlled replay tests cover historical resurfacing, reposts, cross-source aliases, same JD on distinct URLs, material experience changes, concurrency, deterministic/planner query separation, cache promotion compatibility, structured/visible dates, relative dates, page-vs-job metadata, and starvation prevention.

## Remaining limitations

- Reliable publication-date coverage remains 0/12. These pages need vacancy-level dates from employers/boards; no search timestamp, first-seen time, generic page date, or title month is substituted.
- ITviec is inaccessible to TinyFetch in this run (`bot_blocked`); VNG was intermittently `proxy_error`; the TinyFish Dover board did not expose substantive public JDs.
- All five source checks remained partial. No recall or broad discovery-coverage claim is made.
- One original VNG company fallback in the isolated sample used the watchlist label; new extraction normalizes this source label, but the already-stored isolated row was not rewritten without re-fetching its page.
- TinyAgent remains unavailable because it was explicitly disabled. No CAPTCHA, login, or access control was bypassed.

## SmartRecruiters structured-source follow-up

- **Validation window:** 2026-12-05 (Asia/Ho_Chi_Minh)
- **Database:** isolated `runtime/acquisition_smartrecruiters.sqlite3`; no user database was touched.
- **Pipeline:** actual `services.sync.refresh`, Bosch source only, same seeded preferences, detail budget 8 per refresh, TinyAgent disabled.
- **Raw evidence:** [live_acquisition_smartrecruiters.json](live_acquisition_smartrecruiters.json) contains every refresh summary, original posting URL, date evidence, normalized title/company/location, JD length, evaluation, and explanation cache result.
- **Ground truth limit:** the endpoint reported an inventory of 209 and the client retrieved all 209 listing records. This is not a complete manually verified inventory of *relevant* vacancies, so recall is not claimed.

### Structured acquisition results

| Sync | Reported inventory | Records retrieved | Metadata-eligible candidates | Detail attempts | Verified JDs | Official release dates | Jev Possible | Source health | End-to-end / detail latency |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|
| 1, cold | 209 | 209 / 3 pages | 15 | 8 | 8 (100%) | 8/8 | 3 | success | 36.10 s / 18.03 s summed per detail |
| 2, same DB | 209 | 209 / 3 pages | 15 | 7 | 7 (100%) | 7/7 | 1 | success | 35.23 s / 17.69 s summed per detail |
| **First two combined** | 209 distinct listed postings | 209 | 15 selected | **15** | **15 (100%)** | **15/15 (100%)** | **4** | **success** | 71.33 s combined |

The metadata stage selected only postings with an in-window official `releasedDate`, matching employer-scoped ID, acceptable location, relevant technical role terminology, and compatible seniority/employment metadata. It did not fetch all 209 JDs. There were zero detail extraction failures, zero list/detail release-date conflicts, 15 unique job rows, and 15 unique `smartrecruiters.com:boschgroup` external IDs. The saved JDs contain both responsibilities and qualifications sections; their normalized descriptions range from 1,385 to 2,942 characters. No duplicate vacancy was created. The 30 URL aliases in SQLite are two URL forms attached to each of the 15 vacancies, not 30 jobs.

The direct detail endpoint's `releasedDate` matched the public postings-list `releasedDate` for **15/15** records. The original vacancy pages were also inspected through TinyFetch for two examples: both returned the correct title and substantive visible text, but `published_date=null` and no visible posted/released-date label. The structured endpoint is therefore the date evidence source. This date means **SmartRecruiters posting release time**; it must not be read as proof of when an underlying evergreen vacancy was first created.

Examples from the actual isolated database:

| Vacancy | Release date | Jev result | Verified page |
|---|---|---|---|
| AI Engineer Intern — Bosch Group, Ho Chi Minh | 2026-12-03 | Insufficient evidence (64/100); not recommended | [Original posting](https://jobs.smartrecruiters.com/BoschGroup/744000164986785-ai-engineer-intern) |
| DevOps Engineer Intern — Bosch Group, Ho Chi Minh | 2026-12-03 | Possible (38/100) | [Original posting](https://jobs.smartrecruiters.com/BoschGroup/744000164987409-devops-engineer-intern) |
| Embedded Software Engineer Intern — Bosch Group, Ho Chi Minh | 2026-12-03 | Possible (36/100) | [Original posting](https://jobs.smartrecruiters.com/BoschGroup/744000164987199-embedded-software-engineer-intern) |
| JavaScript Developer Intern — Bosch Group, Ho Chi Minh | 2026-11-26 | Possible (47/100) | [Original posting](https://jobs.smartrecruiters.com/BoschGroup/744000163835629--bd-javascript-developer-intern-6-month-fulltime-internship-) |

The four `Possible` decisions are Jev's authoritative recommendation state; their modest scores and low qualification alignment remain visible evidence that matching quality is separate from acquisition quality. Two of these four jobs have successful DeepSeek explanations cached. Two explanation fingerprints remain pending after DeepSeek repeatedly returned evidence quotes absent from the verified JD. Those invalid responses were not cached. A fingerprint-keyed 30-minute exponential retry cooldown prevented another attempt on the next unchanged refresh; Jev was not rerun because the evaluation inputs were unchanged.

### TinyFetch response analysis and routing fix

The official API contract returns a JSON object with `offset`, `limit`, `totalFound`, and `content`. In a live `format=json` probe against a Bosch detail endpoint, TinyFetch returned a document tree with 18 paragraph nodes containing rendered text, not the original JSON object or a code node. The old decoder correctly rejected that lossy representation; its `ValueError` fallback then fetched the fixed public SmartRecruiters API URL directly. Listing and detail records were consequently retrieved, but TinyFetch repeated the unhelpful JSON probe on every posting and refresh.

The new decoder accepts raw JSON, unambiguous JSON documents, and recognized JSON/code nodes, rejects ambiguous/malformed objects and prose, and validates every object with Pydantic. The first observed flattened response marks the source's safe acquisition capability as `smartrecruiters_public_api`; later refreshes use the same official public endpoint directly rather than repeat known-lossy TinyFetch probes. General websites continue to use TinySearch/TinyFetch. Direct endpoints are fixed to `api.smartrecruiters.com`, do not follow redirects, and terminal 401/403/404 responses mark the source blocked. Transient failures remain retryable; no access restriction is bypassed.

### Incremental refresh verification

Five further live refreshes ran against the same database. Each re-read the three-page inventory and matched the 15 employer-scoped IDs, then skipped all 15 detail fetches. The first two post-change checks also confirmed 15 Jev cache hits and zero Jev evaluations. The last three made **zero TinyFetch, Jev, and DeepSeek requests**; they reused the two successful explanation entries, respected cooldown for two failed explanation fingerprints, and completed in 1.68 s, 1.86 s, and 1.77 s. The final source health was `success`, `new_discoveries=0`, and there were no new jobs, duplicates, reposts, or changed release metadata.

| Follow-up sync | Inventory / eligible | Known IDs | Detail fetches avoided | Jev calls / cache hits | DeepSeek API calls / cache hits / cooldown | TinyFetch URLs | Wall time |
|---|---:|---:|---:|---:|---:|---:|---:|
| 3, direct route validation | 209 / 15 | 15 | 15 | 0 / 15 | 3 / 1 / 0 | 0 | 3.23 s |
| 4, retry state first recorded | 209 / 15 | 15 | 15 | 0 / 15 | 2 / 2 / 0 | 0 | 3.26 s |
| 5, cooldown verification | 209 / 15 | 15 | 15 | 0 / 15 | 0 / 2 / 2 | 0 | 1.68 s |
| 6, metadata-signal retest | 209 / 15 | 15 | 15 | 0 / 15 | 0 / 2 / 2 | 0 | 1.86 s |
| 7, final employment/date retest | 209 / 15 | 15 | 15 | 0 / 15 | 0 / 2 / 2 | 0 | 1.77 s |

A changed listing release timestamp, title, location, or employment type forces detail revalidation even when its employer-scoped ID is known. A stale verified record is also revalidated after three days. An unchanged recent ID updates its last-seen time and source association and registers a newly observed URL alias without changing vacancy identity. Replay tests also cover a release-date change/repost, a historical ID under a new URL, same vacancy from multiple sources, identical JDs on different IDs, materially changed requirements, and concurrent duplicate writes.

### Comparison with the previous Bosch result

The previous Bosch TinySearch/TinyFetch run verified **7/15 detail attempts (46.7%)** and had **0/7** reliable posting dates. The structured experiment verified **15/15 selected details (100%)** with **15/15** reliable release dates, a measured +53.3 percentage-point increase in detail yield and +100 percentage-point increase in date coverage for this sample. Candidate pools differ: the former were indexed URL leads; the latter were 15 date/location/seniority/role-filtered records from the public 209-posting inventory. Treat this as an acquisition-yield comparison, not a comparable recall experiment. SmartRecruiters reports its current postings as active; no independently enumerated ground-truth set was available.

TinySearch, cached planner terms, and conditional refinement did not run for Bosch because the structured inventory supplied explicit employer posting records. Thus LLM planner marginal yield is **not applicable** to this source-specific experiment; deterministic role/query search remains the general-web baseline. The existing five-source planner comparison above is unchanged.

### Provider usage and latency

At the beginning of this follow-up, the cumulative guard ledger held TinySearch 49, TinyFetch 126, Jev 27, DeepSeek planning 7, DeepSeek explanations 26, and estimated spend $0.00956887. At completion it held:

| Provider operation | Follow-up increment | Cumulative ledger | Authorized cumulative additional cap |
|---|---:|---:|---:|
| TinySearch | 0 | 49 | 100 beyond the original baseline |
| TinyFetch | 25 URLs (21 in the first two pipeline syncs; 4 bounded inspection probes) | 151 | 250 beyond the original baseline |
| Jev unique evaluations | 15 | 42 | 100 beyond the original baseline |
| DeepSeek planning/refinement | 0 | 7 | 15 beyond the original baseline |
| DeepSeek explanation attempts | 11 (2 validated/cached; 9 rejected for unsupported evidence) | 37 | 50 beyond the original baseline |
| TinyAgent | 0 | 0 | Disabled |
| SmartRecruiters public API | 36 listing/detail GETs in the seven application syncs | No per-request provider charge | Public endpoints |

The ledger's conservative peak-rate estimate increased by **$0.00589444**, from $0.00956887 to **$0.01546331 cumulative**. This reconciles to +19,494 Jev input tokens, +9,351 DeepSeek input tokens, and +1,892 DeepSeek output tokens. TinySearch/TinyFetch remained within their published free allowance. No cost limit or provider-call cap was reached. Final unchanged syncs used zero TinyFetch, Jev, or DeepSeek calls.

### Updated regression and UI validation

- Regression suite: **54 passed**. Targeted coverage includes TinyFetch's flattened-document rejection, direct fallback routing, pagination completeness, symmetric employment constraints, terminal versus transient API status, terminal source-health skip and persisted detail access denial, employer-scoped ID reconciliation, stale IDs, changed release evidence, retry cooldown, historical resurfacing/repost, identical distinct JDs, material requirement changes, and concurrent writes.
- Python syntax: **25 project files compiled** successfully.
- Frontend production build: **passed** (`tsc -b` and Vite production build).
- Browser verification: repository Playwright capture flow rendered the live-backed isolated database on desktop and mobile, including Radar, job detail, Watchlist, and Settings. The final Radar displays four Jev `Possible` jobs and their official posting dates; the detail drawer shows the verified responsibilities and qualifications. Screenshots: [Radar desktop](screenshots/radar-desktop.png), [job detail](screenshots/job-detail-desktop.png), [Watchlist](screenshots/watchlist-desktop.png), [Settings](screenshots/settings-desktop.png), [Radar mobile](screenshots/radar-mobile.png).
- Existing UI and matching/ranking architecture remain unchanged; the source feed shows date provenance and the separate request/candidate/release counts are confined to sync history and benchmark evidence.

## Matching and evidence quality sprint

This follow-up investigated Jev output changes and replaced free-text quote generation with source-scoped evidence IDs. The full manual label set, exact posting links, input comparison, false-positive analysis, live token counts, and cache-repeat results are in [matching_quality_benchmark.md](matching_quality_benchmark.md). The final actual application pipeline accepted **4/4** explanations, validated **92/92** exact references and **0** unsupported claims, then reused all four Jev evaluations and DeepSeek explanations on an unchanged repeat with **zero** provider calls. The final sample's four source jobs and the historical Jev disagreement investigation are also recorded in [live_matching_evidence.json](live_matching_evidence.json).

The evidence-quality benchmark was deliberately run on an isolated copy of existing verified job content. It made no TinySearch, TinyFetch, Jev, or source API requests; only four DeepSeek Flash explanation requests were made in the accepted final pass. Across iterative validation, the sprint consumed 44 of 50 authorized DeepSeek explanation calls. Intermediate model/schema and source-grounding failures are described in the matching benchmark rather than counted as accepted output. The total local token-cost estimate is $0.05851721, of which about $0.04305 was added after this sprint began. CV consent was false. No successful Jev evaluation was rerun because the stored effective job/preference inputs were unchanged.
