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

## 9. Implementation verification (mocked)

The automated suite now exercises the following with mocked HTTPX transports and local SQLite:

- Bosch REF299780Z URL discovery from Search/listing links, detail normalization, compatible Jev Strong decision, and grounded DeepSeek explanation;
- VNG `bot_blocked`/CAPTCHA persistence, blocked-source bulk-skip behavior, and no automatic Agent start;
- completed zero-match vs partial zero-match status;
- TinyFetch batches capped at ten, mixed result/error responses, URL canonicalization, and navigation-link filtering;
- Jev batch packing, candidate-scoped questions, token capture, malformed/missing/low-confidence answers, and the Python review route;
- DeepSeek Strong/Possible-only routing, unsupported quote removal, fallback behavior, and repeat-sync cache reuse;
- additive migration and preservation of saved/applied/read/first-seen state;
- explicit TinyAgent approval, restriction stop, remote ID, and step-cost reporting only from mocked run metadata.

These tests validate local contracts and policy, not Jev/DeepSeek decision quality. Test token counts and Agent steps are fixture values, not account usage. A small user-approved live spot check was run on 2026-11-29; actual usage and outcomes are recorded in `PROGRESS.md`. The 20–30-pair labelled quality evaluation remains outstanding.

The Chromium smoke workflow also passed against an isolated Demo server and temporary database. It covered the existing UI workflow and responsive layout. No Live app server was used.

## V2 implementation verification before live smoke (2026-11-30)

- `.venv/bin/python -m pytest -q`: 68 passed; one existing Starlette/httpx deprecation warning.
- `npm run build --prefix frontend`: TypeScript and Vite production build passed.
- The synthetic regression suite covers posting-date provenance and New semantics, CV upload/replacement/deletion/consent/PII handling, private file permissions, migration, Choice + five Score request/response handling, CV cache invalidation, and verified DeepSeek evidence.
- A separate local-only smoke used the user's provided two-page PDF: extraction returned 6,491 characters; the temporary profile was deleted immediately. It made zero provider calls. The PDF text was not printed, copied into fixtures, or committed.
- The test/build commands above use mocked providers and do not measure live matching quality. The user-approved live smoke on 2026-11-30 is documented in `PROGRESS.md`; it exercised TinySearch/TinyFetch/Jev and a separate synthetic DeepSeek explanation.
- The 20–30-pair labelled decision-quality evaluation and optional live source validation remain outstanding.

## Production hardening verification (2026-11-30)

Regression tests exercise the production discovery/cache path for canonical Jev fingerprints (JD, roles, location, seniority, consented CV), prior-Strong invalidation after JD changes, DeepSeek failure retry without repeating Jev, optional company values, mixed interaction-required fetches, JSON-LD provenance, CV sanitizer date preservation, and separate explanation cache behavior. Provider behavior is mocked; this is contract/policy validation and does not measure live matching quality.

The mocked test suite validates contracts and policy, not live decision quality. The user-approved live API smoke and token usage are documented in `PROGRESS.md`; no real CV was used.
