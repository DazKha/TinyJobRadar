# Pure TinyFish Acquisition Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` to implement this plan task-by-task with review checkpoints.

**Goal:** Measure whether TinyJobRadar can produce useful Vietnam job discovery using only TinyFish Search, Fetch, and one cost-bounded TinyAgent run.

**Architecture:** Add an isolated benchmark source manifest and database, run the three acquisition paths sequentially into the existing URL-keyed candidate registry, then verify candidates through TinyFetch and the normal posting parser. Use the production refresh pipeline twice on that same database, with existing provider budgets deferring new Jev/DeepSeek calls, and write a compact, URL-level evidence report.

**Tech Stack:** Python 3.10+, FastAPI service modules, SQLite, httpx, TinyFish Search/Fetch/Agent APIs, React/Vite frontend.

## Global Constraints

- Exclude Bosch and all SmartRecruiters-powered sources from the fresh benchmark watchlist and live refreshes.
- Keep the user's current database/watchlist and the SmartRecruiters adapter unchanged.
- Use only TinySearch, TinyFetch listing extraction, and TinyAgent for vacancy discovery; use TinyFetch for all job-detail extraction.
- Do not add ATS adapters, direct listing APIs, Playwright scrapers, or BeautifulSoup network scraping.
- Run source experiments sequentially. Run at most one live TinyAgent experiment, on FPT Software, without `max_steps`, with a 300-second duration, structured output, and no retry.
- The TinyAgent result is limited to two listing pages and five relevant posting URLs; stop when that result is collected.
- Keep only public Vietnam career sources and stop on access restrictions; do not claim recall without a verified reference inventory.
- Preserve Jev matching and evidence-grounded DeepSeek explanations while deferring new live AI calls under the exhausted provider caps.
- Complete the requested regression checks, live refreshes, frontend verification, documentation, commit, and push.

## File Structure

- Create `evaluation/tinyfish_benchmark_sources.json` with the six verified public career sources and their canonical URLs/domains.
- Create `evaluation/prepare_tinyfish_benchmark_db.py` to refuse overwrites and seed a new database with only those sources and synthetic no-CV preferences.
- Modify `backend/providers/tinyagent.py`, `backend/config.py`, `backend/validation_budget.py`, and `backend/services/sync.py` for standard-account asynchronous TinyAgent execution and TinyFetch-only detail verification.
- Create `evaluation/run_tinyfish_acquisition_benchmark.py` to execute A/B for all sources and C only for FPT, merge leads into the global candidate registry, and report per-method evidence and provider use.
- Create `evaluation/run_tinyfish_refresh_validation.py` to run and record two sequential production refreshes against the same isolated database.
- Create `tests/test_tinyagent.py` and `tests/test_tinyfish_benchmark.py` for parameter, cost-bound, URL-scope, strategy-attribution, deduplication, deferred-processing, and cache-reuse regressions.
- Update `evaluation/tinyfish_acquisition_benchmark.md`, `evaluation/tinyfish_acquisition_benchmark.json`, `docs/provider-contracts.md`, and `README.md` with observed results and limitations.

---

### Task 1: Prepare and verify the source manifest and isolated database

**Files:**
- Create: `evaluation/tinyfish_benchmark_sources.json`
- Create: `evaluation/prepare_tinyfish_benchmark_db.py`
- Test: `tests/test_tinyfish_benchmark.py`

**Interfaces:**
- The manifest contains `id`, `name`, canonical `url`, `source_type`, allowed hostnames, TinyAgent eligibility, and public-access evidence for exactly Zalo, FPT Software, KMS Technology, TMA Solutions, ELCA Vietnam, and VietnamWorks (replacement for inaccessible TinyFish/Dover careers).
- `prepare_tinyfish_benchmark_db.py --database PATH` initializes only the new SQLite file, inserts the six sources, and applies synthetic preferences for AI, software/backend engineering, automation, and technical consulting.

- [x] Verify canonical URLs for the selected/replacement sources with TinyFish Search/Fetch; record redirects and listing extractability.
- [x] Reject any manifest row whose URL or allowed hostname is Bosch, SmartRecruiters, or a SmartRecruiters-powered employer page.
- [x] Make the preparation script fail if the requested database already exists; do not read or modify the configured user database.
- [x] Test that exactly six source IDs are created and no unrelated source row is present.

### Task 2: Support standard-account TinyAgent within the approved cap

**Files:**
- Modify: `backend/providers/tinyagent.py`
- Modify: `backend/config.py`
- Modify: `backend/validation_budget.py`
- Modify: `backend/services/sync.py`
- Create: `tests/test_tinyagent.py`

