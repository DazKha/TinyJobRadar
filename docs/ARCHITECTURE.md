# Architecture

```mermaid
flowchart LR
    UI["React and TypeScript"] -->|"Same-origin API and progress polling"| API["FastAPI on loopback"]
    API --> SQLite["SQLite"]
    API --> Queue["One batch, two concurrent source workers"]
    Queue --> Demo["Local demo provider"]
    Queue --> Agent["TinyFish Web Agent"]
    Agent -->|"Read-only navigation"| Sites["Public career pages and ATS boards"]
    Agent -->|"SSE progress and results"| Queue
    Demo --> Queue
    Queue --> Validate["Validate records, canonicalize URLs"]
    Validate -->|"Upsert job and provenance"| SQLite
    Queue -->|"Run status, remote ID and elapsed time"| SQLite
```

A batch accepts up to five active sources. Workers share a two-slot semaphore and report failure per source. The provider sends a reusable goal and a structured-results schema. An individual malformed record is skipped and the run is marked partial. Blocked coverage or a malformed terminal result fails the source.

Jobs are keyed by canonical detail URL. The transaction acquires a write lock before counting inserts and maintains a separate job-to-source association. A repeat observation updates metadata and last-seen time. Saved, applied, read, and first-seen fields remain attached to the existing record. Partial state updates preserve other flags.

## Limits

- Coverage is bounded. A sync discovers up to 20 records per source and retains previously observed jobs. Closing or removing postings requires human verification.
- URL-based deduplication handles known tracking parameters and default ports. Different legitimate detail paths, ATS mirrors, and some query variations can still represent the same opening.
- Extracted content should be verified at the original listing. Listings and their access conditions change, and organization-specific fields such as work arrangement can be missing or inconsistently formatted.
- A source must be a public HTTP(S) hostname URL using a default port. The app sends source URLs to TinyFish, whose managed browser controls navigation and network resolution. URL syntax checks alone cannot establish that every hostname or redirect stays public.
- The 175-second remote duration and 240-second local deadline bound attempts. The app does not automatically retry a paid request. A disconnected remote run can outlive the local request, so use the stored run ID before resubmitting.
- Run history exposes latency and remote IDs. The SSE response provides no per-run charge. A separate wallet-delta experiment measures account-level movement only.
- This single-user app has no authentication or distributed scheduler. Bind to loopback and use one worker. LinkedIn automation and scheduled monitoring are outside the MVP.
