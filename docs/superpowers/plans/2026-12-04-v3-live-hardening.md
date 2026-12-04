# V3 Live Validation and Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Verify and harden the V3 live job discovery pipeline under the approved provider budgets.

**Architecture:** Make focused deterministic changes in the existing identity, planner, and FastAPI orchestration code. Run the existing production sync route against a fresh isolated SQLite file, with live provider calls counted outside the production database, then persist measurements in the requested evaluation documents.

**Tech Stack:** Python 3.11+, FastAPI, SQLite, HTTPX, React/Vite, Playwright, TinyFish Search/Fetch, Jev, and DeepSeek.

## Global Constraints

- Keep credentials in `.env`; never print credentials or place them in Git.
- Do not read or write the user's existing jobs, preferences, or CV during the experiment.
- Stay within 40 TinySearch requests, 100 TinyFetch URLs, 6 planner/refinement requests, 50 unique Jev candidate evaluations, and 20 DeepSeek explanations cumulatively.
- Do not invoke TinyAgent or bypass CAPTCHA, login, bot blocking, or access denial.
- Use a synthetic career profile and preserve the existing app and user data.
- Distinguish live provider observations, controlled replay, estimates, and actual charges.

---

### Task 1: Vacancy identity, evaluation reuse, and fair candidate ordering

**Files:** `jobradar/identity.py`, `app.py`, `tests/test_v3_identity.py`

**Interfaces:** `resolve_job_identity(connection, candidate, url)` remains the identity entry point. `candidate_priority(...)` continues to return sortable values with the priority band first.

- [ ] Add regression cases showing identical employer/title/location/type/JD with missing requisition IDs stay separate and create a potential-duplicate hint.
- [ ] Keep exact URL aliases and same-namespace requisition IDs as merge evidence; retain shared cache keys for equal effective Jev/DeepSeek inputs.
- [ ] Order candidates within a band by verified posting date descending, then oldest queued `discovered_at`, then URL.
- [ ] Add tests for recent-date preference, unverified-date neutrality, and eventual selection of older deferred URLs.

### Task 2: Revalidation, search planning, pagination, and outbound URL checks

**Files:** `app.py`, `jobradar/planner.py`, `tests/test_v3_planner.py`, `tests/test_v3_discovery.py`

**Interfaces:** `tiny_search(query, location, language, purpose, page=0)` passes a bounded page value to TinySearch. Existing source sync routes and query builder stay unchanged.

- [ ] Add configurable base/recent/saved/applied local detail revalidation windows; due detail requests retain `ttl=0`.
- [ ] Refine search-plan keys to include only preferences and source metadata sent to or used by the planner/query builder.
- [ ] Add bounded optional TinySearch pages and record page/request/result metrics; preserve the per-source detail cap and durable overflow queue.
- [ ] Reject direct-fetch targets whose resolved addresses are private, loopback, link-local, reserved, or otherwise non-global; keep redirects disabled.
- [ ] Add mocked HTTPX tests for pagination, plan-cache invalidation, private-address rejection, and provider-error isolation.

### Task 3: Budgeted live experiments and manually checked inventory

**Files:** `docs/evaluation/v3-live-results.json`, `docs/evaluation/v3-search-comparison.json`, `docs/evaluation/v3-error-analysis.md`

- [ ] Inspect only existing source configuration from the local watchlist and seed source rows into a fresh live database.
- [ ] Add a synthetic career profile without CV data or consent.
- [ ] Record five source URLs, observation time, source-access coverage, and manually checked posting URL/title/date inventory.
- [ ] Run cold-start and immediate-repeat syncs through the app API, stopping before each cumulative limit.
- [ ] Compare deterministic, cached planner, and adaptive search with independent discovery histories and shared verified detail content.
- [ ] Review a small set of source pages against acquired records and review Jev/DeepSeek evidence.
- [ ] Run controlled replay checks for historical URLs, reposts, equivalent content on different URLs, material JD changes, and preference invalidation.

### Task 4: Browser verification, evaluation docs, regression suite, and handoff

**Files:** `docs/EVALUATION_V3.md`, `PROGRESS.md`, `docs/screenshots/v3/`

- [ ] Run the production frontend and backend against the isolated live database and capture genuine live screenshots.
- [ ] Update V3 evaluation and progress with source coverage, request usage, latency, cache outcomes, errors, and evidence references.
- [ ] Run `.venv/bin/python -m pytest -q`, `npm run build --prefix frontend`, and the documented browser smoke test.
- [ ] Run `git diff --check`, commit verified changes, and push only to `implementation/v3-incremental-radar`.
- [ ] Report portfolio-demo readiness and remaining evidence limits.