**Interfaces:**
- `TinyAgentClient.discover(source, preferences)` starts `/v1/automation/run-async`, omits `agent_config.max_steps`, sends `max_duration_seconds: 300` and `output_schema`, polls `/v1/runs/{run_id}`, and sends `/v1/runs/{run_id}/cancel` if its task is cancelled after a run ID is received.
- Structured postings contain public posting URL, title, company, and location only. TinyFetch remains responsible for the full JD.
- The single-run reservation uses the documented default of 150 steps plus one possible wrap-up step at `$0.016` per step, for a maximum reservation of `$2.416`.

- [x] Remove the beta-capability gate and the code path that sends `max_steps`; keep the supported 300-second duration bound.
- [x] Poll terminal statuses without retrying failed, timed-out, or ambiguous run-creation requests.
- [x] Validate each result against the source's allowed public host/path and the five-posting maximum.
- [x] Route TinyAgent-discovered URLs through TinyFetch HTML detail verification instead of accepting agent-written JD text.
- [x] Add mocked tests for the request body, async lifecycle, cancellation, default-step maximum reservation, no retries, and public URL scope.

### Task 3: Compare acquisition strategies and merge verified candidates

**Files:**
- Create: `evaluation/run_tinyfish_acquisition_benchmark.py`
- Modify: `backend/services/discovery.py`
- Modify: `backend/services/sync.py`
- Test: `tests/test_tinyfish_benchmark.py`

**Interfaces:**
- `run_benchmark(database_path, methods, source_manifest)` executes sequentially and returns one JSON-serializable record per source and strategy.
- Strategy A performs bounded TinySearch queries followed by TinyFetch detail extraction.
- Strategy B fetches the source listing with TinyFetch, extracts same-source public posting URLs locally, then fetches details with TinyFetch.
- Strategy C runs once on FPT Software only, with the two-page/five-posting goal, then fetches returned detail pages with TinyFetch.
- Candidate identity is the canonical posting URL; strategy evidence records all methods that found it while detail verification is performed once per unique URL.

- [x] Record discovered leads, in-scope posting URLs, candidate overlap, verified substantive JDs, date evidence, recommendation availability, latency, usage, and source-specific failures.
- [x] Require individual posting evidence and a substantive description before counting a verified vacancy.
- [x] Persist unique candidates through the production candidate registry and keep per-strategy observations in the report.
- [x] Compute C-only verified URLs as verified C results absent from A and B; label them as observed incremental contribution, not recall.
- [x] Test same-URL overlap, distinct URL preservation, source scoping, invalid/general-page rejection, and one-time detail verification.

### Task 4: Run two consecutive refreshes and validate history/cache behavior

**Files:**
- Create: `evaluation/run_tinyfish_refresh_validation.py`
- Modify: `evaluation/run_tinyfish_acquisition_benchmark.py`
- Test: `tests/test_tinyfish_benchmark.py`

- [x] Run the actual `services.sync.refresh` pipeline twice, sequentially, with the same six-source database and unchanged preferences.
- [x] Record discovery/detail request counts, new/known/duplicate/reposted/updated jobs, deferred candidates, source health, date provenance, Jev/DeepSeek calls, cache hits, latency, usage, and cost on both passes.
- [x] Confirm the second refresh creates no duplicate vacancy identities and processes deferred candidates according to the normal queue policy.
- [x] Confirm the exhausted live AI budgets cause deferred evaluation/explanation work rather than new provider calls; verify cache reuse with existing deterministic cache fixtures and report live cache hits separately.
- [x] Assert all sources in each run are from the manifest and every measured direct SmartRecruiters API request count is zero.

### Task 5: Publish evidence, verify the frontend, and deliver the branch

**Files:**
- Create: `evaluation/tinyfish_acquisition_benchmark.md`
- Create: `evaluation/tinyfish_acquisition_benchmark.json`
- Modify: `docs/provider-contracts.md`
- Modify: `README.md`
- Verify: `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/scripts/capture_screenshots.mjs`

- [x] Report discovered URLs, valid posting URLs, unique verified vacancies, substantive JD rates, publication-date coverage, relevant recommendations, strategy overlap, one-run TinyAgent-only vacancies, latency, provider use/cost, and source failures.
- [x] State that recall was not measured because there is no manually verified reference inventory.
- [x] Run the regression suite requested by the user, compile backend/evaluation Python, build the frontend, and inspect the rendered benchmark-facing views.
- [x] Check the final diff for SmartRecruiters/Bosch vacancies or direct API calls in benchmark evidence; keep the preserved adapter outside the benchmark path.
- [x] Commit the reviewed result on `codex/pure-tinyfish-acquisition` and push that branch to `origin`.
