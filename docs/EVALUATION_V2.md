# TinyJobRadar V2 — Evaluation plan

## 1. Goals

Validate separately:
1. Acquisition: can TinySearch + TinyFetch discover/read jobs without a broad Agent run?
2. Decision quality: does Jev distinguish relevant, partially relevant, irrelevant, and insufficient-evidence jobs?
3. Explanation quality: does DeepSeek explain decisions using only fetched JD evidence?

A job can be discovered correctly but matched incorrectly; a fluent explanation can still be unsupported.

## 2. Initial labelled set

Prepare 20–30 public JD/profile pairs and label them manually before viewing Jev output.

Suggested 30-pair distribution:
- 8 strong;
- 8 possible;
- 8 not_relevant;
- 6 insufficient_evidence.

Include AI Engineer Intern, Software Developer Intern with LLM/RAG duties, Backend Developer Intern without AI duties, partially aligned Data/Automation roles, seniority mismatches, location mismatches, and incomplete JDs.

Keep labels and rationale in a versioned fixture. Do not tune thresholds and report final quality on the same examples without a separate holdout.

## 3. Jev metrics

Report confusion matrix, macro precision/recall/F1, recommended precision/recall (Strong + Possible), false-rejection rate for relevant jobs, needs_review rate, confidence distribution, input/output tokens, latency, and estimated input cost.

Do not call confidence an accuracy percentage. Calibrate any auto-recommendation threshold on labelled examples. Start conservatively and route low-confidence answers to review.

### Batch consistency

On a small subset, compare a batched request with separate single-candidate requests. Record answer changes, token usage, and latency. This tests the chosen batch shape, not universal equivalence.

## 4. DeepSeek explanation checks

For each Strong/Possible explanation, manually verify:
- summary agrees with Jev label;
- matched skills exist in the JD;
- responsibilities are stated or clearly entailed;
- every quote is an exact source substring;
- gaps say “not specified” rather than assert absence;
- no tool, seniority, location, eligibility, or experience requirement is invented.

Track quote validation pass rate and fallback rate.

## 5. Acquisition regression scenarios

### Bosch REF299780Z

Fixture:
- TinySearch returns the known Bosch job URL, or TinyFetch listing links include it.
- Detail Fetch returns an AI Engineer Intern job description in HCMC.

Expected: discover, canonicalize, fetch, normalize, and match for a compatible profile without TinyAgent. Do not hardcode this URL in production. Optional live availability is reported separately because the posting may later expire/disappear.

### VNG CAPTCHA

Fixture: TinyFetch returns bot_blocked or reliable CAPTCHA/access-denied evidence.

Expected: status blocked; no Agent starts automatically; later bulk sync skips the source until manual retry; UI explains the restriction.

### Zero results

Cover:
1. Search zero, listing Fetch succeeds and contains links.
2. Search zero, listing Fetch succeeds but exposes no job links.
3. Some detail URLs fail while others succeed.
4. All candidates fetch and Jev marks them not_relevant.
5. Source is blocked before candidate discovery.

Expected semantics:
- completed + zero matches = configured scope finished with no accepted candidates;
- partial + zero matches = incomplete scope;
- blocked = access restriction;
- needs_agent = interaction required but not approved.

Never infer no open jobs from zero Search results alone.

## 6. Automated tests

All CI tests use mocked HTTPX transports:
- TinySearch request/response parsing and location=VN;
- TinyFetch batch size ≤10 and mixed results/errors;
- URL canonicalization/deduplication;
- candidate cap and normalization;
- Jev Choice request, batch packing, parsing, missing IDs, invalid labels, usage extraction, context split;
- DeepSeek JSON/schema/unknown IDs/unsupported quotes/fallback;
- no DeepSeek for rejected/insufficient-evidence candidates;
- cache hit/miss;
- blocked source skipped by bulk sync;
- explicit Agent approval and no auto-retry after timeout;
- zero-result status;
- saved/applied/read/first-seen preservation;
- secret redaction and no provider calls in Demo mode.

No real network or provider credits in the automated suite.

## 7. Optional live checks

Only with explicit user confirmation:
- TinySearch Bosch query with location=VN;
- TinyFetch Bosch listing and REF299780Z detail;
- TinyFetch VNG listing to inspect current access;
- one small Jev batch;
- one DeepSeek explanation batch.

Record date, model versions, usage tokens, latency, source URLs, and whether each result is mocked or live. Never commit keys or private account data.

## 8. V2 success criteria

Bosch fixture passes without TinyAgent; VNG fixture blocks without automatic Agent/retry; zero-result semantics are correct; Jev quality is measured on labelled examples; DeepSeek explanations pass evidence checks; unchanged inputs reuse cache; provider usage/cost estimates contain no fabricated values.



## 9. Job freshness evaluation

Create date fixtures for:
- source date in May, first_seen in November;
- source date within 24 hours;
- source date exactly on 7/14/30-day boundaries;
- updated_at recent but original posted_at old;
- unknown date with recent first_seen;
- conflicting or malformed date evidence;
- date-only values and timezone-offset timestamps.

Expected:
- a May posting discovered in November is stale, never New;
- first_seen only drives Newly discovered, never New;
- only reliable source dates participate in the posted-within filter;
- updated_at does not overwrite posted_at;
- unknown dates remain explicit and are included separately by default;
- HTTP Last-Modified and Search result timestamps are not treated as posting dates.

## 10. CV-aware Jev and explanation evaluation

Prepare at least 20 labelled CV/JD pairs covering:
- direct skill and responsibility match;
- adjacent/transferable experience (e.g. AI Engineer CV against SWE/Backend/Data roles);
- skill listed without project/work evidence;
- academic/research evidence vs commercial experience;
- seniority mismatch;
- missing/partial JD and CV evidence;
- a role aligned to stated career direction but not current CV;
- a strong CV but poor career-direction fit.

For Jev report:
- Choice confusion matrix and macro F1;
- precision/recall for Strong + Possible;
- per-dimension Score error against human rubric (MAE and rank correlation);
- consistency between Choice and overall Score;
- confidence and needs_review rate;
- tokens, latency, and cost.

For DeepSeek manually validate:
- every CV↔JD evidence pair is grounded in both sources;
- no invented experience or skills;
- gaps distinguish not demonstrated from explicit missing requirements;
- role_reality is grounded in JD duties;
- application_strategy points to actual CV sections/projects;
- recommendation is consistent with Jev band/score.

CV privacy tests:
- PDF binary and local path never leave server;
- contact PII is redacted from provider payloads;
- no CV text in logs, API state, frontend bundles, or Git;
- no provider call before explicit consent;
- delete/replace removes local file and invalidates CV-dependent cache.
