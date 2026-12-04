# V3 live error analysis

Observation window: 2026-12-04 05:45–06:35 UTC. The two product syncs ran against an isolated Live database with a synthetic career profile and no CV. Provider-backed runs used the reviewed baseline code at `c470a617316df7c7eda3098afcf5285e02706877`; fixes below were then checked with captured-content replay and mocked regressions. Replay results are not additional live observations.

## Material acquisition errors

| Finding | Evidence and effect | Change / retest |
|---|---|---|
| VNG multiposition program was accepted as a vacancy | The acquired VNGGames NextGen page describes a training program across several positions, with a March 30, 2026 deadline. This created one false individual-job row in the live DB. | Added a conservative multi-role hub / expired-deadline detector. Controlled replay rejected the program as a vacancy; test coverage exercises the guard. |
| FPT career pages returned generic titles and weak metadata | Three individual FPT pages were acquired on repeat. The stored labels were generic. One page's explicit Post Date (Nov 28) differed by one day from a prior listing observation (Nov 29); direct revisit met Cloudflare verification. One role had an `NT` suffix but the acquired detail lacked a location. | Replay extracts title/company and only explicit visible dates; closed AI Champion is marked closed. Unknown location stays unknown. The one-day discrepancy remains unresolved; no Cloudflare challenge was bypassed. |
| VietnamWorks pages had wrapper titles and incomplete dates | Two real details were fetched with long JD text, but the board provided no sufficiently reliable posting date; direct browser refresh later returned HTTP 403. | Replay normalizes the title, employer, and observed HCMC location while preserving `posted_at=unknown`. No date is inferred from first-seen time. |
| ITviec was inaccessible to detail acquisition | TinyFetch reported `bot_blocked`; the source was blocked and excluded from the immediate repeat. Manual cards had two early-career/AI examples, but board refresh was also blocked. | Preserve explicit blocked status and partial coverage; no retry or access-control bypass. Recall and job-body quality for this source remain unknown. |
| Search yielded false candidates and stale content | FPT search returned navigation/landing and expired-role pages. VNG yielded a program hub. These represent real precision loss before replay guards. | Added listing/job URL and expired-page checks and replayed captured content. The exploratory post-replay valid-vacancy precision was 13/14; active-posting precision 12/14. These are not population estimates. |
| Several pages failed after candidate discovery | VNG had three target HTTP errors; first FPT run's four selected details failed; VietnamWorks also had failed/invalid URLs. All five cold-run sources were partial or blocked. | Continue preserving successful acquisitions and per-URL failures. Coverage is surfaced as partial/incomplete; no source is represented as complete. |

## Identity, queue, and cache

- Exact company/title/location/employment/JD fingerprints remain potential-duplicate evidence only. They no longer merge vacancies without stronger URL, namespaced requisition, or verified application identity. Regression coverage proves that same-content vacancies without requisition IDs remain distinct and can still share evaluation results when effective evaluation inputs match.
- SmartRecruiters slug variants now use their stable numeric requisition ID. This avoids treating changing title slugs as separate vacancy identities.
- The deferred candidate queue previously risked favoring URL order indefinitely. It now gives older queued candidates first opportunity and uses verified posting recency within equally ranked candidates. A deterministic queue test covers both recency and FIFO behavior.
- Live repeat Jev cache hits, DeepSeek cache hits, and detail fetches avoided were all zero. This does **not** establish cache failure: the repeat sync selected seven different identities, none of the cold run's selected detail URLs reappeared in the limited slice. Same-input reuse is therefore unmeasured live and covered by mocked tests only.
- Three deterministic search plans were reused on repeat with zero planner calls. The ITviec plan did not run again because ITviec was blocked. The two immediate syncs cannot assess a shorter detail revalidation interval because no unchanged URL was selected.
- Default local detail revalidation remains configurable at seven days, shortened to three days for recently posted, saved, or applied jobs. Mock tests verify window selection; this short run did not measure whether it improves freshness enough to offset added fetch volume.

## Matching and explanation review

- Thirteen unique candidates reached Jev across the two live batches; one candidate was rejected by the location guard before Jev. The combined live outcomes included one Strong, three Possible decisions routed to `needs_review`, one insufficient-evidence outcome, and eight not-relevant outcomes.
- The Strong Bosch `AI Engineer Intern` was a generic-role/title case with observed AI responsibilities, posted by the ATS on 2026-12-03, with a 4,732-character JD. DeepSeek returned one explanation. Manual review validated four displayed JD quotations against that stored JD and found no CV-derived evidence because no CV was present.
- This is one positive example, not a matching-quality benchmark. DeepSeek agreement, unsupported claims across a larger sample, qualification-gap accuracy, and practical recommendation quality remain unknown.
- Fit score `77` is retained only as the app's Jev diagnostic, not as a hiring probability.

## Statistics and telemetry defect

Live batch summary counts were global, while source rows showed zero matched/rejected counts. Added source attribution that assigns each unique canonical job's final outcome once to its first source observation; source row counts now sum to the global total. A regression test covers a cross-source duplicate. Planner/refinement failures also lacked categorized diagnostics: safe failure-code columns and aggregate counters now persist them. The original three planner fallbacks predate that change, so their exact failure reasons cannot be recovered.

## Security and access behavior

The review confirmed URL canonicalization rejects credentials, non-HTTP(S), unusual ports, and non-public targets; direct fallback validates all DNS answers as globally routable and does not follow redirects. Source-owned URLs remain constrained to their configured domains/tenants. ITviec bot blocking, VietnamWorks HTTP 403, and FPT Cloudflare challenges were retained as access errors. No CAPTCHA, login, or bot control was bypassed. TinyAgent was not used.

## Priority and remaining work

1. Keep ITviec, FPT, VNG, and VietnamWorks source coverage marked partial/blocked until pages can be read without bypassing their controls.
2. Collect a complete manually verified source inventory and rerun a larger search comparison before making recall or planner-effectiveness claims.
3. Validate the FPT one-day posting-date discrepancy from an accessible source or retain its medium-confidence date and disclose uncertainty.
4. Measure same-candidate Jev, explanation, and detail-cache hits in a controlled repeat fixture/live refresh where the source returns unchanged URLs.
5. Review a larger stratified sample of Jev and DeepSeek outputs before claiming recommendation quality.

Full numeric observations, source URLs, request budgets, and screenshots are in [`v3-live-results.json`](v3-live-results.json) and [`v3-search-comparison.json`](v3-search-comparison.json).
