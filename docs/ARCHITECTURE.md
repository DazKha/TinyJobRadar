# Architecture

TinyJobRadar keeps the local FastAPI, React/TypeScript, and SQLite application. One sync worker per source owns discovery, matching, persistence, and run telemetry.

```mermaid
flowchart LR
    UI["React workspace"] --> API["FastAPI on loopback"]
    API --> DB["SQLite: sources, jobs, provenance, runs, settings"]
    API --> ATS["Recognized public ATS feeds: SmartRecruiters / Dover / Greenhouse / Ashby / Lever"]
    ATS --> M
    API --> TF["TinyFetch: source listing"]
    API --> TS["TinySearch: Vietnam job URL leads"]
    TF --> C["Canonicalize, merge, cap at 20"]
    TS --> C
    C --> DF["TinyFetch details in batches ≤ 10"]
    DF --> M{"Search mode"}
    M -->|Title| P["Python title alternatives + clear hard guards"]
    M -->|JD| J["Batched Jev Choice decisions"]
    J --> D["DeepSeek explanations for Strong/Possible"]
    P --> DB
    D --> DB
    API -. "separate user confirmation" .-> A["TinyAgent first-page link fallback"]
    A --> DF
```

Recognized ATS feeds supply structured posting URLs and JD text. SmartRecruiters, Dover, Greenhouse, and Ashby also supply source publication dates. Lever's feed supplies JD text and URLs, while the app reads `datePosted` from each candidate's JobPosting schema; its undocumented `createdAt` is only a candidate ordering hint. Lever reads at most 20 candidate details per sync and reports partial coverage when capped. TinySearch results remain URL leads for other sites. TinyFetch supplies observed page content, links, and per-URL errors. When TinyFetch omits a source date, the generic path makes one bounded read-only HTML request per verified detail URL to check JobPosting schema; an absent date remains unknown. For transient TinyFetch proxy/read errors, a bounded public HTTP fallback extracts visible text and links from the same URL. CAPTCHA, login, bot-blocked, and access-denied errors do not use that fallback. The app scopes search hits to the selected host and, for shared boards including Lever, to the selected tenant; it deduplicates source-linked postings and fetches no more than 20 candidate URLs per generic source. Navigation pages and unreadable JD details are not stored. A failed URL does not discard successful results in the same batch.

Title mode uses comma-separated title alternatives and minimal location/seniority hard guards. JD mode asks Jev one Choice question per candidate, packs candidates under conservative context limits, and routes low-confidence or invalid outputs to `needs_review`. DeepSeek sees only Jev Strong/Possible candidates. The stored explanation is checked against fetched text; unsupported quotes and unsupported skill/responsibility phrases are dropped. DeepSeek cannot change the Jev decision.

Sources, jobs, provenance, runs, and settings remain the persistence model. Schema changes are additive. Canonical detail URLs remain job identities; a repeat observation updates metadata without replacing saved, applied, read, or first-seen state. Match caching is keyed by the JD text, exact preference profile, Jev model/rubric, and DeepSeek model/prompt.

Bulk sync skips blocked sources. TinyAgent is available only through a separate explicitly confirmed action, asks for first-page listing links only, and stops at restrictions. A timeout keeps the remote ID and is not automatically retried. Agent steps and estimated cost are displayed only when step metadata is returned.

## Limits

- This app is single-user, uses one Uvicorn worker, and should bind to loopback.
- Search coverage is bounded; completed with zero matches is a valid result. Partial coverage and blocked access are separate statuses.
- Unknown facts remain unknown. Current location and seniority guards only reject clear mismatches; they are not a complete geographic or eligibility classifier.
- Public career pages can change, redirect, throttle, or block requests. A provider permission error is not automatically classified as a source CAPTCHA.
- Automated verification uses mocked provider transports. Live checks are recorded in `docs/superpowers/plans/2026-12-02-live-mvp.md`; Bosch, Dover, Greenhouse, Ashby, and Lever produced verified details. VNG still reports partial coverage, although the public HTML fallback recovered one source-owned JD with an unknown posting date.
- LinkedIn automation, scheduled monitoring, embeddings, vector search, and public hosting remain outside this local MVP.
