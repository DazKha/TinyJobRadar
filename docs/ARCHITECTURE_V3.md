# TinyJobRadar V3 architecture

## Product goal

V3 turns public job discovery into an incremental pipeline. Acquisition, canonical identity, source-date evidence, matching, and explanations have separate persistence and failure boundaries. An AI provider outage must not erase verified jobs.

## Data flow

~~~mermaid
flowchart TD
    P["Preferences + CV consent + watchlist"] --> SP["Cached search plan"]
    P --> A
    SP --> A["TinyFish-first acquisition"]
    A --> TS["TinySearch leads"]
    A --> TF["TinyFetch listings and JDs"]
    A --> ATS["Recognized public ATS feeds"]
    TS --> C["Candidate merge and priority"]
    TF --> C
    ATS --> C
    C --> Q["Persist deferred candidates"]
    C --> I["Novelty Engine"]
    I --> J["Canonical job IDs + URL aliases"]
    I --> D["Posting-date and lifecycle evidence"]
    J --> EC["Shared evaluation cache"]
    D --> EC
    EC -->|miss| JV["Jev Choice + five Scores"]
    EC -->|hit| S["Shortlist"]
    JV --> S
    S --> XC["Explanation cache"]
    XC -->|miss| DS["DeepSeek evidence explanation"]
    XC -->|hit| UI["Personalized inbox + sync history"]
    DS --> UI
    J --> UI
    D --> UI
~~~

## Runtime responsibilities

| Area | Current implementation |
|---|---|
| HTTP API, migrations, source orchestration, and job storage | app.py |
| URL, text, fingerprint, similarity, and candidate-priority utilities | jobradar/identity.py |
| Strict cached-plan and refinement schemas | jobradar/planner.py |
| Frontend and API contracts | frontend/src/main.tsx, frontend/src/api.ts, frontend/src/style.css |
| Provider and migration regression fixtures | tests/ |

The refactor is incremental. app.py remains the FastAPI entry point and contains orchestration and persistence. Pure identity and planner logic has been extracted so it can be tested without provider calls; V3 does not yet split every responsibility into a separate service module.

## Acquisition and budgets

- TinySearch finds candidate posting URLs, not authoritative records.
- TinyFetch reads watched listings, verifies individual job pages, and sends no more than ten URLs per request. Listing reads use a short provider cache tolerance; job detail reads request a live fetch. Provider TTL behavior is separate from local SQLite caching.
- Public SmartRecruiters, Dover, Greenhouse, Ashby, and Lever feeds remain structured-data paths where recognized. Their provider path is recorded separately from TinyFish acquisition.
- Each generic source begins with at most two domain-restricted queries. A single conditional, batched DeepSeek refinement call can add at most one query per eligible source. The source domain and user constraints are applied by Python.
- The default detail budget is 20 URLs per source and two source workers. Overflow is stored in discovery_queue, retried on later refreshes, and reported as incomplete.
- TinyAgent remains a separate, first-page listing-link fallback. It requires explicit user confirmation and never runs for blocked sources.

## Deterministic orchestration

Python owns URL validation, source ownership, parallelism, request budgets, query construction, candidate ordering, identity, cache keys, retry timing, and sync terminal states. Fetched pages, snippets, and model outputs are data. External page text is not passed to the search planner.

One sync first acquires results from all selected sources and persists them in source order. Canonical identities are then queried from the run observations and unique jobs are sent to matching once. Source errors remain isolated, and a Jev or DeepSeek failure leaves acquired jobs in SQLite.

## Persistence

SQLite changes are additive. Existing jobs rows remain the compatibility surface while V3 adds:

- job_identities for canonical internal IDs and namespaced requisition IDs;
- job_url_aliases for multiple posting URLs per identity;
- job_observations for source/run/date evidence over time;
- job_content_cache for normalized job text and verification;
- potential_duplicates for review-only similarity hints;
- evaluation_cache and explanation_cache independent of URL;
- discovery_queue for candidates deferred by a source budget;
- search_plans for versioned cached plans; and
- sync_batches for global delta and coverage summaries.

Backfills preserve saved, applied, unread, first-seen, and last-seen state. Historical identities are retained after expiry or source removal.

## Matching and explanation

Jev Choice remains canonical for Strong, Possible, Not relevant, Insufficient evidence, and Needs review. The five Jev Score dimensions are diagnostic signals and are not hiring probabilities. DeepSeek runs only for shortlisted Strong/Possible jobs with missing or invalid explanations. Quotes are checked against their original JD or consented sanitized CV text.

The Jev cache key includes normalized evaluation fields, canonical preferences, the consented CV fingerprint, Jev model, rubric, prompt, and policy versions. The explanation cache has a separate key containing the Jev output, validated JD/CV evidence, DeepSeek model, explanation prompt, and validator versions. Publication date, discovery time, URL, and user interaction state do not affect fit-cache identity.

## Scheduling and deployment

Daily refresh is opt-in and uses the manual sync service. The local scheduler supports IANA timezones and defaults to Asia/Ho_Chi_Minh. It prevents overlapping syncs and remembers the local date of the last scheduled start. It cannot run while the local process or host is offline.

This remains a single-user local process. Use one Uvicorn worker bound to loopback. A static frontend upload alone is not a deployment because the API, SQLite persistence, and provider secrets must remain server-side.
