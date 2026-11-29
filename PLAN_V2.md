# TinyJobRadar V2 — Lean implementation plan

**Status:** Approved design implemented on `implementation/v2-lean`; mocked verification and the user-approved live spot check are recorded in `PROGRESS.md` and `docs/EVALUATION_V2.md`. The live spot check is not a quality benchmark.
**Baseline:** main at cfaf31451880615d15342296c16b3ad7e1a4baf6.  
**Product:** TinyJobRadar.

This plan supersedes the historical V0.3 plan in `PLAN.md`. Read `CODEX_HANDOFF.md` and the V2 docs before editing application code.

## 1. Product outcome

Discover relevant public job postings without paying for a broad TinyAgent run on every source.

- TinySearch discovers candidate job URLs.
- TinyFetch reads known listing and detail URLs.
- TinyAgent is an explicit, narrow fallback when an accessible page genuinely requires interaction.
- Python handles orchestration, URL hygiene, minimal hard constraints, caching, and persistence.
- Jev makes one semantic decision per candidate inside a shared batch request.
- DeepSeek generates concise, evidence-grounded explanations for shortlisted jobs.

The app must distinguish no matches from incomplete discovery, insufficient evidence, and blocked sources.

## 2. Preserve the existing application

Keep FastAPI, React/TypeScript/Vite, SQLite, current local-first workflows, and existing tables. Preserve canonical URL identity, provenance, saved/applied/read/first-seen state, loopback security, parameterized SQL, and server-side secrets.

Do not rewrite the frontend, introduce LangGraph, another agent framework, vector DB, embeddings, ATS selector registry, separate candidate service, or another database. Do not reset SQLite or alter historical benchmark evidence.

## 3. Scope

### P0 — Required

1. TinySearch + TinyFetch acquisition.
2. Candidate URL merge, canonicalization, deduplication, and bounded detail fetching.
3. Minimal normalization from fetched page metadata and content.
4. Title mode: deterministic title alternatives plus explicit hard constraints.
5. JD mode: one Jev Choice decision per candidate, batched where context allows.
6. One DeepSeek batch explanation for Jev Strong/Possible candidates.
7. Minimal Python guardrails; no second semantic scoring engine.
8. TinyAgent fallback only after explicit user action.
9. Correct run status, coverage, counts, usage, and cost estimates where measurable.
10. Bosch REF299780Z, VNG CAPTCHA, and zero-result regressions.

### P1 — Small UX improvements

- Discovery/fetch/matching counts in Sync History.
- Strong/Possible match band and explanation on job cards.
- Blocked / Needs Agent source states and manual retry.
- Agent steps and estimated cost only when provider usage is available.
- Update visible branding to TinyJobRadar where appropriate.

### Deferred

Scheduled monitoring, automated LinkedIn collection, embeddings, vector search, LLM profile extraction, multi-agent workflows, broad ATS-specific selector libraries, public hosting.

## 4. Implementation phases

### Phase 0 — Audit and safe setup

- Read AGENTS.md, README, current architecture/decision docs, app.py, frontend contracts, migrations, and tests.
- Check git status; preserve uncommitted work.
- Run inherited tests and frontend build before editing.
- Confirm .env is ignored. Check only whether TINYFISH_API_KEY, JEV_API_KEY, and DEEPSEEK_API_KEY are configured; never print values.
- No live provider calls during tests or app startup.
- Use a temporary SQLite database for migration checks.

**Exit:** baseline tests/build pass or pre-existing failures are recorded.

### Phase 1 — Search + Fetch acquisition

1. Fetch the known career/listing URL using TinyFetch with Markdown and link/iframe-link extraction.
2. Run one concise TinySearch query per source by default. Include company/source, role keywords or a short JD phrase, and location. Set location=VN and an explicit language.
3. Run listing Fetch and Search concurrently when practical.
4. Merge search result URLs, listing links, and iframe links.
5. Canonicalize/deduplicate using the existing helper; keep legitimate external ATS detail domains.
6. Cap at 20 candidates/source.
7. Fetch detail URLs in batches of at most 10.
8. Preserve per-URL errors without discarding successful results in the same batch.
9. Normalize title, company, location, employment type, posted date, description, and source URL. Unknown facts remain null.
10. Keep TinyAgent out of the default path.

