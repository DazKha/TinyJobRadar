# TinyJobRadar V2 — Lean architecture

## Goal

Replace the current one-TinyAgent-run-per-source acquisition path with Search → Fetch → Match. Keep FastAPI, React/TypeScript, and SQLite. Use the smallest number of components that makes the flow reliable and explainable.

## System flow

~~~mermaid
flowchart TD
    U["User preferences + followed sources"] --> O["One async sync_source()"]
    O --> TF["TinyFetch career/listing URL"]
    O --> TS["TinySearch: company + role + location"]
    TF --> L["Listing links + iframe links"]
    TS --> S["Search result URLs"]
    L --> C["Merge, canonicalize, deduplicate, cap candidates"]
    S --> C
    C --> FD["TinyFetch job details (batches ≤ 10 URLs)"]
    FD --> N["Normalize job fields + preserve raw JD text"]
    N --> H{"Search mode"}
    H -->|Title| R["Python title alternatives + minimal hard guards"]
    H -->|JD| J["Jev: one Choice question per candidate, batched"]
    J --> P["Python confidence / hard-constraint policy"]
    R --> DB["SQLite jobs + provenance + runs"]
    P --> D{"Decision"}
    D -->|Strong / Possible| DS["DeepSeek batch explanation"]
    D -->|Not relevant / insufficient evidence| DB
    DS --> DB
    O -.->|User-approved interactive fallback only| A["TinyAgent: extract listing links only"]
    A --> C
    DB --> UI["React Discover + Sync History"]
~~~

## 1. Acquisition

For each active, unblocked source:

1. TinyFetch the known source URL with Markdown and link extraction enabled.
2. TinySearch one concise query built from source/company, role keywords or a short JD phrase, and location.
3. Run listing Fetch and Search concurrently when practical.
4. Merge Search URLs, listing links, and iframe links.
5. Canonicalize/deduplicate with the existing helper.
6. Ignore obvious navigation links, but keep legitimate external ATS detail domains.
7. Cap at 20 candidate URLs/source.
8. Fetch detail URLs in batches of at most 10.
9. Preserve per-URL success and errors independently.
10. Normalize known fields from page metadata and Markdown. Unknown facts remain null.

Search results are URL leads, not verified job records. Zero Search results do not prove there are no openings. No separate HTML crawler, ATS selector registry, or extraction LLM is required.

## 2. Matching

### Title mode

- Existing comma-separated keywords are OR alternatives against normalized titles.
- Explicit location/seniority constraints remain AND constraints across fields.
- Do not call Jev or DeepSeek.

### JD mode

Keep the user's existing free-text desired_jd as preference context. Do not add profile extraction.

Minimal Python guards:
- malformed candidate records and unsafe URLs;
- clearly evidenced mismatch against explicit location/seniority constraints;
- unknown/ambiguous location or seniority remains unknown, not rejected;
- preserve Vietnam location semantics in AGENTS.md.

For remaining candidates:
- one shared Jev state contains the user profile and compact candidate records;
- one Choice question per candidate, keyed by stable candidate ID;
- each question evaluates only its named candidate;
- outcomes: strong, possible, not_relevant, insufficient_evidence;
- the rubric covers responsibilities, required/preferred skills, role alignment, experience, and evidence sufficiency;
- start with 4–6 candidates/request and pack by context budget;
- Python validates the answer, enforces hard constraints, handles confidence, and persists the final decision.

Do not build separate weighted score dimensions or a second semantic engine in Python.

### Explanation

DeepSeek receives only Jev strong/possible candidates, batched in one request. It returns summary, matched skills/responsibilities, gaps, and short JD evidence quotes.

DeepSeek cannot change the Jev label. Python validates candidate IDs, schema, field bounds, and quote grounding against the fetched JD. Unsupported quotes are dropped. On DeepSeek failure, retain the decision and use a labelled fallback explanation.

## 3. Cache

Reuse results only when JD hash, exact profile hash, Jev resolved model/rubric version, and DeepSeek model/prompt version match. Save/apply/read actions must not trigger model calls.

## 4. TinyAgent fallback

TinyAgent is not in the default path.

- A zero-result Search or successful Fetch with zero links is not enough reason to start Agent.
- Set needs_agent only when interaction is genuinely indicated or the user explicitly requests an interactive attempt.
- Require explicit confirmation before the paid run.
- One run/source/sync, limited to revealing/extracting first-page job detail links.
- Do not ask Agent to search multiple keywords, read detail pages, evaluate relevance, or paginate indefinitely.
- CAPTCHA, login-required, bot_blocked, and access-denied are blocked; do not invoke Agent to bypass them.
- Do not automatically retry timed-out/disconnected runs; retain remote ID.
- Persist a step count only if provider run metadata reports it. Do not count SSE progress events as steps. If absent, show not reported.

