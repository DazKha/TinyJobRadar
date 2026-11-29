# MVP progress

- Audited V0.3, read its documentation, and ran the eight inherited tests. The archive had no Git history and no local credential file.
- Network diagnostics passed DNS and HTTPS. The authenticated smoke test completed and exposed the `run_id` and `result` mismatch. The integration now accepts both API shapes and validates structured output.
- Migrated all previous UI workflows to React, TypeScript, Vite, and Tailwind. FastAPI serves the production build.
- Ran live synchronization across Cloudflare, Mozilla, and Linear’s Ashby board twice. The same 60 canonical URLs persisted, with zero inserts on the second batch and saved, applied, and read flags retained.
- Ran the benchmark against the reviewed public-board snapshot and retained evidence in `docs/evaluation`.
- Added regression coverage for malformed events and mixed-success batches, loopback and origin checks, partial state updates, and unsafe URL forms. The full suite passed 18 tests.
- Verified the production interface in Chromium, including source add, pause, follow and individual sync, batch sync, search, save, apply, read, preferences, manual import, and responsive live screenshots.
- Started a live Mozilla sync from Chromium and verified progress, terminal status, a remote ID and zero new rows. A separate Mozilla run produced a stable $0.048 USD account wallet delta.
- Scheduled monitoring, authenticated sources, automatic LinkedIn collection and public hosting are outside the MVP.


## Approved V2 extension — not implemented yet (2026-11-29)

- Job freshness semantics: source posted_at is distinct from first_seen/last_seen; New requires a verified source posting date; recency filter defaults to 30 days.
- CV profile: one private local PDF, local text extraction, preview/edit, PII redaction, explicit consent, replace/delete.
- CV-aware Jev: one Choice plus five Score questions per candidate; Choice is canonical band, score is normalized fit signal, not hiring probability.
- DeepSeek explanation: evidence pairs linking CV excerpts to JD requirements, gaps, role reality, career relevance, and concrete application strategy.
- Specification: docs/CAREER_PROFILE_V2.md and amendments at end of PLAN_V2.md.
- These are approved requirements only. No app implementation or live provider verification has been performed for them yet.
