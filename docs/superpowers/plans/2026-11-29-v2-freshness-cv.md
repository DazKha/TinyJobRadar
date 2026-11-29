# TinyJobRadar V2 Freshness and CV Implementation Plan

> **For agentic workers:** Execute the tasks inline with TDD and keep the existing FastAPI, React, and SQLite architecture.

**Goal:** Add source-grounded posting freshness, private local CV lifecycle, CV-aware Jev Choice/Score matching, and evidence-paired DeepSeek explanations without losing existing job or interaction state.

**Architecture:** Extend the existing `app.py` API, SQLite migrations, current React screens, and provider HTTPX calls. Keep CV files and editable text under ignored `data/private/cv/`; only user-approved sanitized text enters provider payloads. Derive freshness from source dates, never crawler timestamps.

**Tech Stack:** FastAPI, Pydantic, SQLite, HTTPX, React/TypeScript, pypdf, python-multipart, pytest, Vite.

## Global Constraints

- Preserve current API, sources, jobs, provenance, saved/applied/read state, and local databases with additive migrations.
- Automated tests use mocked provider transports only; do not call TinyFish, Jev, or DeepSeek.
- Never commit the user's PDF, extracted CV text, private profile data, local filesystem path, or provider secrets.
- Provider context may contain only user-approved sanitized CV text; never include PDF bytes, original filename, path, email, phone, street address, or personal contact links.
- Choice remains Jev's canonical decision; five Jev Score answers are ranking/diagnostic values, not hiring probabilities.
- A source posting date is separate from `first_seen` and `last_seen`; unknown stays unknown.

---

### Task 1: Source-grounded posting dates and safe migrations

**Files:** `app.py`, `tests/test_v2.py`, `docs/ARCHITECTURE_V2.md`, `docs/DECISIONS_V2.md`

**Interfaces:** Add date provenance fields to `Job`; add `extract_posting_dates(record, content)` and a date parser that preserves date-only calendar values and offsets. Extend `jobs` additively with `posted_at_source`, `posted_at_confidence`, `posted_at_raw`, `updated_at`, and `updated_at_source`.

- [ ] Write failing tests for ATS/Schema.org dates, visible dates, malformed/conflicting evidence, date-only non-shifting, timezone offsets, and legacy migration state preservation.
- [ ] Run the focused tests and confirm they fail for the missing fields/behavior.
- [ ] Implement extraction with source precedence: explicit ATS/API or Schema.org `datePosted`, then explicit visible posting date. Never use first/last seen, crawl time, Search timestamp, or HTTP Last-Modified.
- [ ] On upsert, preserve existing user flags and first-seen date; update posting metadata only from reliable evidence.
- [ ] Run the focused tests and record the result.

### Task 2: Freshness policy, sorting, and feed controls

**Files:** `app.py`, `frontend/src/api.ts`, `frontend/src/main.tsx`, `frontend/src/style.css`, `tests/test_v2.py`

**Interfaces:** Add pure `freshness_label(job, now)` and `within_posted_window(job, window, now)` helpers. Keep `is_new` only as unread interaction state. The API continues returning that flag but also exposes source date evidence and derived freshness fields.

- [ ] Write failing tests for May-first-seen-in-November, exact 24h/3d/7d/14d/30d windows, stale postings, recently updated old postings, and unknown dates.
- [ ] Run the focused tests and confirm failure.
- [ ] Implement a 30-day default filter, Any time, unknown-date inclusion enabled by default, explicit unknown-date group, posted-date sorting, and separate posting/discovery dates.
- [ ] Change the existing unread control/badge copy so `is_new` never renders as a posting-freshness badge.
- [ ] Run the frontend build and focused backend tests.

### Task 3: Private local CV lifecycle and consent

**Files:** `.gitignore`, `requirements.txt`, `app.py`, `tests/test_v2.py`

**Interfaces:** Add one-row `career_profile` metadata in SQLite and private file storage below `data/private/cv/`. Add `POST/GET/PUT/DELETE /api/cv` and `POST /api/cv/consent`. The preview endpoint is the only general API surface that returns editable CV text.