Do not treat zero Search results as proof that the company has no jobs.

**Exit:** mocked end-to-end tests discover and detail-fetch candidates without TinyAgent.

### Phase 2 — Jev + DeepSeek matching

**Title mode**
- Existing comma-separated keywords are OR alternatives against normalized titles.
- Apply explicit location/seniority constraints only when evidence is clear.
- Do not call Jev or DeepSeek.

**JD mode**
- Keep existing free-text desired_jd and structured preference fields; no profile-extraction LLM.
- Minimal Python hard guards: malformed data, unsafe URL, and clearly evidenced mismatch against explicit location/seniority constraints.
- Missing/ambiguous location or seniority is not an automatic rejection.
- Create one shared Jev state with the user profile and compact candidate records.
- Create one Choice question per candidate with outcomes strong, possible, not_relevant, insufficient_evidence. Each question must name and evaluate only its candidate.
- Start with 4–6 candidates per call. Pack by estimated context size as well as count. This is a tuning target, not an API question-count limit.
- Validate every answer, record resolved model, token usage, confidence, and probabilities.
- Route low-confidence or malformed/missing answers to needs_review.
- Python applies only hard constraints, validation, confidence handling, and persistence.

**Explanations**
- Send only strong/possible candidates to DeepSeek, in one request for the shortlisted subset.
- Return JSON: candidate ID, summary, matched skills/responsibilities, gaps, and evidence quotes.
- DeepSeek cannot change the Jev decision.
- Verify every quote against fetched JD text; discard unsupported quotes.
- If DeepSeek fails, retain the Jev decision and use a labelled fallback explanation.
- Do not call DeepSeek for not_relevant or insufficient_evidence.

**Cache**
Reuse results only when JD hash, exact profile hash, Jev model/rubric version, and DeepSeek model/prompt version match. Saving/applying/marking read must not trigger model calls.

**Exit:** mocked tests prove batched Jev decisions and DeepSeek explanations; DeepSeek failure does not discard decisions.

### Phase 3 — Agent fallback and run semantics

- Add blocked state to the existing sources table; no separate health service.
- Bulk Sync skips blocked sources.
- CAPTCHA, bot_blocked, login-required, and access-denied are blocked. Do not invoke Agent to bypass restrictions.
- Zero search results or zero links alone do not justify Agent. Use needs_agent only when interaction is genuinely indicated or the user explicitly requests it.
- Paid Agent fallback is off by default and requires explicit confirmation.
- One narrow Agent run/source/sync, only to reveal/extract first-page job detail links.
- Never automatically retry timed-out/disconnected Agent runs; retain remote ID.
- Read step count only from provider run metadata. Do not infer steps from SSE progress events. If unavailable, show not reported.
- If steps are known, calculate an explicitly labelled estimate using configurable step price (project assumption: USD 0.016/step); it is not an exact wallet debit.

Statuses:
- completed: configured scope finished; zero matches is valid;
- partial: some source/candidate work incomplete;
- needs_agent: interaction required but not yet approved/run;
- blocked: CAPTCHA/access restriction;
- failed: provider/application error;
- interrupted: process ended while work was pending.

**Exit:** VNG CAPTCHA is blocked and skipped on later bulk sync; timeout does not auto-retry.

### Phase 4 — Migrations, UI, and regression

- Additive SQLite migrations only.
- Update frontend API types with backend schemas.
- Show discovered, fetched, matched, rejected, failed, and Agent usage counts.
- Replace misleading progress copy such as “Stored validated records” with actual stage/result.
- Show match band and explanation on JD-mode cards.
- Preserve responsive layout, current controls, and polling/mutation protections.
- Update README, architecture, decisions, progress, demo notes, and visible branding only as needed.

