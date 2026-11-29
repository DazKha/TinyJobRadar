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
| JD mode | One Jev Choice question/candidate, batched | Holistic decision without a weighted scoring framework. |
| Jev batch | Start with 4–6 candidates; pack by context | Conservative application target, not an API question-count cap. |
| Jev model | jev-1.14.0 by default; configurable | Pin version for reproducibility and log resolved model. |
| Jev transport | Direct HTTPX to System One | HTTPX already exists; avoid an unnecessary SDK dependency. Pass JEV_API_KEY as Bearer token. |
| DeepSeek | deepseek-flash for explanations only | JSON output supported; no second decision model. |
| DeepSeek transport | Direct HTTPX Chat Completions | HTTPX already installed. |
| DeepSeek scope | Strong/Possible only | Avoid spending tokens on rejected/insufficient-evidence candidates. |
| Decision authority | Jev + minimal Python policy | DeepSeek cannot alter Jev label; Python enforces hard constraints and validates outputs. |
| Deterministic logic | Exact hard guards and data integrity only | Do not recreate semantic matching in Python. |
| Profile extraction | No extra LLM call | Reuse desired_jd and structured preference fields. |
| Evidence | Explanations must cite fetched JD text | Prevent invented requirements and unsupported quotes. |
| Persistence | Existing tables; additive migrations | Preserve user data and avoid infrastructure. |
| Cache | JD + profile + model/prompt versions | Avoid repeat model calls when inputs are unchanged. |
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