## 5. Persistence — reuse SQLite

Keep sources, jobs, provenance, runs, and settings. Use additive migrations only.

Suggested jobs additions: match_decision, match_confidence, match_details JSON, explanation_status, discovery_method, description_hash, last_run_id. Reuse match_reason and match_profile.

Suggested runs telemetry: Search requests/results/discovered URLs; Fetch requests/successes/failures; matched/rejected/needs-review counts; Jev and DeepSeek token usage; Agent steps/estimated cost when available; coverage.

Suggested sources additions: blocked, blocked_reason, blocked_at.

Do not create a candidate database or service. Persist the latest decision on the existing job record. If a separate audit table appears necessary, justify it before adding it.

## 6. Run semantics

| Status | Meaning |
|---|---|
| completed | Configured discovery scope finished; zero matches is valid |
| partial | Some URLs or source work could not be completed |
| needs_agent | Interaction is required but not approved/run |
| blocked | CAPTCHA/access denied/login required/provider bot_blocked |
| failed | Provider/application error |
| interrupted | Process ended while work was pending |

Keep status separate from counts. completed + matched_jobs=0 is valid. partial + matched_jobs=0 is not evidence that the source has no relevant jobs.

## 7. Keep it intentionally small

One sync function, existing SQLite, three TinyFish products, one Jev batch call, one optional DeepSeek explanation call. No LangGraph, vector DB, embeddings, multi-agent orchestration, generic workflow engine, or separate source-health service.



## Amendment — freshness and CV-aware matching

### Job date model

The existing jobs table already has posted_at, first_seen, and last_seen. Preserve their separate meanings:
- posted_at = source-reported posting date;
- updated_at = source-reported job update/repost date;
- first_seen / last_seen = crawler observations only.

Add date provenance fields (posted_at_source, posted_at_confidence, posted_at_raw, updated_at_source). Prefer ATS/API and Schema.org datePosted, then explicit visible page text. Do not use crawler timestamps, HTTP Last-Modified, search result timestamps, or current time as posting dates. Unknown stays null.

Freshness labels are derived:
- New only when a reliable source date is within 7 days;
- Newly discovered only when first_seen is recent but posted_at is unknown;
- Stale when a reliable posting date is older than 30 days;
- Recently updated only from explicit job-specific source metadata.
Never equate Newly discovered with New.

Add a Posted within filter (24h, 3d, 7d, 14d, 30d, Any time). Default 30 days; include unknown-date jobs separately by default. Apply the filter after normalization in the app; do not assume TinySearch has an undocumented freshness parameter.

### CV upload flow

1. User uploads a PDF to a local-only FastAPI endpoint.
2. Validate PDF signature, content type, and a 10 MB initial size cap.
3. Extract selectable text locally with a lightweight PDF parser; scanned/image-only PDFs are unsupported in this release and must show a clear message.
4. Store the PDF and extracted text in a private ignored data directory using a random storage name. Never place the file in static assets.
5. Redact contact PII from provider context and show a preview/edit step.
6. Require explicit consent before sending sanitized text to Jev and DeepSeek.
7. Keep career preferences separate from CV evidence.
8. Replace/delete removes local CV material and invalidates CV-dependent cache only; preserve job interaction state.

The PDF binary and machine path are never sent to providers. Only user-approved, sanitized extracted text is sent. No extra LLM call is needed to summarize the CV: the CV text is included once in the shared Jev state for each batch.

### Jev decision and score questions

For every candidate in JD mode, submit parallel Jev questions:
- one Choice for Strong / Possible / Not Relevant / Insufficient Evidence;
- five Score questions: overall fit, skill evidence, responsibility alignment, experience fit, career alignment.

Each Score uses the same five ordered levels (0–4). Normalize the expected level to a display score from 0–100 by multiplying by 25. Keep confidence separate. The overall score is Jev's holistic judgment; never calculate it as a Python weighted average. Choice remains the categorical decision and Score ranks candidates within the decision band. Route low-confidence or materially inconsistent outputs to needs_review.

CV text, preferences, and candidate records are shared in state. Each question explicitly evaluates only its named candidate. Pack by context budget and reduce batch size when the CV/JDs are large.

### Explanation

DeepSeek receives the sanitized CV text, shortlisted JDs, and Jev outputs. Return candidate-specific, structured evidence:
- verdict;
- 2–4 CV evidence ↔ JD requirement pairs;
- score dimension interpretation;
- gaps with evidence status (not demonstrated, partial, explicit gap, unknown);
- actual role responsibilities extracted from JD;
- career relevance;
- concrete CV/application strategy;
- caveats.

Validate all quotes against source text. DeepSeek may explain but cannot alter Jev decisions/scores. Never infer a missing CV skill is definitely absent or invent experience. Display a concise verdict on cards and detailed evidence in the job view.