**Exit:** Bosch/VNG/zero-result regressions pass; user state survives repeat sync; tests/build/browser smoke pass.

### Phase 5 — Optional live validation

Provide an explicit opt-in CLI or --confirm-live flag. Never spend real provider credits from pytest, startup, or Demo mode.

Small live checks, only when the user explicitly starts them:
- TinySearch Bosch AI Engineer Intern HCMC query.
- TinyFetch Bosch listing and REF299780Z detail URL.
- TinyFetch VNG listing to classify current access.
- One small Jev batch.
- One DeepSeek explanation batch.

A historical Bosch fixture must pass even if the live posting later expires. Report live availability separately from fixture correctness.

## 5. Minimal schema changes

Reuse existing tables; add only fields consumed by API/UI.

Suggested jobs fields:
- match_decision, match_confidence, match_details (validated JSON);
- explanation_status, discovery_method, last_run_id, description_hash.

Reuse existing match_reason and match_profile.

Suggested runs fields:
- search_requests, search_results, discovered_urls;
- fetch_requests, fetched_urls, failed_urls;
- matched_jobs, rejected_jobs, needs_review_jobs;
- jev_input_tokens, jev_output_tokens;
- deepseek_input_tokens, deepseek_output_tokens;
- agent_steps, agent_estimated_cost_usd;
- coverage.

Suggested sources fields:
- blocked, blocked_reason, blocked_at.

Do not add a candidate database or service. Persist the latest decision on the existing job record and associate it with the latest run. If a separate audit table seems necessary, justify it before adding it.

## 6. Acceptance criteria

1. Bosch fixture: REF299780Z is discovered from Search or listing links, detail-fetched, normalized, and matched for a compatible profile. Production code must not hardcode the URL.
2. VNG fixture: CAPTCHA/bot_blocked marks source blocked; no Agent starts automatically; later bulk sync skips it.
3. Zero results: completed + zero matches is valid; partial + zero matches is incomplete; blocked is access restriction.
4. Jev batch: one valid answer per requested candidate; unknown/missing IDs handled explicitly; context limits respected.
5. DeepSeek: one explanation request for strong/possible subset; it cannot override Jev; unsupported quotes removed.
6. Cache: unchanged inputs do not repeat model calls; changed profile/JD/model/prompt invalidates cache.
7. Saved/applied/read/first-seen state survives sync and profile changes.
8. No key in logs, API response, frontend, fixtures, or Git.
9. Automated tests use mocked HTTPX transports only.
10. python -m pytest -q, npm run build --prefix frontend, and git diff --check pass; browser smoke passes when Chromium is available.

## 7. Definition of done

A working V2 flow in Live mode and labelled Demo mode; safe additive migrations; Search/Fetch-first discovery; batched Jev decisions; batched DeepSeek explanations; opt-in TinyAgent fallback; correct run semantics; real usage telemetry; updated docs. Final handoff must distinguish mocked tests from live verification.



## Amendment — CV-aware matching and job freshness (approved 2026-11-29)

This amendment extends the approved V2 scope. If an earlier section conflicts with this amendment, this amendment takes precedence.

### A. Job freshness and posting-date semantics — P0

The current app has a posted_at field but also tracks first_seen / last_seen. These are different facts and must never be conflated.

- posted_at means the source-reported original posting date, not the first time TinyJobRadar discovered the URL.
- updated_at means a source-reported update/repost date only when the source explicitly provides it.
- first_seen and last_seen remain crawler observations.
- Never set a job's posting date from first_seen, last_seen, crawl time, TinySearch result time, HTTP Last-Modified, or the current date.
- Prefer source-grounded date fields in this order: ATS/API field or Schema.org datePosted; explicit visible posting date; other source metadata. Record provenance and confidence.
- Search snippets may be retained as low-confidence clues but must not independently make a job New.
- If no reliable date is available, preserve posted_at=null and display Date unavailable / Newly discovered separately. Do not guess a date.
- dateModified may populate updated_at only when it clearly describes the job posting, not a generic page/template timestamp.
- Keep the original date evidence/raw value and date source so parsing can be audited.
- Parse ISO dates and timezone offsets safely; do not shift date-only values into a different calendar day.

