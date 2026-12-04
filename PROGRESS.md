# TinyJobRadar implementation progress

## V3 incremental radar — implementation branch

- Started `implementation/v3-incremental-radar` from the latest `implementation/v2-lean` history after inspecting the repository, local changes, implementation, tests, and provider contracts. The pre-existing untracked `docs/superpowers/plans/2026-11-29-watchlist-delete.md` is user work and is intentionally left untouched.
- Added additive identity, URL-alias, observation, content, potential-duplicate, deferred-candidate, search-plan, shared evaluation/explanation cache, and sync-summary persistence. Existing job records remain the compatibility surface; migrations preserve saved, applied, unread, and first/last-seen state.
- Added conservative URL, namespaced requisition, exact corroborating-content, and review-only near-duplicate resolution. Source publication evidence is ranked and kept distinct from discovery time; lower-ranked conflicting dates do not replace stronger evidence.
- Separated source acquisition from unique-job evaluation. Candidate overflow and retryable failed details persist for later refreshes, sources fail independently, and stored jobs survive a Jev/DeepSeek failure. A per-sync TinyFetch single-flight coordinator coalesces duplicate URL detail work across selected sources.
- Added local content and shared Jev/explanation caches, bounded cached DeepSeek role planning and conditional refinement, source-locked query construction, opt-in local daily scheduling, employment preferences, and sync coverage/cache telemetry. TinyAgent remains separately confirmed and live-only.
- Updated Discover, Watchlist, Preferences, and Sync History surfaces for discovery deltas, posting-date uncertainty, coverage, scheduled refresh, employment preferences, cache/provider metrics, and truthful cost reporting.
- No V3 provider credits or live extraction were used. `docs/EVALUATION_V3.md` records the regression scope and the still-unmeasured live recall, date accuracy, matching quality, and cost targets.
- Final V3 verification: `.venv/bin/python -m pytest -q` passed 109 tests (five existing Starlette/FastAPI deprecation warnings); `npm run build --prefix frontend` passed TypeScript and Vite; `git diff --check` passed. Chromium smoke passed against a Demo server with `/tmp/tinyjobradar-v3-smoke.sqlite3`, with no provider calls, including the full scripted desktop workflow and a 390px horizontal-overflow check. The actual screenshots are under `docs/screenshots/v3/`.

## V3 live validation and hardening — 2026-12-04

