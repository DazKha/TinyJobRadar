# TinyJobRadar V2 — Architecture decisions

These decisions are the approved V2 baseline. Change them only when implementation evidence demonstrates a concrete problem; record the reason here.

| Area | Decision | Rationale |
|---|---|---|
| Architecture | Lean Search → Fetch → Match | Current one-Agent-per-source goal combines too many tasks and makes step cost unpredictable. |
| Backend/UI/database | Keep FastAPI, React/TypeScript, SQLite | Already implemented and verified in this repository. |
| Acquisition | TinySearch + TinyFetch by default | Search finds candidate URLs; Fetch reads known URLs and batches up to 10 URLs/request. |
| TinyAgent | Explicit paid fallback only | Narrow interactive listing-link task, not default acquisition. |
| Search | One concise query/source by default | Avoid query fan-out; always geo-target Vietnam. |
| Candidate scope | Up to 20 candidate URLs/source | Bounded MVP scope. |
| Title mode | Deterministic title alternatives | No semantic model needed for simple title search. |
| JD mode | One Jev Choice + five Jev Score questions/candidate, batched by actual request size | Choice gives the canonical decision band; overall Score and sub-scores add normalized ranking/diagnostic evidence. |
| Jev batch | Start with 4–6 candidates; pack by context | Conservative application target, not an API question-count cap. |
| Jev model | jev-1.14.0 by default; configurable | Pin version for reproducibility and log resolved model. |
| Jev transport | Direct HTTPX to System One | HTTPX already exists; avoid an unnecessary SDK dependency. Pass JEV_API_KEY as Bearer token. |
| DeepSeek | deepseek-flash for explanations only | JSON output supported; no second decision model. |
| DeepSeek transport | Direct HTTPX Chat Completions | HTTPX already installed. |
| DeepSeek scope | Strong/Possible only | Avoid spending tokens on rejected/insufficient-evidence candidates. |
| Decision authority | Jev + minimal Python policy | DeepSeek cannot alter Jev label; Python enforces hard constraints and validates outputs. |
| Deterministic logic | Exact hard guards and data integrity only | Do not recreate semantic matching in Python. |
| Profile extraction | No extra LLM call | Reuse desired_jd and structured preference fields. |
| Evidence | Explanations pair sanitized CV evidence with fetched JD text when consented | Prevent invented experience, requirements, and unsupported quotes. |
| Persistence | Existing tables; additive migrations | Preserve user data and avoid infrastructure. |
| Cache | JD + career profile + consented CV hash + model/prompt versions | Avoid repeat model calls when inputs are unchanged; CV updates invalidate dependent matches. |
| Blocked sources | Persist blocked state; skip bulk sync | Prevent repeated CAPTCHA/access-denied attempts. |
| Cost reporting | Record usage; estimate only from known usage | Do not fabricate Agent steps or claim estimated costs are exact wallet charges. |
| Live validation | Explicit opt-in | Automated tests must not spend credits. |

## Jev batching clarification

Official TypeSafe documentation says Jev 1.14 has 64K tokens per request and 32K tokens per question, with no separate fixed question-count limit. Any number of questions is allowed if both context limits are respected. The official Parallel Questions cookbook demonstrates 13 questions in one request.

Do not implement an assumed API maximum of 8 questions. Start with 4–6 candidate questions/request and tune using measured payload size, latency, and quality. See docs/PROVIDER_CONTRACTS_V2.md.

## Confidence

Jev Choice confidence/probabilities are signals, not guarantees for an individual job. Do not claim a match percentage is accuracy. Start with a conservative configurable review policy and evaluate it on labelled examples before automating borderline decisions.

## Agent cost

The current project discussion uses USD 0.016/step as a configurable estimate. Only calculate an estimated Agent cost when provider metadata supplies a real step count. Never infer steps from SSE progress events. Estimated cost is not an exact wallet debit.

## Missing information

Unknown location, seniority, employment type, or JD content is not automatically a mismatch. Use insufficient_evidence or needs_review when evidence is inadequate.



## Additional approved decisions — 2026-11-29

| Area | Decision | Rationale |
|---|---|---|
| Posting date | Keep source posted_at separate from first_seen/last_seen | A May job discovered in November must not appear New. |
| Freshness | New means a reliable source date within 7 days | Discovery time is not posting time. |
| Default date filter | Last 30 days, include unknown dates separately | Prioritize recent jobs without silently losing undated candidates. |
| Date source | ATS/API or Schema.org datePosted first; visible date next | Do not infer dates from crawler time, search snippet timestamp, or HTTP Last-Modified. |
| CV upload | One active local PDF profile initially | Enough to personalize matching without multi-profile complexity. |
| CV parsing | Extract PDF text locally; no OCR in P0 | Keep implementation small and avoid sending PDF binary. |
| CV privacy | Preview, PII redaction, explicit provider consent | CV contains personal information; minimize what leaves local app. |
| Jev scoring | One Choice + five Score questions per candidate | Categorical eligibility plus diagnostic and holistic fit scores. |
| Score semantics | Five ordered levels 0–4 normalized to /100 | Score is an ordinal expected level, not a hiring probability. |
| Canonical decision | Jev Choice | Score helps ranking/explanation but does not silently override the band. |
| Explanation | DeepSeek structured evidence-based career analysis | Replace generic skill overlap with CV↔JD evidence, gaps, role reality, and application strategy. |
| Cache | Include CV hash and consent/profile version | CV changes invalidate CV-dependent decisions. |

The Jev Score primitive is part of System One. It returns a probability-weighted position on an ordered 2–10 level rubric, with level probabilities and confidence. See docs/PROVIDER_CONTRACTS_V2.md. Keep the five-level 0–4 rubric consistent across candidates. Normalize by ×25 for display only; do not present as probability or hiring chance.

The overall Jev Score is normalized directly; Python does not average the sub-scores. Strong/Possible results with missing or low-confidence overall scores, or material Choice/Score disagreement, route to review without rewriting Jev's Choice value.

## Cache and explanation validation hardening (2026-11-30)

- Jev decision cache inputs are explicitly canonicalized; changing JD, role, location, seniority, search mode, CV content, Jev model/rubric/threshold/prompt invalidates the decision.
- DeepSeek explanation cache is separate. DeepSeek model/prompt/validator changes regenerate explanation only. Failed, malformed, truncated, unsupported, or fallback explanations are not cached and retry on a later sync without repeating Jev.
- DeepSeek natural language is retained only when it cites validated evidence identifiers. Python verifies the underlying exact CV/JD quotes. Invalid quotes and uncited text are removed. DeepSeek cannot alter Jev Choice.
- Mixed detail fetches preserve successful public job results and return partial coverage; interactive URLs are reported and TinyAgent still requires explicit user confirmation.