- [ ] Add mocked/local tests first for PDF signature, 10 MB limit, parseability, empty/scanned text, safe random paths, edit, consent, replace/delete cleanup, and job-state preservation.
- [ ] Run the focused tests and confirm expected failures.
- [ ] Add pypdf and multipart dependencies after verifying the current environment; stream and cap uploads, extract selectable text locally, and return a clear unsupported-OCR response for empty text.
- [ ] Add deterministic PII redaction for emails, phone numbers, street addresses, and personal contact URLs; preserve professional work evidence.
- [ ] Require consent before provider use. Ensure `/api/state`, logs, static assets, and error responses never expose CV text/path/content.
- [ ] Add `data/` to `.gitignore`; keep synthetic PDF fixtures only.
- [ ] Run focused tests and a local extraction smoke that prints only non-sensitive counts/status.

### Task 4: CV-aware Jev Choice and Score batches

**Files:** `app.py`, `tests/test_v2.py`, `docs/PROVIDER_CONTRACTS_V2.md`

**Interfaces:** Change `jev_batch(profile, candidates, cv_evidence=None)` to send one Choice and five Score questions per candidate. Parse official Score answers as `{type, score, confidence, legend, probabilities}` with score 0–4 and keys `"0"`–`"4"`; persist raw probabilities/confidence and normalized `round(score * 25)`.

- [ ] Write failing tests for request question names/types/ordered five-level rubrics, 0–100 normalization, missing/invalid answer shapes, low confidence, choice/overall-score disagreement, CV/no-consent payload differences, batch context bounds, and cache-key invalidation.
- [ ] Verify red failures before changing production code.
- [ ] Include one shared sanitized CV evidence value and existing career preferences in Jev state only after consent; otherwise retain preference-only context.
- [ ] Pack batches using the full six-questions-per-candidate payload estimate and request/per-question budget; Choice remains canonical and inconsistent/low-confidence results become `needs_review`.
- [ ] Add score fields to additive persistence and API types; rank by normalized fit score within decision band.
- [ ] Run focused tests; no real Jev request.

### Task 5: Structured CV↔JD DeepSeek evidence and UI

**Files:** `app.py`, `frontend/src/api.ts`, `frontend/src/main.tsx`, `frontend/src/style.css`, `tests/test_v2.py`

**Interfaces:** DeepSeek returns verdict, evidence pairs, score interpretation, classified gaps, role reality, career relevance, application strategy, and caveats. Every quote carries a source (`cv` or `jd`) and exact excerpt.

- [ ] Write failing tests for schema bounds, unknown IDs, exact quote validation against sanitized CV/JD, unsupported quote removal, no CV/provider context without consent, preserved Jev decision, and fallback behavior.
- [ ] Confirm the tests fail before implementation.
- [ ] Replace generic prompt/output with the approved structured analysis, passing only sanitized approved CV text and relevant JD/Score evidence.
- [ ] Validate every excerpt against its original source and drop unsupported pairs/quotes. DeepSeek never changes Jev decision, score, or confidence.
- [ ] Add CV page upload/preview/edit/consent/replace/delete controls, explain provider sharing, and show candidate-specific fit score and explanation details on jobs.
- [ ] Confirm replacing/deleting CV removes only CV files and CV-dependent caches; do not auto-sync or alter job interaction flags.
- [ ] Run focused tests and frontend build.

### Task 6: Documentation and full verification

**Files:** `AGENTS.md`, `README.md`, `PLAN_V2.md`, `PROGRESS.md`, `docs/CAREER_PROFILE_V2.md`, `docs/PROVIDER_CONTRACTS_V2.md`, `docs/ARCHITECTURE_V2.md`, `docs/DECISIONS_V2.md`, `docs/EVALUATION_V2.md`, `docs/DEMO.md`

- [ ] Document implemented privacy, date, consent, Jev Score, caching, and user-visible semantics; do not claim live provider quality.
- [ ] Run `.venv/bin/python -m pytest -q`, `npm run build --prefix frontend`, and `git diff --check`.
- [ ] Run the optional local CV extraction smoke only if the supplied file is readable, and print only pass/fail and aggregate counts.
- [ ] Inspect Git status and staged paths to prove the real CV/extracted text and `.env` are not included.
- [ ] Report implemented scope, files changed, tests/build results, privacy checks, remaining limits, and any unimplemented items.
