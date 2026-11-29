# Architecture

TinyJobRadar keeps the local FastAPI, React/TypeScript, and SQLite application. One sync worker per source owns discovery, matching, persistence, and run telemetry.

```mermaid
flowchart LR
    UI["React workspace"] --> API["FastAPI on loopback"]
    API --> DB["SQLite: sources, jobs, provenance, runs, settings"]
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

TinySearch results are URL leads. TinyFetch supplies observed page content, links, and per-URL errors. The app canonicalizes and deduplicates listing links and search results, preserves external ATS detail URLs, and fetches no more than 20 candidate URLs per source. A failed URL does not discard successful results in the same batch.

Title mode uses comma-separated title alternatives and minimal location/seniority hard guards. JD mode asks Jev one Choice question per candidate, packs candidates under conservative context limits, and routes low-confidence or invalid outputs to `needs_review`. DeepSeek sees only Jev Strong/Possible candidates. The stored explanation is checked against fetched text; unsupported quotes and unsupported skill/responsibility phrases are dropped. DeepSeek cannot change the Jev decision.

Sources, jobs, provenance, runs, and settings remain the persistence model. Schema changes are additive. Canonical detail URLs remain job identities; a repeat observation updates metadata without replacing saved, applied, read, or first-seen state. Match caching is keyed by the JD text, exact preference profile, Jev model/rubric, and DeepSeek model/prompt.

Bulk sync skips blocked sources. TinyAgent is available only through a separate explicitly confirmed action, asks for first-page listing links only, and stops at restrictions. A timeout keeps the remote ID and is not automatically retried. Agent steps and estimated cost are displayed only when step metadata is returned.

## Limits

- This app is single-user, uses one Uvicorn worker, and should bind to loopback.
- Search coverage is bounded; completed with zero matches is a valid result. Partial coverage and blocked access are separate statuses.
- Unknown facts remain unknown. Current location and seniority guards only reject clear mismatches; they are not a complete geographic or eligibility classifier.
- Public career pages can change, redirect, throttle, or block requests. A provider permission error is not automatically classified as a source CAPTCHA.
- Historical V1 benchmarks and live-sync records do not establish V2 provider quality. Automated verification uses mocked provider transports; live extraction has not been run as part of this implementation.
- LinkedIn automation, scheduled monitoring, embeddings, vector search, and public hosting remain outside this local MVP.
