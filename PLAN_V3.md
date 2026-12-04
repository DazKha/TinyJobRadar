# TinyJobRadar V3 — Incremental Radar Plan

**Branch:** `implementation/v3-incremental-radar` from `implementation/v2-lean` (`324bcba`).

**Goal:** Make refreshes reliable and incremental by collecting public leads globally, reconciling durable job identities before AI, and reusing verified content and evaluations.

## Provider contract snapshot (verified 2026-12-04)

- TinySearch remains the default discovery API. The official docs currently list 30 requests/minute and up to 12,000 free requests/day on Hobby; higher-tier billing differs. [TinySearch reference](https://docs.tinyfish.ai/tinysearch/reference)
- TinyFetch accepts at most 10 URLs per request. Its `ttl` is a provider-cache freshness tolerance; omitted accepts any cached entry, `0` requests a live fetch, and a positive value bounds acceptable cache age. ETag and Last-Modified validators are stateless pass-throughs. Current personal defaults are 150 URLs/minute and 1,000 successfully fetched URLs/day. [TinyFetch reference](https://docs.tinyfish.ai/tinyfetch/reference)
- TinyAgent remains an explicit, user-approved fallback. The official pricing page lists $0.016/step; only provider-reported steps may feed cost estimates. [TinyAgent reference](https://docs.tinyfish.ai/agent/api/agent) · [Pricing](https://tinyfish.ai/pricing)
- Jev remains the canonical matching decision engine. Pin `jev-1.14.0`; its current default context is 64k tokens/request and 32k/question, at $0.042 per million input tokens with output currently free. [Models and limits](https://docs.typesafe.ai/models) · [Pricing](https://help.typesafe.ai/articles/5187202169-how-much-does-jev-cost)
- DeepSeek remains the explanation and bounded planning model. `deepseek-flash` currently resolves to DeepSeek-V4.1-Flash-1017; pricing varies by cache hit and peak period. Provider prompt caching is best-effort, so it does not replace local content-addressable caches. [Models and pricing](https://api-docs.deepseek.com/quick_start/pricing/) · [JSON output](https://api-docs.deepseek.com/guides/json_mode/) · [Context caching](https://api-docs.deepseek.com/guides/kv_cache/)

Provider prices, quotas, aliases, and contracts can change. Keep request budgets configurable, preserve raw reported usage, and label estimates separately from actual charges.

## Implementation phases

### P0 — Identity, global collection, and reliable deltas

1. Add idempotent SQLite migrations for canonical job IDs, URL aliases, source observations, external IDs, lifecycle/date evidence, deferred candidates, shared evaluations, explanations, and sync diagnostics. Backfill every V2 job/provenance row without changing saved, applied, unread, first-seen, or last-seen state.
2. Split acquisition from matching. Run eligible sources concurrently, retain each source's coverage and errors, merge globally, prioritize unseen/unresolved candidates, and persist overflow for later refreshes. Keep existing public ATS feeds and TinyFish Search/Fetch; blocked sources remain terminal and never fall through to TinyAgent.
3. Resolve identity by canonical URL, namespaced external ID, exact corroborating fields/content, then conservative near-duplicate candidates. Record ambiguous pairs without merging; keep expired identities in history.
4. Reconcile posting evidence and lifecycle independently from discovery time. Reuse source publication dates only; record verification/content-change times; do not close jobs on partial coverage or absence from search.
5. Introduce shared Jev and explanation caches keyed by complete effective inputs. Persist acquired jobs if matching fails; group unique cache misses before provider calls.

### P1 — Incremental acquisition and bounded search planning

1. Add versioned content normalization, source validators, revalidation windows, and TinyFetch TTL controls. Re-fetch unknown, changed, failed-when-retryable, or due content; otherwise reuse verified local content.
2. Add a schema-validated, cached DeepSeek search plan keyed by preferences, source configuration, model, and prompt version. Use deterministic query templates when unavailable. Never send CV data to planning.
3. Search with up to two initial queries/source; permit one conditional refinement query and one batched refinement call per sync only when deterministic diagnostics show poor discovery quality. Zero new jobs alone does not trigger refinement.
4. Keep TinyAgent separately confirmed and bounded. Expose source/provider, candidate, cache, latency, token, coverage, and cost-estimate telemetry.

### P2 — Scheduling, product flows, and evaluation

1. Add opt-in daily scheduling through the same sync service as manual refresh, initially in `Asia/Ho_Chi_Minh`; make offline/local-host limitations explicit and prevent overlaps.
2. Update Discover, Watchlist, Preferences, and Sync History for delta categories, source health, unknown dates, fit versus qualification gaps, cache reuse, and partial coverage.
3. Add deterministic identity, freshness, incremental, search-plan, matching-cache, and provider-failure fixtures. Build bounded discovery/deduplication/matching/explanation evaluation reports; never present incomplete ground truth as measured recall.
4. Update V3 architecture, novelty, planner, decisions, evaluation, README, progress, demo instructions, and real application screenshots.

## Migration and compatibility

Use additive, idempotent SQLite migrations. Keep the existing URL-keyed job table as the compatibility record while adding a stable internal job ID and URL-alias/observation tables. Backfill existing URLs one-to-one, then attach aliases only after conservative identity evidence. On merges, retain the union of saved/applied/read state, earliest first-seen, latest last-seen, provenance, and all URL aliases. Resolve state mutations by any known alias. Do not delete historical identities when a posting closes or a source is removed.

Keep existing environment variable names and API routes where practical. Keep provider calls mocked in automated tests; Demo remains provider-free. No CV path or content enters plans, fixtures, logs, or Git. Do not run paid live validation without explicit authorization.

## Risks and controls

- **False merges:** require namespaced requisition evidence or corroborating employer/title/location/content; near matches remain suggestions until supported.
- **Migration loss:** preserve the V2 table and use transactional backfills with repeat-run tests for interaction state and provenance.
- **Candidate starvation:** queue overflow durably, order unseen candidates ahead of known records, and report partial coverage while work remains.
- **Provider uncertainty/cost:** enforce request, duration, and retry budgets; never replay uncertain paid calls automatically; distinguish reported costs from estimates.
- **Semantic drift:** version normalization, planner, Jev rubric, and DeepSeek validator inputs in cache keys.
- **Partial source coverage:** isolate source failures and never infer closure or “no jobs” from a blocked or incomplete run.

## Acceptance criteria

- A repeat sync with unchanged sources is idempotent and reuses verified content and completed AI evaluations.
- Cross-source and historical identities are reconciled before Jev; distinct requisition IDs and ambiguous near matches are not merged automatically.
- Candidate caps preserve overflow for later runs and show incomplete coverage.
- Missing or conflicting posting-date evidence stays unknown or conservatively retains trusted history; first-seen never becomes posted-at.
- Preference/CV/content/model/prompt changes invalidate only dependent caches; DeepSeek failure does not repeat Jev.
- Acquired records survive provider failures, partial source failures do not discard other results, and saved/applied/read state survives migration and merges.
- Search plans are cached; refinement is schema-checked and bounded; TinyAgent remains off by default and approval-gated.
- Demo makes no provider calls; automated HTTPX tests make no live calls.
- Backend tests, frontend build, isolated Demo browser smoke, and `git diff --check` pass. Live extraction/quality claims are reported only when separately authorized and measured.
