# TinyJobRadar V3 evaluation status

## Evidence boundary

V3 adds deterministic, provider-mocked regression fixtures for identity, dates, caching, search plans, source coverage, candidate queues, and acquisition/matching failure isolation. These fixtures verify specific contracts; they are not a representative measurement of public-web discovery quality or user recommendation quality.

No V3 live extraction run or paid provider call was made for this implementation. The historical V2 live smoke recorded in `PROGRESS.md` is not a controlled V3 comparison and is not used to claim V3 quality. No manually labeled 20–30-pair Jev dataset or manually verified multi-site inventory exists yet.

## Current checks

| Check | Result | What it establishes |
|---|---|---|
| Python regression suite | **109 passed** | Mocked API and SQLite contract behavior only |
| Frontend production build | **Passed** | TypeScript and Vite compilation |
| Demo browser smoke | **Passed** | Chromium workflow and 390px responsive check against simulated, provider-free data |
| Diff whitespace check | **Passed** | `git diff --check` |
| Live source benchmark | Not run | No V3 recall, precision, date-accuracy, latency, or cost claim |
| Labeled matching/explanation benchmark | Not run | No Jev recommendation or explanation quality claim |

Regression fixtures cover repeated and tracking-variant URLs, cross-source aliases, namespaced IDs, distinct requisitions with identical content, old/reposted/materially changed records, missing and conflicting dates, state-preserving migrations, shared evaluation cache behavior, bounded planner output, domain-constrained refinement, overflow queuing, failed detail backoff, source isolation, and provider failure after acquisition.

## Targets and status

The thresholds in the V3 request remain targets, not achieved measurements:

| Metric | Target | V3 evidence |
|---|---:|---|
| Valid job precision | ≥95% | Not measured on labeled public sources |
| Recall within verified inventory | ≥90% | Not measured; complete inventories unavailable |
| Posting-date accuracy when evidence exists | ≥95% | Contract precedence and unknown-date behavior are fixture-tested; accuracy is not benchmarked |
| False new classifications on regression fixtures | 0 | Covered identity/date fixtures assert old rediscoveries are not newly posted; broader benchmark remains outstanding |
| False merges on regression fixtures | 0 | Covered fixtures keep distinct requisition IDs and ambiguous near matches separate |
| Repeat-sync idempotency | 100% | Covered by deterministic persistence/cache fixtures; no provider-backed multi-day measurement |
| Unchanged effective evaluation cache reuse | 100% | Covered by shared evaluation-cache fixtures |
| Recommendation precision | ≥85% | Not measured; no labeled profile/job set |

The implementation does not infer recall from search counts or claim that a source has no jobs when its listing, ownership, fetch, or candidate budget is incomplete. TinyFish wallet charges are not included because the API responses used here do not report them. TinyAgent cost remains an estimate only when a provider response includes actual step counts and the configured factor is applied.

## Reproducible validation

Run the mocked suite and frontend build from the repository root:

```sh
.venv/bin/python -m pytest -q
npm run build --prefix frontend
git diff --check
```

The browser smoke uses the actual local Demo app with an isolated database and does not use provider keys. A future live benchmark should first define a small source inventory and manually verify its posting URLs and dates, record timestamps and request budgets, and separately report blocked/incomplete sources. It must be explicitly authorized before invoking paid providers.

## Known evaluation gaps

- Search precision/recall across representative employer pages, public boards, and dynamic listings remains unmeasured.
- Date accuracy has not been manually audited against source evidence.
- Jev Choice/Score quality, qualification-gap accuracy, DeepSeek evidence correctness, latency, and token usage have no V3 labeled evaluation set.
- Multi-run refresh behavior is covered by deterministic fixtures, but long-duration source churn and revalidation intervals need a controlled benchmark.
- The local browser smoke exercises Demo flows, not live extraction or provider failure UX for every provider contract.