Freshness labels:
- New: verified source posting date within the last 7 days.
- Posted recently: verified date within the active recency filter.
- Recently updated: explicit source update date is recent; show original posted date separately.
- Stale: verified source posting date is older than 30 days.
- Newly discovered: first_seen is recent but posting date is unavailable. This is not a New badge.
- Date unavailable: neither a reliable posted nor updated date exists.

Search filter:
- Add Posted within: 24 hours, 3 days, 7 days, 14 days, 30 days, Any time.
- Default to 30 days and include unknown-date jobs in a separately labelled group/toggle by default so useful postings are not silently lost.
- Any time includes stale postings.
- Apply the filter using normalized source dates in the application, not an undocumented TinySearch freshness parameter.
- Sort by verified posted_at descending; unknown dates sort after dated jobs. A recent first_seen must not outrank a verified recent posting date.
- Show both posting date and first-discovered date in job details.
- Existing is_new must be redefined/deprecated so it can never mean "inserted into SQLite recently". Preserve first_seen and existing user state.

Additive fields (reuse posted_at):
- posted_at_source (e.g. schema_date_posted, ats_api, visible_text, unknown);
- posted_at_confidence (high, medium, low, unknown);
- posted_at_raw (source date string);
- updated_at and updated_at_source;
- optionally date_checked_at if it materially helps stale/expired detection.

Do not infer a job is still open from a recent update. Expiration/closed status is a separate source-grounded fact.

### B. CV upload and career profile — P0

Add a local-first CV profile feature:
- PDF upload initially; one active CV profile is enough for V2.
- Use local PDF text extraction (prefer the smallest maintained dependency, e.g. pypdf after checking current dependency constraints).
- Do not upload the PDF binary to Jev or DeepSeek. Only send extracted, user-approved text.
- Enforce file-size limits (initial target 10 MB), PDF signature/content validation, and safe random storage names.
- Store the original PDF and extracted text only under a private local data directory, never under public static assets.
- Add the private data directory to .gitignore. Do not commit the user's CV or extracted text.
- Detect scanned/image-only PDFs or near-empty extraction and explain that OCR is not supported in the first version; do not silently score an empty CV.
- Show extracted text/profile preview before first external use. Let the user edit the extracted text or relevant career evidence.
- Redact contact PII (email, phone, street address, personal links) from the provider context. Keep work evidence such as company names, role titles, dates, skills, projects, publications, and education.
- Explicitly disclose that the sanitized CV text will be sent to TypeSafe Jev for matching and to DeepSeek for explanations. Require user consent before first provider use.
- Provide replace and delete controls. Deleting/replacing the active CV removes its local file, extracted text, and CV-dependent cached decisions/explanations. Do not delete saved/applied/read job state.
- Keep career preferences (desired_jd, roles, location, seniority) separate from CV evidence. A CV is evidence of experience, not the user's complete career preference.
- Do not add a separate LLM profile-extraction call. Jev can interpret the shared CV text directly in its state.
- Add a profile fingerprint and CV content hash to decision cache keys. A changed CV invalidates CV-dependent decisions and explanations.
- If no CV is active/consented, retain the existing preference-only matching path.

The local file path supplied in the current user session may be used by a local coding agent for a manual extraction smoke test only if it can access that path. Never add that path or the PDF itself to the public repository, tests, screenshots, logs, or commits. The app must implement upload; it must not depend on a hardcoded machine path.

### C. Jev CV-aware fit scoring — P0

Use the Jev score primitive in addition to choice. The provider contract documents choice, score, and noul. Score uses an ordered 2–10 level rubric and returns a probability-weighted position, probabilities, and confidence.

For each candidate in JD mode, add:
- one choice question for strong, possible, not_relevant, insufficient_evidence;
- overall_fit Score;
- skill_evidence_fit Score;
- responsibility_fit Score;
- experience_fit Score;
- career_alignment_fit Score.

