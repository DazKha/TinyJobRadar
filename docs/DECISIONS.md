# Technical decisions

The decisions below record the original V1 implementation choices. V2 supersedes the default acquisition and JD-matching path as summarized here.

| Decision | Rationale and trade-off |
| --- | --- |
| Keep FastAPI and SQLite | The existing API and state model supported the product workflows. SQLite supports a local, single-user workload and retains data without another service. |
| Use TinyFish SSE with a structured output schema | A single goal and schema cover public career pages and recruitment boards. Live validation confirmed `run_id` and `result`. The parser also accepts the older field names. |
| Use the lite browser profile and bounded runs | Read-only public acquisition works without login, anti-detection settings, or saved browser profiles. A remote limit and a local deadline bound work. A user can inspect a run before deciding whether to pay for another attempt. |
| Keep extraction rules out of the primary provider | New supported sources are database records. Site selectors and search queries live only in benchmark tools. |
| Preserve canonical URLs and provenance | The same URL can recur across syncs or sources. Linking records to sources retains history and preserves saved, applied, and unread state on updates. |
| Serve a Vite build from FastAPI | One production origin simplifies setup. React and TypeScript manage state and data contracts, while Tailwind supports layouts and utility styles. |
| Compare against a bounded, observed public-board snapshot | Search, HTTP, Chromium, and TinyFish receive the same first-page target and URL cap. A deterministic browser is competitive on known sites and requires per-site mapping. |

Official references used for the original integration are the [SSE REST contract](https://docs.tinyfish.ai/api-reference/automation/run-browser-automation-with-sse-streaming), [authentication guide](https://docs.tinyfish.ai/authentication), [structured output reference](https://docs.tinyfish.ai/tinyagent/api/agent/structured-output), and [wallet reference](https://docs.tinyfish.ai/wallet).

## V2 decisions

| Decision | Current behavior |
| --- | --- |
| Default discovery | One TinySearch query and TinyFetch of the known listing URL run concurrently. Search URLs and listing/iframe links are merged, canonicalized, capped at 20, then detail-fetched in requests of at most 10 URLs. |
| JD decisions | Jev System One receives one candidate-specific Choice question per candidate. Batches start at six candidates and also respect conservative serialized context estimates. Invalid, missing, and low-confidence answers become `needs_review`. |
| Explanations | One DeepSeek JSON request handles the Strong/Possible subset. It cannot alter Jev's decision; unsupported JD quotes are removed. A failure keeps the decision and stores a labelled fallback explanation. |
| Cache | The existing jobs rows retain the latest decision and explanation. Reuse requires a matching JD hash, exact profile, model, rubric, and prompt version. |
| Source restrictions | A blocked listing page or a detail batch with no successful pages persists a blocked source state. Mixed successful and blocked detail results keep successful records and report partial coverage; bulk sync skips only sources marked blocked. No restriction triggers Agent. |
| Agent fallback | A separate UI action and confirmation starts a narrow first-page listing-link task. It never follows access restrictions. Timeout/disconnect has no automatic retry. |
| Usage | Runs store Search/Fetch counts, model token usage, match counts, coverage, and Agent steps only when reported. Cost is an estimate derived only from reported steps. |
| Verification | V2 tests use mocked HTTPX transports. They establish request shaping and local policy, not current live source availability or model quality. |
