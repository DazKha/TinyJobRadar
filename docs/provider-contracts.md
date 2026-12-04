# Provider contracts checked 2026-12-04

Contracts below were checked against official provider documentation before client implementation. Provider-side caching and local application caching are separate; TinyJobRadar persists its own verified content and evaluation caches.

## TinyFish

- TinySearch: `GET https://api.search.tinyfish.ai`, `X-API-Key` header, `query` plus optional location/language/domain filters. Result items contain `title`, `snippet`, and `url`; snippets are discovery leads only. Official docs list 30 requests/minute on Hobby, 12,000 free requests/day, and Builder usage at $0.75 per 1,000 successful requests. Search caching is not documented as a result guarantee.
- TinyFetch: `POST https://api.fetch.tinyfish.ai`, `X-API-Key`, JSON body with `urls` (maximum 10), `format`, `links`, `ttl`, and per-URL timeout. Results and errors are independent per URL. Optional ETag/Last-Modified validators can be replayed for conditional requests; the service does not store those validators on the caller's behalf. `ttl=0` requests a live fetch. TinyFetch docs list $0.75 per 1,000 successful requests.
- Private, localhost, and metadata URLs are rejected by TinyFetch. The application also validates source and candidate URLs before requests.
- TinyAgent remains off by default and is not invoked by ordinary refreshes. Interactive runs require a separately approved budget and must stop on access controls.

Official references: [TinySearch Search](https://docs.tinyfish.ai/tinysearch/api/search), [TinyFetch Reference](https://docs.tinyfish.ai/tinyfetch/reference), [TinyFish API pricing](https://docs.tinyfish.ai/quickstart/pricing).

## TypeSafe Jev / System One

- `POST https://api.typesafe.ai/v1/systemone`, `Authorization: Bearer <key>`, JSON with `model`, `state`, and named `questions`.
- Choice questions use `type: "choice"`, instructions, and a map of options. Score questions use `type: "score"`, instructions, and 2–10 ordered levels. Answers return `choice` or numeric `score`, `probabilities`, and `confidence`; response also reports actual model and input/output token usage.
- Current documented alias: `jev-latest`. Default account limits in the official help page: 100k tokens/second and 80 requests/second. Current price: $0.042 per million input tokens; output tokens free. The account console remains authoritative for account-specific limits.
- No server-side response cache is documented; TinyJobRadar uses a persistent content-addressed evaluation cache.

Official references: [System One API](https://docs.typesafe.ai/api/system-one), [Choice](https://docs.typesafe.ai/primitives/choice), [Score](https://docs.typesafe.ai/primitives/score), [Jev pricing and limits](https://help.typesafe.ai/articles/5187202169-how-much-does-jev-cost).

## DeepSeek

- OpenAI-compatible Chat Completions endpoint: `POST https://api.deepseek.com/chat/completions`; use model `deepseek-flash` and `response_format: {"type":"json_object"}` for structured planner and explanation output. Prompts must explicitly request JSON and code validates it.
- Thinking is enabled by default at high effort for `deepseek-flash`; structured low-budget calls explicitly set `thinking: {"type":"disabled"}` using the documented Chat Completions control so the final JSON is not crowded out by reasoning tokens.
- The model identifier currently maps to DeepSeek-V4.1-Flash-1017. Official pricing is per million tokens and varies by peak/off-peak and cache hits; docs list cache-miss input $0.15/$0.30, cache-hit input $0.003/$0.006, output $0.60/$1.20 (off-peak/peak). The provider returns token usage; TinyJobRadar records it where available.
- The API is stateless. TinyJobRadar caches successful plans and explanations locally by complete input fingerprints.

Official references: [Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion), [JSON Output](https://api-docs.deepseek.com/guides/json_mode), [Models and Pricing](https://api-docs.deepseek.com/quick_start/pricing).
