# Provider contracts checked 2026-12-06

TinyJobRadar uses TinyFish for public-web acquisition, Jev for the primary fit decision, and DeepSeek Flash for cached search-term expansion and concise explanations. Provider-side caching and local application caches are separate.

## TinyFish

- TinySearch uses `GET https://api.search.tinyfish.ai` with `X-API-Key`; each result is a URL/title/snippet lead. TinyJobRadar restricts results to the watched source domain and never uses snippets as a verified job record or posting date.
- TinyFetch uses `POST https://api.fetch.tinyfish.ai`. A request accepts up to 10 URLs and returns per-URL `results[]` and `errors[]`. The app uses Markdown for listing pages and HTML for individual postings; HTML preserves the structured markup needed for JSON-LD and microdata. It requests `links`, `iframe_links`, and response latency, and sets `ttl=0` for detail verification.
- TinyFetch documents `published_date` among **page-level metadata**, alongside `title`, `description`, `language`, and `author`. Its reference calls it “Publication date, if detectable” but does not define it as Schema.org `JobPosting.datePosted`. TinyJobRadar stores it separately and never promotes it to a vacancy date. Actual vacancy dates come from an associated `JobPosting.datePosted`, explicit visible posting labels, or reliable visible relative dates with the observation timestamp.
- TinyFetch returns the requested `url` separately from `final_url`, which may differ after redirects. It can return `bot_blocked`, `login_required`, `proxy_error`, and other per-URL errors while the batch itself succeeds. TinyJobRadar reports those states and does not retry around access restrictions.
- The current TinyFish pricing page lists TinySearch at $0/request and TinyFetch at $0/URL within published allowances (30 searches/minute, 500/hour; 150 URLs/minute, 1,000/day). TinyAgent is $0.016/step, with two concurrent runs on the standard account. The benchmark's local validation ledger also reserves against the highest displayed wallet rates ($0.005/search and $0.001/fetch) where those may be nonzero; these are conservative estimates, not an invoice.
- Standard TinyAgent accounts do not receive the beta-gated `agent_config.max_steps` parameter. TinyJobRadar omits it, starts the asynchronous `/v1/automation/run-async` endpoint, polls `/v1/runs/{run_id}`, and requests a supported 300-second duration plus a structured URL/title/company/location schema. Task cancellation calls `/cancel` if a run ID exists. The benchmark reserved 150 default steps plus one possible wrap-up step ($2.416); duration and cancellation are not guaranteed billing caps.
- The authorized benchmark ran TinyAgent once on FPT Software, with a two-listing-page/five-posting instruction. The run returned a public-access restriction after 40 steps ($0.64 at the documented rate) and 169.1 seconds; it produced no posting URLs and was not retried. No access restriction was bypassed.

Official references: [TinySearch API](https://docs.tinyfish.ai/tinysearch/api/search), [TinyFetch API reference](https://docs.tinyfish.ai/tinyfetch/reference), [TinyFish pricing](https://www.tinyfish.ai/pricing), [TinyAgent request controls](https://github.com/tinyfish-io/tinyfish-cookbook/blob/main/plugins/tinyfish/skills/agent/SKILL.md).

## SmartRecruiters public postings

The following documents the retained general product connector. It was not used for the Pure TinyFish acquisition benchmark; that isolated database contained no SmartRecruiters source and made zero direct SmartRecruiters API requests. The implementation remains in the product unchanged.

- Employer listing: `GET https://api.smartrecruiters.com/v1/companies/{companyIdentifier}/postings?country=vn&limit=100&offset=0`. The response provides `totalFound`, `offset`, `limit`, and `content`. TinyJobRadar verifies those paging fields and fetches every advertised listing record before calculating metadata-eligible candidates; the reported inventory is not confused with the records returned in a partial response.
- Posting detail: `GET https://api.smartrecruiters.com/v1/companies/{companyIdentifier}/postings/{postingId}`. TinyJobRadar uses the employer identifier plus posting ID as strong identity and requires the detail response ID and release date to agree with the listing record. It reads `jobAd.sections.jobDescription` and `qualifications` and rejects a record without both substantive sections.
- `releasedDate` is the posting's release/published date. It is **not** a generic modification timestamp and does not claim when an evergreen vacancy was first created. The adapter preserves the raw timestamp, normalized date, and `smartrecruiters_released_date` provenance.
- SmartRecruiters public docs describe the listing and detail endpoint fields but do not define a request quota or price for this unauthenticated public endpoint. TinyJobRadar keeps this route limited to the explicit SmartRecruiters source and uses no redirects. Access-denied/not-found responses block the source; transient HTTP failures remain retryable.
- The live TinyFetch `format=json` probe returned a rendered document tree of paragraph nodes for a SmartRecruiters JSON endpoint, not the original object. The schema-validated TinyFetch JSON/code-node decoder rejects that lossy representation and the adapter uses the fixed public API URL directly after this observed response. It remembers the source capability, so subsequent refreshes do not repeat known-lossy probes. Other sources continue through TinySearch/TinyFetch.

Official references: [SmartRecruiters endpoints](https://developers.smartrecruiters.com/docs/endpoints) and [SmartRecruiters objects](https://developers.smartrecruiters.com/docs/objects).

## TypeSafe Jev / System One

- `POST https://api.typesafe.ai/v1/systemone`, Bearer authentication, JSON body containing `model`, `state`, and named `questions`.
- The application sends one Choice decision and three Score questions: overall fit, career alignment, and qualification alignment. The Choice answer remains authoritative; scores are normalized to 0–100 for display.
- The application records provider token usage. Current published Jev pricing is $0.042 per million input tokens; output tokens are free. Jev does not offer trial credits, so live evaluation use is guarded by the cumulative budget.
- No reusable server-side response cache is assumed. TinyJobRadar reuses persistent assessments by the versioned evaluation fingerprint.

Official references: [System One API](https://docs.typesafe.ai/api/system-one), [Choice](https://docs.typesafe.ai/primitives/choice), [Score](https://docs.typesafe.ai/primitives/score), [Jev pricing](https://help.typesafe.ai/articles/5187202169-how-much-does-jev-cost).

## DeepSeek

- OpenAI-compatible Chat Completions endpoint: `POST https://api.deepseek.com/chat/completions`, model `deepseek-flash`, JSON output mode. The current documented model is DeepSeek-V4.1-Flash-1017; `deepseek-flash` is the API model name.
- TinyJobRadar sends no CV to the search planner. A validated plan is cached by preferences, model, and prompt version. The plan adds complementary terms to deterministic queries; Python still constructs the queries and enforces watched domains.
- Jev makes the job-fit decision. DeepSeek only explains Strong/Possible decisions using verified job evidence, and its output is validated against the supplied JD/CV evidence before caching.
- Current peak cache-miss rates for `deepseek-flash` are $0.30 per million input tokens and $3.96 per million output tokens; off-peak rates are $0.15/M input and $1.98/M output. Peak cache-hit input is $0.006/M; peak output is $3.96/M. The local validation guard uses the peak cache-miss rates, re-prices historical token totals, and reserves against the authorized sprint ceiling.

Official references: [Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion), [JSON Output](https://api-docs.deepseek.com/guides/json_mode), [Models and Pricing](https://api-docs.deepseek.com/quick_start/pricing).
