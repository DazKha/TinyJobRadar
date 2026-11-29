# Two-minute demo

1. **Show Discovery.** In Demo mode, point out the simulated labels and show how the feed filters collected jobs locally. The Discover filter does not start a sync.
2. **Show the live pipeline shape.** Explain that a live sync uses TinySearch and TinyFetch first. Results are bounded and detail pages are fetched in small batches. Zero Search results alone do not establish that a source has no openings.
3. **Show matching.** In title mode, comma-separated titles are alternatives. In JD mode, Jev decides each candidate in a batch, then DeepSeek explains only Strong/Possible results with fetched JD evidence. The match band is not a probability of accuracy.
4. **Show source/run status.** Sync History reports discovery/fetch/match counts, coverage, and available token usage. A blocked source is skipped by bulk sync and can be retried individually.
5. **Show the user workflow.** Save a role, mark it applied, and use Manual import. These actions do not trigger provider requests.
6. **Explain the fallback.** TinyAgent is outside default sync. The Watchlist action asks for a separate confirmation, only reveals first-page job links, and stops at access restrictions. The fallback may use TinyFish credits.

Use Demo mode for offline presentations. Its roles and explanations are simulated, not verified jobs or model judgments. No V2 live provider run is part of the automated test suite.

## Suggested CV bullets

- Built a local-first job discovery app with React, TypeScript, FastAPI, SQLite, and TinyFish Search/Fetch, retaining canonical job identity and user state across syncs.
- Added context-sized Jev Choice batches, evidence-checked DeepSeek explanations, explicit TinyAgent fallback, and per-run provider usage telemetry.
- Verified acquisition, decision policy, migrations, blocking, caching, and fallback flows with mocked HTTPX provider transports; no live provider credits were used for automated tests.