- Ran the actual Live sync pipeline twice against isolated `/tmp/tinyjobradar-v3-live-20261204.sqlite3`, using five watched sources and a synthetic early-career profile. No local production database or CV was opened or modified; no TinyAgent was used.
- Cold run: 5/5 sources incomplete, 7 acquired identities, 4 with high-confidence ATS dates, 48.07s. Immediate repeat: ITviec was correctly skipped after `bot_blocked`; remaining 4 sources were incomplete, 7 new identities, 4 high-confidence ATS dates, 47.89s. The second run selected different URLs, so live Jev/DeepSeek/detail cache hits and avoided fetches were all zero; unchanged-candidate live cache efficiency remains unmeasured.
- Manual source inventory was bounded and incomplete. Bosch SmartRecruiters supplied a directly verified AI Engineer Intern (2026-12-03). ITviec was bot-blocked; VietnamWorks returned 403/410 on manual refresh; FPT direct pages showed Cloudflare verification and an unresolved one-day date discrepancy; VNG detail pages failed, and its NextGen page was a multiposition program rather than a vacancy. No access control was bypassed.
- Deterministic replay of captured live content (zero provider calls) corrected one false VNG program row, marked one expired FPT posting closed, normalized FPT and VietnamWorks title/company/location fields, preserved unknown dates and locations, and found 13 individual postings among 14 identity rows (12 active after deadline checks). This exploratory sample is not a representative quality estimate.
- Hardened vacancy identity so exact content fingerprints create potential-duplicate hints instead of automatic merges; preserved shared evaluation-cache reuse by effective inputs. SmartRecruiters aliases now use numeric requisition IDs. Deferred URLs get FIFO service and old queued work cannot starve behind new arrivals; verified recent dates break ties. Recent/saved/applied detail revalidation windows are configurable.
- Added pagination/query controls, deadline and multiposition guards, public-address checks for direct fetch fallback, planner/refinement failure counters, and source-level outcome attribution that reconciles with the global sync summary. Added regression coverage for identical-content vacancies without IDs, shared evaluation cache, reposts, recency/FIFO, paging, revalidation, and planner errors.
- Search comparison: deterministic ITviec query and cached DeepSeek plan each returned 10 rows; the plan had 7 unique URLs after 3 aliases and more early-career AI title coverage. Board blocking prevented detail verification; the two observed ground-truth jobs were not both found. Conditional refinement did not trigger. There is no evidence yet that LLM planning/refinement improves verified recall or precision.
- Provider usage observed in production syncs: 8 TinySearch requests, 36 TinyFetch URL records, 4 planner requests, 13 Jev candidates, 1 DeepSeek explanation, and 0 TinyAgent calls. TinyFish wallet remained $37.552 between sampled checks. Conditional cost estimate at published non-free rates was about $0.07966, not a measured bill.
- **Budget accounting limitation:** An early regression-suite run inherited the configured DeepSeek key, so generic discovery tests may have attempted untracked planner requests. Exact count and token usage cannot be recovered; total cumulative planner use and compliance with the six-request cap cannot be certified and may have exceeded it. `tests/conftest.py` now clears all configured provider credentials by default; tests provide fake credentials for HTTPX mock transports. No provider calls were made after this was discovered.
- Current checks: `.venv/bin/python -m pytest -q` passed 125 tests (five existing Starlette/FastAPI deprecation warnings); `npm run build --prefix frontend` passed TypeScript and Vite; `git diff --check` passed; Demo Chromium workflow and 390px responsive screenshot smoke passed against an isolated database with no provider requests.
- Live evidence and caveats: `docs/evaluation/v3-live-results.json`, `docs/evaluation/v3-search-comparison.json`, and `docs/evaluation/v3-error-analysis.md`. Live/replay screenshots are in `docs/screenshots/v3-live/`; replay screenshots use the captured live records after local-only normalization.
- Portfolio status: useful for demonstrating partial live acquisition and grounded matching, but not ready to claim reliable multi-source recall, posting-date accuracy, cache savings, or recommendation quality. The source coverage and budget-accounting caveats must be shown with any demo.

## V2 implementation history

