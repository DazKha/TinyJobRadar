# TinyJobRadar V2 — Lean architecture

## Goal

Replace the current one-TinyAgent-run-per-source acquisition path with Search → Fetch → Match. Keep FastAPI, React/TypeScript, and SQLite. Use the smallest number of components that makes the flow reliable and explainable.

## System flow

~~~mermaid
flowchart TD
    U["User preferences + followed sources"] --> O["One source worker in app.py"]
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
    H -->|JD| J["Jev: one Choice + five Score questions per candidate, batched"]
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

DeepSeek receives only Jev strong/possible candidates, batched in one request. When CV consent is active, the shared profile contains sanitized extracted text (never the PDF or local path). It is asked for paired CV/JD evidence, gaps, score interpretation, role responsibilities, career relevance, and application strategy. Python validates quotes against source text and constructs displayed claims from Jev's band and validated evidence.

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
- A blocked listing page, or a detail batch where every URL is blocked, marks the source blocked. If a detail batch has both blocked and successful URLs, keep the successful records, mark coverage partial, and do not invoke Agent or mark the whole source blocked.
- CAPTCHA, login-required, bot_blocked, and access-denied never invoke Agent to bypass a restriction.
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

One sync function, existing SQLite, TinyFish Search/Fetch by default and approval-gated Agent fallback, Jev batches constrained by request context, and optional token-bounded DeepSeek explanation batches. No LangGraph, vector DB, embeddings, multi-agent orchestration, generic workflow engine, or separate source-health service.

## Implementation notes

This flow is implemented in the existing `app.py` orchestration and SQLite schema. Schema changes are additive. Default sync never calls TinyAgent; the Watchlist action requires explicit confirmation and its output is detail-fetched through TinyFetch before matching. Demo mode uses `MockProvider` and does not contact providers. Mocked regression and the limited live spot-check results are recorded in `docs/EVALUATION_V2.md` and `PROGRESS.md`; live model quality has not been benchmarked.

## Production hardening notes (2026-11-30)

Jev uses a canonical cache fingerprint built from normalized JD text, desired work, role/location/seniority alternatives, search mode, consented CV content hash, Jev model, rubric, review threshold, and Jev prompt version. The serializer is explicit and deterministic; it does not reuse the UI `search_profile()` serializer. DeepSeek has an independent explanation key containing the Jev decision key, JD/CV evidence hashes, DeepSeek model, prompt version, and validator version. A fallback never receives an explanation cache key, so the next sync retries DeepSeek without repeating Jev.

`jobs.explanation_cache_key` and `runs.interaction_urls` are additive SQLite migrations. Existing job rows and Saved/Applied/Unread state remain intact. Partial TinyFetch detail failures retain normalized successful jobs, record failed/interactive URLs, and produce partial coverage. All access restrictions remain terminal for the affected source/run; TinyAgent is never started by default.

DeepSeek receives consented sanitized CV text once per token-bounded batch in common profile state. Validated narratives must cite accepted source evidence IDs; exact CV/JD quotes are independently checked against the original sanitized CV and observed JD. Truncated responses are rejected. Jev Choice remains canonical.
