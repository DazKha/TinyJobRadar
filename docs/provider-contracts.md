# Provider contracts checked 2026-12-06

TinyJobRadar uses TinySearch and TinyFetch for public-web acquisition, Jev for the primary fit decision, and optional on-demand DeepSeek explanations. Search planning uses no LLM calls. Provider-side caching and local application caches are separate.

## TinyFish

- TinySearch uses `GET https://api.search.tinyfish.ai` with `X-API-Key`; each result is a URL/title/snippet lead. TinyJobRadar restricts results to the watched source domain and never uses snippets as a verified job record or posting date.
- TinyFetch uses `POST https://api.fetch.tinyfish.ai`. A request accepts up to 10 URLs and returns per-URL `results[]` and `errors[]`. The app uses Markdown for listing pages and HTML for individual postings; HTML preserves the structured markup needed for JSON-LD and microdata. It requests `links`, `iframe_links`, and response latency, and sets `ttl=0` for detail verification.
- TinyFetch documents `published_date` among **page-level metadata**, alongside `title`, `description`, `language`, and `author`. Its reference calls it “Publication date, if detectable” but does not define it as Schema.org `JobPosting.datePosted`. TinyJobRadar stores it separately and never promotes it to a vacancy date. Actual vacancy dates come from an associated `JobPosting.datePosted`, explicit visible posting labels, or reliable visible relative dates with the observation timestamp.
- TinyFetch returns the requested `url` separately from `final_url`, which may differ after redirects. It can return `bot_blocked`, `login_required`, `proxy_error`, and other per-URL errors while the batch itself succeeds. TinyJobRadar reports those states and does not retry around access restrictions.
- The current TinyFish pricing page lists TinySearch at $0/request and TinyFetch at $0/URL within published allowances (30 searches/minute, 500/hour; 150 URLs/minute, 1,000/day). TinyAgent is $0.016/step, with two concurrent runs on the standard account. The benchmark's local validation ledger also reserves against the highest displayed wallet rates ($0.005/search and $0.001/fetch) where those may be nonzero; these are conservative estimates, not an invoice.
- TinyAgent is an optional manual-refresh tool and is not used by scheduled acquisition. Standard TinyAgent accounts do not receive the beta-gated `agent_config.max_steps` parameter. TinyJobRadar omits it, starts the asynchronous `/v1/automation/run-async` endpoint, polls `/v1/runs/{run_id}`, and requests a supported 300-second duration plus a structured URL/title/company/location schema. Task cancellation calls `/cancel` if a run ID exists. The benchmark reserved 150 default steps plus one possible wrap-up step ($2.416); duration and cancellation are not guaranteed billing caps.
- The authorized benchmark ran TinyAgent once on FPT Software, with a two-listing-page/five-posting instruction. The run returned a public-access restriction after 40 steps ($0.64 at the documented rate) and 169.1 seconds; it produced no posting URLs and was not retried. No access restriction was bypassed.

Official references: [TinySearch API](https://docs.tinyfish.ai/tinysearch/api/search), [TinyFetch API reference](https://docs.tinyfish.ai/tinyfetch/reference), [TinyFish pricing](https://www.tinyfish.ai/pricing), [TinyAgent request controls](https://github.com/tinyfish-io/tinyfish-cookbook/blob/main/plugins/tinyfish/skills/agent/SKILL.md).

## TypeSafe Jev / System One

- `POST https://api.typesafe.ai/v1/systemone`, Bearer authentication, JSON body containing `model`, `state`, and named `questions`.
- The application sends one Choice decision and three Score questions: overall fit, career alignment, and qualification alignment. The Choice answer remains authoritative; scores are normalized to 0–100 for display.
- The application records provider token usage. Current published Jev pricing is $0.042 per million input tokens; output tokens are free. Jev does not offer trial credits, so live evaluation use is guarded by the cumulative budget.
- No reusable server-side response cache is assumed. TinyJobRadar reuses persistent assessments by the versioned evaluation fingerprint.

Official references: [System One API](https://docs.typesafe.ai/api/system-one), [Choice](https://docs.typesafe.ai/primitives/choice), [Score](https://docs.typesafe.ai/primitives/score), [Jev pricing](https://help.typesafe.ai/articles/5187202169-how-much-does-jev-cost).

## DeepSeek

- OpenAI-compatible Chat Completions endpoint: `POST https://api.deepseek.com/chat/completions`, model `deepseek-flash`, JSON output mode. The current documented model is DeepSeek-V4.1-Flash-1017; `deepseek-flash` is the API model name.
- Search planning does not call DeepSeek. When a user requests an explanation from a job drawer, Jev remains the fit decision and DeepSeek summarizes the verified JD/CV evidence; Python validates its claims before caching.
- Current peak cache-miss rates for `deepseek-flash` are $0.30 per million input tokens and $3.96 per million output tokens; off-peak rates are $0.15/M input and $1.98/M output. Peak cache-hit input is $0.006/M; peak output is $3.96/M. The local validation guard uses the peak cache-miss rates, re-prices historical token totals, and reserves against the authorized sprint ceiling.

Official references: [Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion), [JSON Output](https://api-docs.deepseek.com/guides/json_mode), [Models and Pricing](https://api-docs.deepseek.com/quick_start/pricing).