- Implemented on `implementation/v2-lean`, created from `origin/plan/v2-lean-handoff` before application edits.
- Default Live discovery now uses one TinySearch query plus TinyFetch listing/link extraction, canonicalized candidate merge, and bounded detail Fetch batches. Demo remains provider-free and visibly simulated.
- Title matching stays deterministic. JD matching uses context-sized Jev Choice batches, minimal hard guards, conservative review routing, DeepSeek explanations for Strong/Possible only, quote validation, and SQLite cache keys.
- Added additive SQLite migrations for decisions, explanations, source blocking, and per-run search/fetch/match/provider usage. Existing job identity and user state remain in place.
- Added separately confirmed, narrow TinyAgent fallback. It stops at source restrictions, retains remote IDs on uncertain outcomes, and reports steps/cost estimates only when mocked/provider metadata includes steps.
- Added UI match bands/explanations, blocked-source status and retry, run counts/usage, TinyJobRadar branding, and Demo labels.
- Verification: final `.venv/bin/python -m pytest -q` passed 39 tests (one existing Starlette/httpx deprecation warning). `npm run build --prefix frontend` and `git diff --check` passed before the latest focused guardrail change; the latest full backend suite passed 39 tests.
- Automated provider tests use mocked HTTPX transports. A user-approved live spot check was also run on 2026-11-29: TinySearch 1 request/10 results; TinyFetch 3 requests (Bosch listing returned 19 links, one non-REF299780Z Bosch detail was fetched, and VNG returned no per-URL blocking error); Jev 2 requests/2,047 input and 119 output tokens; DeepSeek 3 requests/726 input and 605 output tokens; TinyAgent 0 requests. The first Jev result from live detail text had confidence 0.45 and was routed to `needs_review`. A local aligned Bosch fixture received a Strong decision at confidence 1.0; DeepSeek's final response for that fixture passed candidate and quote validation with one grounded quote. Earlier DeepSeek outputs were rejected by the guard, prompting a stricter schema/quote prompt and validator.
- Provider API usage was available for Jev/DeepSeek; TinyFish did not report wallet charges in these responses, and no wallet-delta check was made. Mock fixture telemetry (including Agent 3 steps/$0.048 and Jev/DeepSeek values) is synthetic and separate from the live totals above.
- Follow-up live check after loading the V2 backend on Bosch VN: TinySearch returned 10 results; the merged detail set contained 20 URLs; TinyFetch made 3 requests and returned 12 successful details plus 8 failures. One detail error was `bot_blocked`, and the pre-fix guard incorrectly blocked the whole source and discarded the 12 successes. The source is unblocked again, and the mixed-result policy now stores successful details with partial coverage. The updated guard was verified with a regression test; no second paid/live sync was run after that fix.
- The prior local feed contained 2 example.com test records before a legacy run finished. That run added 9 Bosch postings, so the local database now contains 11 records total (9 Bosch and 2 test records). The test records were retained to preserve local data.
- Chromium workflow and responsive checks passed against an isolated Demo server using a temporary database. Screenshots were written under `/tmp`; no live app server or provider calls were used in the browser smoke. The live spot check is not a quality benchmark, and live posting availability can change.

## V1 MVP progress (historical)

- Audited V0.3, read its documentation, and ran the eight inherited tests. The archive had no Git history and no local credential file.
- Network diagnostics passed DNS and HTTPS. The authenticated smoke test completed and exposed the `run_id` and `result` mismatch. The integration now accepts both API shapes and validates structured output.
- Migrated all previous UI workflows to React, TypeScript, Vite, and Tailwind. FastAPI serves the production build.
- Ran live synchronization across Cloudflare, Mozilla, and Linear’s Ashby board twice. The same 60 canonical URLs persisted, with zero inserts on the second batch and saved, applied, and read flags retained.
- Ran the benchmark against the reviewed public-board snapshot and retained evidence in `docs/evaluation`.
- Added regression coverage for malformed events and mixed-success batches, loopback and origin checks, partial state updates, and unsafe URL forms. The full suite passed 18 tests.
- Verified the production interface in Chromium, including source add, pause, follow and individual sync, batch sync, search, save, apply, read, preferences, manual import, and responsive live screenshots.
- Started a live Mozilla sync from Chromium and verified progress, terminal status, a remote ID and zero new rows. A separate Mozilla run produced a stable $0.048 USD account wallet delta.
- Scheduled monitoring, authenticated sources, automatic LinkedIn collection and public hosting are outside the MVP.


## Approved V2 extension — not implemented yet (2026-11-29)

- Job freshness semantics: source posted_at is distinct from first_seen/last_seen; New requires a verified source posting date; recency filter defaults to 30 days.
- CV profile: one private local PDF, local text extraction, preview/edit, PII redaction, explicit consent, replace/delete.
- CV-aware Jev: one Choice plus five Score questions per candidate; Choice is canonical band, score is normalized fit signal, not hiring probability.
- DeepSeek explanation: evidence pairs linking CV excerpts to JD requirements, gaps, role reality, career relevance, and concrete application strategy.
- Specification: docs/CAREER_PROFILE_V2.md and amendments at end of PLAN_V2.md.
- These are approved requirements only. No app implementation or live provider verification has been performed for them yet.

## V2 freshness and career profile implementation — 2026-11-29

The earlier “not implemented yet” note above is historical and superseded by this section.

