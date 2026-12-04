# TinyJobRadar V3 decisions

## Keep V2 data and API surface

The existing SQLite jobs table remains the compatibility record for the current UI and API. V3 adds internal identities, aliases, observations, caches, queues, and sync summaries additively. Backfills preserve user interaction and first/last-seen fields. This avoids a one-shot replacement migration in a single-user app with useful local data.

## Favor conservative identity resolution

Known URLs and namespaced requisition IDs are the strongest signals. Exact matching also requires employer, title, location, employment type, and substantive JD text. Near-duplicate similarity creates a review hint only. A false merge can hide a distinct vacancy, so uncertain jobs remain separate.

## Do not equate discovery with publication

Source publication dates, system observation times, and content-change times are separate facts. ATS publication evidence outranks Schema.org datePosted, which outranks visible date labels. A weaker conflicting source does not overwrite stronger stored evidence. Only reliable newer publication evidence can mark a repost.

## Keep acquisition independent of matching

All selected sources are acquired before unique canonical jobs are matched. Verified jobs are stored first. Jev/DeepSeek failures affect matching completion, not whether valid acquisition data survives. DeepSeek remains downstream of Jev's shortlist.

## Use TinyFish for public-web breadth

TinySearch discovers URL leads and TinyFetch reads listings/details. Structured public ATS feeds remain useful optimizations for date and JD evidence. TinyAgent is a separate confirmed fallback and never bypasses restrictions. This balances coverage with the existing provider integrations and bounded request costs.

## Keep search planning bounded

DeepSeek proposes role terminology and diagnoses measured search-quality failures. It does not execute tools or return executable URLs/queries. Python rebuilds source/domain/location/seniority constraints and enforces at most one refinement round per sync. Normal refreshes reuse a cached plan and do not call the planner when coverage is satisfactory.

## Separate local and provider caches

The local content cache stores verified content, fingerprints, and timestamps. TinyFetch TTL controls provider-side cache freshness. The two are independent: a local cache hit can avoid a TinyFetch request, while an expired/changed local record requests a live detail fetch.

Successful Jev evaluations and validated DeepSeek explanations have separate content-addressable caches. Failed or fallback explanations are not cached as successful output.

## Keep scheduling local and opt-in

The scheduler runs in the FastAPI process and calls the same sync service as a manual refresh. This avoids introducing a distributed queue or cloud infrastructure into a local single-user app. The trade-off is explicit: no refresh occurs while the app or host is offline.

## Report what providers actually return

Run telemetry keeps request counts, elapsed time, token usage, cache reuse, and coverage. TinyFish responses do not provide wallet charge totals in the calls used by this app. TinyAgent cost is labeled as an estimate from provider-reported steps and the configured estimate factor. No V3 live cost or quality benchmark is claimed without a bounded authorized run and verified ground truth.

## Deliberately deferred

- Full service-per-concept extraction from app.py; identity and planner utilities are separated, while the local API, sync coordinator, and persistence remain together.
- Automatic closure based on repeated authoritative-listing absence; current closure relies on explicit posting evidence to avoid false closure during partial coverage.
- Hosted scheduling, authentication, multi-user support, auto-apply, embeddings, vector search, and unrestricted agents.
- Broad real-world recall claims without a manually verified source inventory.
