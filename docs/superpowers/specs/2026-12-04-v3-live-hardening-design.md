# V3 live validation and hardening design

## Goal and constraints

Measure whether the current V3 sync pipeline finds valid, relevant, recent jobs and reuses verified work. Keep the run isolated from the user's local database, preferences, and CV. Use the existing TinyFish, Jev, and DeepSeek providers with a synthetic career profile and the cumulative request limits in the task brief. Do not start TinyAgent.

## Reliability changes

- A posting URL alias or matching namespaced requisition ID can establish a vacancy identity. Matching employer, title, location, employment type, and JD content alone only creates a potential-duplicate record. The existing content/profile/model keyed Jev and DeepSeek caches continue to share evaluation work across separate vacancy records.
- Candidate order keeps the current priority bands, then favors reliable recent posting dates and the oldest persisted deferred candidate. URL is only the final deterministic tie-breaker.
- Detail revalidation remains local-first, with configurable base and high-value windows for recent, saved, and applied jobs. Due remote detail fetches request fresh content with TinyFetch `ttl=0`.
- Search plans invalidate only when an input used by their prompt changes. TinySearch pagination is bounded and controlled by configuration; acquisition overflow remains durably queued.
- Direct HTTP fallback accepts only public HTTP(S) destinations, rejects private or special-use DNS answers, and does not follow redirects. Provider-side private-address rejection remains in force for TinyFetch.

## Experiment design

Use an isolated live SQLite database seeded only with selected source configuration and a synthetic profile. Build a manually checked, explicitly bounded inventory from the original public pages. Experiment A uses the actual sync endpoint; Experiment B immediately repeats it in the same isolated database. For Experiment C, run static, cached-plan-only, and adaptive query generation against the same source/profile scope with independent discovery histories, while reusing already verified detail text where available. Evaluate a combined unique sample once through the shared Jev cache. Experiment D reviews the bounded Jev/DeepSeek sample. Experiment E and replay fixtures cover preference invalidation, historical rediscovery, reposts, and materially changed content.

## Evidence and acceptance

Persist source-level observations, request/token counters, timestamps, coverage, precision/recall within the bounded inventory, dates, cache hits, latency, and errors. Label live provider results separately from deterministic replay. Do not infer complete source recall from search counts or claim representative recommendation accuracy from a small sample. Stop before any cumulative provider limit, access restriction, or material cost surprise.