- Added source posting-date fields/provenance/confidence and separated them from first_seen/last_seen and unread state. Added date-derived freshness badges, 30-day default filtering, explicit undated group, and posted/first-discovered dates.
- Added local PDF upload/extraction, preview/edit, heuristic PII redaction, explicit content-hash consent, replace/delete, owner-only private files, and CV-dependent cache invalidation. `/api/state` does not include CV text, profile metadata, filenames, or paths.
- Jev JD requests now include one Choice and five Score questions per candidate. The overall Score maps 0–4 to 0–100 directly; sub-scores are diagnostics. Choice remains canonical, with minimal review routing for missing/low-confidence or materially inconsistent results.
- DeepSeek receives only Strong/Possible candidates and, when consented, sanitized CV evidence. Python validates quotes against their original source and assembles displayed claims and strategy from validated evidence and Jev output.
- Added additive SQLite fields/migration and React controls for CV lifecycle, freshness filtering, fit diagnostics, and structured evidence.
- No provider API calls or credits were used for this implementation turn. The user's local two-page CV passed a temporary local extraction smoke (6,491 extracted characters), then the temporary stored copy was deleted. Its text was not printed, placed in tests, or committed.
- Final verification for this turn: `.venv/bin/python -m pytest -q` passed 60 tests with one existing Starlette/httpx deprecation warning; `npm run build --prefix frontend` passed TypeScript and Vite; `git diff --check` passed. Live validation and labelled decision-quality evaluation remain outstanding.

## V2 production hardening — 2026-11-30

- Fixed Jev cache identity using a deterministic canonical fingerprint for JD, desired work, role/location/seniority alternatives, search mode, consented CV content, model, rubric, confidence threshold, and Jev prompt version. DeepSeek explanations now use a separate model/prompt/validator/evidence fingerprint. Failed/fallback explanations are not cached; later syncs retry DeepSeek without rerunning Jev.
- Normalized missing/blank company names to SQL NULL without discarding valid jobs. Added additive explanation-cache and interactive-URL migrations.
- Preserved successful TinyFetch detail results when other URLs require interaction; records per-URL failures and partial coverage. Interactive fallback remains approval-gated.
- Strengthened CV redaction for names beside titles, phone formats, and header portfolio URLs while preserving employment dates, GPA, and experience durations. CV remains local; only sanitized extracted text after consent reaches providers.
- DeepSeek explanations retain cited natural-language fields only when references resolve to validated CV/JD evidence. Truncated output is rejected, and Jev Choice remains canonical. UI exposes all five score dimensions with confidence as diagnostic signals, not hiring probabilities.
- Automated regression coverage added/updated for cache transitions, explanation retry, optional company, date provenance, PII, partial Fetch, and frontend contract.
- Final mocked verification: 68 tests passed with one existing Starlette/httpx deprecation warning; frontend TypeScript/Vite production build passed; `git diff --check` passed. Live provider results are recorded separately below.


## User-approved live API smoke — 2026-11-30

- Used the existing local `.env` keys without printing them, an isolated `/tmp` SQLite database, and no real CV. No TinyAgent was invoked.
- TinySearch was limited to its first search result, but Bosch's fetched listing page contributed additional links: 19 URLs were discovered, 15 fetched, and 4 failed. Coverage was correctly reported `partial`; 15 records were stored in the temporary database.
- Jev processed those 15 candidates. Provider-reported usage was 22,395 input and 3,636 output tokens. The decisions included review/insufficient/not-relevant outcomes; none was Strong/Possible, so the actual discovery run did not call DeepSeek. This is a live contract smoke, not a job-quality evaluation.
- DeepSeek was tested separately with one synthetic CV/JD candidate. The first response parsed but Python rejected its evidence; tightening the output schema exposed DeepSeek's requirement that JSON mode prompts explicitly contain the word “JSON”. After fixing the prompt and bumping the explanation prompt version to `cv-evidence-v3`, a new live response parsed and passed evidence validation. The two intervening HTTP 400 responses reported no token usage. Successful DeepSeek responses reported 481/653 and 584/349 input/output tokens, respectively.
- No actual CV data was sent. The labelled 20–30-pair live matching-quality evaluation remains outstanding.
