# Pure TinyFish Acquisition Benchmark

**Run date:** 2026-12-06

**Database:** `runtime/tinyfish_acquisition_benchmark.sqlite3` (fresh, isolated)

**Raw evidence:** [acquisition results](tinyfish_acquisition_benchmark.json), [refresh and source-health results](tinyfish_refresh_validation.json)

## Result

TinySearch and TinyFetch produced useful but incomplete Vietnam job discovery: eight distinct vacancies had substantive detail pages across the acquisition experiment, seven with Vietnam or unspecified location. Four carried a visible posting date. The strongest yield came from TinySearch plus TinyFetch on FPT Software, with additional verified roles from TMA and Zalo. TinyFetch listing extraction added roles at FPT and TMA. This bounded run does not establish daily freshness or recall; some dated FPT pages were months old by the run date.

The single authorized TinyAgent run was not productive. It reported an access restriction after 40 steps and 169.1 seconds, costing $0.64 at the documented per-step rate. It returned no posting URL, no TinyAgent-only vacancy, and was not retried.

## Source selection and public access

The new database began with exactly six enabled sources and no vacancies, evaluations, or explanations. Public career pages were checked through TinyFish Search/Fetch. The canonical listing URLs and observed access are:

| Source | Canonical public listing | Live access and acquisition result |
|---|---|---|
| Zalo Careers | [zalo.careers/job-list](https://zalo.careers/job-list) | Public page. TinySearch found individual role pages; TinyFetch listing extraction found no individual posting links. |
| FPT Software Careers | [career.fpt-software.com/jobs-search](https://career.fpt-software.com/jobs-search) | Public listing and detail pages; both discovery methods verified substantive JDs. |
| KMS Technology | [careers.kms-technology.com/job/](https://careers.kms-technology.com/job/) | Public listing and detail pages. Search-led detail candidates returned `page_not_found`; listing extraction verified one substantive posting, located in Mexico. |
| TMA Solutions | [www.tma.vn/tuyen-dung/viec-lam](https://www.tma.vn/tuyen-dung/viec-lam) | Public Vietnamese listing. Search found one current AI Engineer and one stale detail URL; listing-link parsing was corrected and extracted individual role pages. |
| ELCA Vietnam | [careers.elca.vn/jobs](https://careers.elca.vn/jobs) | Public URL redirects to ELCA’s Oracle Candidate Experience listing. TinyFetch exposed Oracle job IDs without relevant role titles; Search-led detail URLs returned `proxy_error`. |
| VietnamWorks (Dover replacement) | [www.vietnamworks.com/ai-kv](https://www.vietnamworks.com/ai-kv) | Public AI jobs category. TinySearch leads could not be company-verified from two detail pages; category listing extraction exposed no individual posting links. |

The public [Dover careers site](https://jobs.dover.com), which TinyFish had surfaced for TinyFish roles, redirected posting access to recruiter sign-in and yielded no vacancy text. It was replaced with VietnamWorks. No sign-in wall or other access restriction was bypassed. Bosch and all SmartRecruiters-powered sources were excluded from the active manifest and isolated database. The retained SmartRecruiters connector was not called or removed.

## Acquisition comparison

“Valid posting URL” means an in-scope individual posting URL whose title/path matched the benchmark role filters, not merely any syntactically valid URL. Detail attempts were bounded per source. A vacancy counted as verified only when TinyFetch returned a substantive JD and the posting could be attributed to a company.

| Strategy | Discovered URLs | Valid posting URLs | Detail pages attempted | Standalone verified vacancies | Incremental verified after earlier methods | Aggregate measured latency |
|---|---:|---:|---:|---:|---:|---:|
| A. TinySearch → TinyFetch detail | 60 | 35 | 12 | 4 | 4 | 103.8 s |
| B. TinyFetch listing → TinyFetch detail | 136 | 17 | 5 | 5 | 4 | 89.6 s |
| C. TinyAgent (FPT only) → TinyFetch detail | 0 | 0 | 0 | 0 | 0 | 169.1 s |

A and B had no shared valid canonical URL, but the registry matched one verified vacancy identity across both paths. Together they yielded **8 unique verified vacancies**. Across the 17 attempted individual detail pages, 9 returned substantive JDs (**52.9%**); the overlap is why nine successful extractions resolve to eight unique vacancies. TinyAgent contributed no unique verified vacancy. There is no manually verified reference inventory, so these results make **no recall claim**.

### Verified vacancies

All links below are public posting URLs observed in TinyFish output and verified with TinyFetch detail text.

| Company | Verified vacancy | Location | Posting date and evidence |
|---|---|---|---|
| FPT Software | [AI Champion – Up to $4000](https://career.fpt-software.com/jobs/ai-champion-up-to-4000) | Not stated | 2025-12-25, visible `Post Date` label |
| FPT Software | [Senior Data/AI Engineer (GenAI, AWS)](https://career.fpt-software.com/jobs/senior-data-ai-engineer-genai-aws) | Not stated | 2026-01-14, visible `Post Date` label |
| FPT Software | [AI Engineer](https://career.fpt-software.com/jobs/ai-engineer-tier2-nt) | Hanoi | 2026-11-28, visible `Post Date` label |
| FPT Software | [Senior Fullstack Developer Java ReactJS](https://career.fpt-software.com/jobs/senior-fullstack-developer-java-reactjstier2-nt) | Hanoi | 2026-11-28, visible `Post Date` label |
| KMS Technology | [Senior Infrastructure Engineer](https://careers.kms-technology.com/job/senior-infrastructure-engineer-744000159422090) | Guadalajara, Mexico | No accepted posting date; TinyFetch page metadata alone was not treated as the vacancy date |
| TMA Solutions | [AI Engineer](https://www.tma.vn/tuyen-dung/chi-tiet/ai-engineer-1091) | Ho Chi Minh City | Unavailable |
| TMA Solutions | [Senior Backend Developer](https://www.tma.vn/tuyen-dung/chi-tiet/senior-backend-developer-1081) | Ho Chi Minh City | Unavailable |
| Zalo | [Senior Software Engineer, Zalo Games](https://zalo.careers/job/senior-software-engineer-zalo-games-n-fI2gTr0ymNV6A58n) | Ho Chi Minh City | Unavailable |

Verified publication-date coverage was **4/8 (50%)**. Each date came from visible page text, not TinyFetch's page-level `published_date`, a discovery timestamp, or a crawl time. The KMS Mexico vacancy is included in the eight verified public vacancies but excluded from the seven Vietnam-or-unspecified roles awaiting fit evaluation.

Seven verified Vietnam-or-unspecified vacancies matched the benchmark’s broad AI/software/backend role terms and were left **pending Jev**. The live run produced **zero Jev recommendations** because no Jev request was made; all shown rows therefore remain `Fit assessment pending`. DeepSeek explanations were also not generated. The app’s Jev match decision and evidence-grounded, cached DeepSeek explanation pipeline were preserved. Existing identity/cache and evidence-grounding regression tests cover cache hits without repeated provider calls; the fresh database had no AI cache rows, so live cache reuse was not observable here.

## TinyAgent execution and exposure

Only FPT Software was selected after preliminary Search/Fetch results. The request asked for at most two listing pages and five relevant individual posting URLs, asked the agent to stop once it had collected them, omitted the beta-gated `max_steps`, used a supported 300-second duration, and requested structured URL/title/company/location output. TinyAgent ran asynchronously with polling; cancellation is wired for a cancelled task when a run ID is available.

| Measure | Result |
|---|---:|
| Runs | 1 (no retry) |
| Actual reported steps | 40 |
| Actual step-based cost | $0.64 |
| Latency | 169,102 ms |
| Outcome | Blocked by reported public-access restriction |
| Discovered/valid URLs | 0 / 0 |
| TinyAgent-only verified vacancies | 0 |
| `max_steps` sent | No |

Before execution the maximum documented exposure for one default run was reserved as 150 steps plus a possible wrap-up step: **151 × $0.016 = $2.416**. The 300-second duration and cancellation request were not treated as guaranteed spend caps. At the time of authorization, the conservative remaining allowance also included 38 Search queries and 76 Fetch URLs ($0.266) plus $0.072 for preliminary Search/Fetch probes, for a combined upper exposure of **$2.754**, below the user-authorized $2.93. No second TinyAgent run was started.

## Two-refresh validation and final database

Two consecutive production `services.sync.refresh` calls ran against the same six-source database, unchanged preferences, concurrency 1, and a two-detail-page budget. A third post-fix refresh checked TMA’s corrected listing-link parser; it was partial because the cumulative TinySearch quota had been exhausted.

| Refresh | Elapsed | Search calls | Listing Fetch URLs | Detail Fetch URLs | New job rows | Already known / details avoided | Deferred candidates |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 118.4 s | 12 | 6 | 2 | 1 | 5 / 5 | 78 |
| 2 | 21.5 s | 12 | 0 (listing cache) | 2 | 1 | 6 / 6 | 76 |
| Post-fix check | 27.4 s | 8 provider calls (4 further calls denied by the local cap) | 0 | 2 | — | 8 / 8 | 77 |

Across the two required sequential refreshes, nine job identities remained stable; the registry had no duplicate URL groups after the second pass (10 total rows at that point), and repeated detail work was avoided for 11 known jobs across the two reports. Deferred candidates continued through the queue policy; 77 were queued after the post-fix check. The final isolated database has 11 job rows and exactly six enabled sources. No Bosch/SmartRecruiters source or direct listing API record was acquired.

The post-fix pass confirmed that TMA’s listing parser now extracts individual public TMA role links. Search calls for KMS, TMA, VietnamWorks, and Zalo were then denied by the approved local request cap; four such denials were not sent to TinyFish and did not incur provider usage. Source health stayed visible in the application: ELCA and FPT were healthy; KMS, TMA, VietnamWorks, and Zalo were partial. TMA, VietnamWorks, and Zalo also had listing coverage limitations (the VietnamWorks and Zalo category/listing pages did not expose individual posting links in TinyFetch).

The refresh UI rendered all six watchlist entries, the 11 isolated database rows, visible FPT dates, and per-source health/error states. `For you` correctly showed no recommendations while the rows were pending fit assessment.

The acquisition registry's post-run local normalization reparsed stored TinyFetch text, recovered four visible `Post Date` values, and corrected six generic titles. That reconciliation made **zero network calls**. It did not change any source set or fetch any direct API.

## Provider usage and cost

| Provider activity | Benchmark usage | Conservative estimate |
|---|---:|---:|
| TinySearch | 38 calls through TinyFish; four additional post-fix attempts stopped locally | $0.190 at the maximum displayed wallet rate |
| TinyFetch | 35 URLs | $0.035 at the maximum displayed wallet rate |
| TinyAgent | 1 run, 40 steps | $0.640 at $0.016/step |
| Jev | 0 calls | $0 |
| DeepSeek planning/explanations | 0 calls | $0 |

The app-ledger estimate for this iteration was **$0.865**. Nine preliminary Search queries and 27 preliminary Fetch URLs were outside that application-ledger delta; their conservative rate-based upper bound was **$0.072**. The combined conservative iteration estimate is therefore **$0.937**. TinySearch/Fetch may be free under the account’s published allowance; the estimate uses the higher displayed wallet rates and is not a wallet invoice. The cumulative ledger moved from $0.19222014 to approximately $1.05722014, with no reserved cost remaining.

## Limitations

- No verified reference inventory exists, so discovery recall was not measured.
- The comparison is bounded by the small per-source detail budget and one TinyAgent run on FPT. It does not prove all current openings were found.
- Four visible dates come only from FPT. Other pages provided no accepted vacancy-level date evidence.
- KMS's only verified listing-extracted role was in Mexico. ELCA detail pages had proxy errors; Zalo and VietnamWorks listing extraction yielded no individual posting URLs; some Search candidates were stale or lacked company verification.
- No live Jev recommendation or DeepSeek explanation was generated in this fresh database. Existing regression tests cover their preserved matching, evidence validation, and cache reuse behavior.
- The four Search cap denials during the post-fix refresh reduced source coverage; they were local and uncharged.

The benchmark shows the TinyFish ecosystem can surface useful Vietnam AI and engineering job pages, especially when Search and Fetch listing extraction are combined. This run was still partial: limited date coverage, stale or unverified Search leads, one Mexico role, partial source health, no live fit recommendations, and no recall reference set prevent a stronger daily-readiness claim.