Use a consistent five-level ordered rubric for Score:
0 = no demonstrated fit / materially unrelated;
1 = limited overlap;
2 = partial fit with material gaps;
3 = strong fit with manageable gaps;
4 = exceptional direct fit with strong evidence.

Normalize the returned expected level to a 0–100 display score by mapping the 0–4 scale to 0–100 (multiply by 25 and round). Do not label this as a probability or hiring chance. Keep confidence separate.

The overall score is Jev's holistic judgment, not a Python weighted average of sub-scores. Sub-scores are diagnostic evidence. The Choice label remains the canonical categorical decision; the score is used to sort and explain candidates within a band. If Choice and score are materially inconsistent or confidence is low, route to needs_review rather than silently rewriting the label.

Jev state includes the sanitized, user-approved CV text once per request, the user's career preferences, and compact candidate/JD records. Each question must evaluate only its named candidate. Questions are parallel; do not make one question depend on another answer. Pack by actual request and per-question context limits; reduce candidates per batch if the CV/JD context is large. Cache on CV hash + profile hash + JD hash + model/rubric version.

If the active CV is absent, use the existing preference-only Jev flow and label the result accordingly.

### D. Better explanations — P0

DeepSeek is an evidence-based career analyst, not a generic praise generator. For Strong/Possible candidates, its batch request receives the sanitized CV evidence, the relevant JD, and Jev's categorical/score outputs.

Required explanation fields:
- verdict: concise, specific recommendation;
- why_it_fits: 2–4 evidence pairs, each containing a CV evidence excerpt, a JD requirement excerpt, and a short interpretation of the overlap;
- score_breakdown: explain Jev's dimensions; do not invent or recalculate scores;
- gaps_and_risks: separate not_demonstrated_in_cv, partial_evidence, explicit_requirement_gap, and unknown;
- role_reality: summarize actual day-to-day responsibilities from the JD, not generic company/role assumptions;
- career_relevance: explain fit with the user's stated direction, separately from qualification fit;
- application_strategy: which existing experience/projects/research to emphasize, relevant CV keywords, and useful interview-preparation topics;
- caveats: missing or ambiguous JD/CV evidence.

Every CV/JD quote must be an exact source substring after conservative whitespace normalization. Python validates candidate IDs and quote grounding; unsupported quotes are dropped. DeepSeek cannot change Jev's decision, fit score, or confidence. It must not invent experience, skills, seniority, eligibility, salary, or role responsibilities.

UI:
- Job card shows match band + Fit score /100 + a genuinely candidate-specific one-sentence verdict.
- Detail view expands evidence pairs, dimension breakdown, gaps, role reality, and application strategy.
- Avoid generic paragraphs and unsubstantiated skill keyword lists.
- If no CV is active, show a preference-based explanation, not a fake CV comparison.
- If DeepSeek fails, preserve Jev output and show a clearly labelled fallback; never fabricate the missing analysis.

### E. Updated acceptance criteria

11. A May posting first discovered in November is never labelled New; it shows the source posting age and a separate first-discovered date.
12. A recent first_seen value never substitutes for missing/old posted_at.
13. Date filters work for 24h/3d/7d/14d/30d/Any time; unknown-date handling is explicit and tested.
14. Search result snippets and HTTP Last-Modified cannot alone produce a verified New badge.
15. PDF upload, validation, local extraction, preview/edit, consent, replace, and delete work; image-only PDF produces a useful unsupported-OCR message.
16. The provider receives sanitized extracted CV text, never the PDF binary, original file path, email, phone, or address.
17. Jev returns one Choice and the five Score answers per candidate; normalized scores and confidence are stored separately and validated.
18. Choice remains the decision band; Score ranks candidates. Inconsistent/low-confidence outputs route to review.
19. DeepSeek explanations include grounded CV↔JD evidence pairs, gaps, role reality, career relevance, and application strategy.
20. Every displayed quote is validated against the original CV/JD text; deleting/replacing the CV invalidates dependent cache without deleting job interaction state.
