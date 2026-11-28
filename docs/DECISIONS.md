# Technical decisions

| Decision | Rationale and trade-off |
| --- | --- |
| Keep FastAPI and SQLite | The existing API and state model supported the product workflows. SQLite supports a local, single-user workload and retains data without another service. |
| Use TinyFish SSE with a structured output schema | A single goal and schema cover public career pages and recruitment boards. Live validation confirmed `run_id` and `result`. The parser also accepts the older field names. |
| Use the lite browser profile and bounded runs | Read-only public acquisition works without login, anti-detection settings, or saved browser profiles. A remote limit and a local deadline bound work. A user can inspect a run before deciding whether to pay for another attempt. |
| Keep extraction rules out of the primary provider | New supported sources are database records. Site selectors and search queries live only in benchmark tools. |
| Preserve canonical URLs and provenance | The same URL can recur across syncs or sources. Linking records to sources retains history and preserves saved, applied, and unread state on updates. |
| Serve a Vite build from FastAPI | One production origin simplifies setup. React and TypeScript manage state and data contracts, while Tailwind supports layouts and utility styles. |
| Compare against a bounded, observed public-board snapshot | Search, HTTP, Chromium, and TinyFish receive the same first-page target and URL cap. A deterministic browser is competitive on known sites and requires per-site mapping. |

Official references used for the integration are the [SSE REST contract](https://docs.tinyfish.ai/api-reference/automation/run-browser-automation-with-sse-streaming), [authentication guide](https://docs.tinyfish.ai/authentication), [structured output reference](https://docs.tinyfish.ai/tinyagent/api/agent/structured-output), and [wallet reference](https://docs.tinyfish.ai/wallet).
