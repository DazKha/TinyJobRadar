# TinyJobRadar V3 evaluation

## Evidence boundary

V3 now has both mocked regression evidence and a bounded, user-authorized live-provider exploration. They answer different questions:

- Mocked HTTPX tests check specific provider, persistence, cache, identity, security, and lifecycle contracts.
- Two live product-pipeline syncs show actual provider connectivity and give a small, source-specific quality sample. They do not establish representative precision, recall, date accuracy, or recommendation quality.
- A deterministic replay reprocessed the captured live records after hardening changes. It used no providers and is not a third live sync.

The provider-backed syncs were run with isolated database `/tmp/tinyjobradar-v3-live-20261204.sqlite3`, a synthetic early-career profile, and no CV. The local production database, preferences, and CV were not opened or modified. The baseline code revision was `c470a617316df7c7eda3098afcf5285e02706877`; reliability changes after the live runs were checked against captured content and mocked regressions. TinyAgent was never called.

See [`evaluation/v3-live-results.json`](evaluation/v3-live-results.json) for measurements and source evidence, [`evaluation/v3-search-comparison.json`](evaluation/v3-search-comparison.json) for the bounded query comparison, and [`evaluation/v3-error-analysis.md`](evaluation/v3-error-analysis.md) for defects, fixes, and remaining risks.

## Live validation summary

| Measure | Observed result | Interpretation |
|---|---:|---|
| Cold sync | 5 sources, 48.07s; 7 acquired identities; 0 sources complete | All sources were partial or blocked; no complete-source recall claim |
| Immediate repeat | 4 sources (blocked ITviec skipped), 47.89s; 7 new identities | New search candidates dominated the limited detail slice; repeat-cache efficiency was not measured |
| Individually valid postings after replay | 13/14 identity rows (92.86%) | Exploratory object precision only; one VNG program page was not a vacancy |
| Active individual postings after replay | 12/14 (85.71%) | One FPT role had an expired application deadline; not a representative estimate |
| Raw live posting-date coverage | 8/14 (57.14%) | The eight Bosch ATS results carried structured publication dates |
| Date coverage after replay | 11/14 (78.57%), or 11/13 valid postings | Explicit FPT dates were parsed; one date has unresolved one-day disagreement |
| Direct manual date accuracy | One Bosch page confirmed; FPT discrepancy unresolved | Too little evidence for a broad accuracy rate |
| Strong recommendations | 1 | Bosch AI Engineer Intern had observed AI responsibilities and one grounded explanation |
| Possible results | 3, all routed to review | No unsupported fit probability claim |
| Live Jev/DeepSeek cache hits | 0 / 0 | All selected repeat detail candidates were new identities; cache effectiveness on unchanged jobs remains unmeasured |
| Repeat detail fetches avoided | 0 | No cold-run selected detail URL appeared in the selected repeat slice |
| Planner behavior | Production syncs recorded 4 planner requests (1 successful plan, 3 deterministic fallbacks); 3 deterministic plans were reused on repeat | The earlier regression suite may have inherited the configured DeepSeek key, so cumulative request count and limit compliance cannot be certified |
| Conditional refinement | 0 requests | Adaptive refinement had no independent live result set to compare |
| TinyFish usage | 8 Search requests, 36 URL fetch records | Below authorized 40 / 100 caps; wallet stayed at $37.552 in the sampled checks |
| Jev / DeepSeek usage | 13 unique Jev candidates; 1 DeepSeek explanation | Below authorized 50 / 20 caps; provider invoice cost was unavailable |
| Estimated combined upper rate cost | About $0.07966 | Conditional estimate at published non-free rates, not a measured bill |

Source-level failures included ITviec `bot_blocked`, VietnamWorks HTTP 403/410 behavior, FPT Cloudflare verification on direct revisit, and VNG detail HTTP errors. Those sources remain explicitly incomplete. No access control was bypassed. Only one full source page (Bosch) was manually reopened; FPT's date discrepancy remains uncertain.

**Provider budget accounting caveat:** An early regression-suite invocation inherited the configured DeepSeek key. Generic discovery tests could therefore have attempted live search-planner requests, which were not recorded in the isolated live usage ledger. The test harness now clears TinyFish, Jev, and DeepSeek credentials by default and mocked tests pass fake keys explicitly. No further provider calls were made after finding the issue. The four planner requests above are the production-sync count only; total cumulative usage is unknown and may have exceeded the six-request cap. The displayed cost estimate excludes any such untracked test requests.

## Search strategy comparison

The deterministic query returned 10 ITviec rows, including a manually observed 4+ years Nexlab role and a broad set skewed toward middle/senior experience. One cached LLM plan returned 10 rows, 7 unique after three alias duplicates, and more internship-flavored AI titles. Neither query surfaced the manually observed MB Trainee AI Engineer URL in the bounded result sample. Direct board detail verification was blocked, so verified relevant-job yield and recall are unknown. The adaptive strategy's refinement trigger did not run; no C result set exists.

This comparison does not show that the planner or refinement improves discovery quality. The observed wider early-career title coverage is a useful hypothesis, but duplicates and missing ground-truth URLs remain. Keep deterministic search as the baseline and do not claim an adaptive-search win from this sample.

## Requirement review

| V3 requirement | Current implementation / evidence | Status |
|---|---|---|
| Pagination and candidate coverage | TinySearch has configurable additional-page and query fanout controls; overlapping saturated pages can continue. Overflow and retryable detail candidates persist for later turns. The bounded live run disabled extra pages and processed only four detail candidates per source. | Implemented and mocked; production recall still unknown |
| Cross-source identity | Reliable canonical URLs and namespaced requisition identifiers merge; insufficient content similarity is recorded as a potential duplicate. Stable SmartRecruiters IDs are independent of mutable title slugs. | Hardened and regression-tested |
| Separate vacancy and evaluation identity | Same-content vacancies without requisition IDs remain distinct; shared Jev/explanation cache keys use effective evaluation inputs. | Regression-tested; cache reuse not observed live |
| Historical rediscovery and reposts | Existing identity can be rediscovered without resetting first-seen, saved/applied/read state; materially changed content and repost lifecycle are separated. | Deterministic replay and mocked fixtures; no repeat-run repost was observed live |
| Global and per-source sync counts | Global batch outcomes are attributed once to source observations; source matched/rejected/review counts now reconcile without double-counting cross-source identities. | Fixed and regression-tested |
| Search planner caching and refinement | Plans are cached by relevant profile/source inputs, source locked, and deterministic fallback remains available. Planner failures now persist categorized codes; refinement failure counters are tracked. | Implemented; three deterministic plans reused live, but no adaptive refinement experiment |
| Lifecycle and dates | Posting date is independent from first/last seen. Unknown dates stay unknown, explicit deadlines can close expired records, and multiposition hubs are rejected. | Replay exposed and fixed VNG/FPT/VietnamWorks cases; date accuracy still weakly measured |
| Provider failure isolation | Blocked, partial, and failed sources are retained as such; successfully acquired jobs survive later match-provider failures. | Mocked tests and live partial failures; no source bypass |
| URL and outbound request security | Public HTTP(S), allowed ports, credentials, source-owned host constraints, public DNS targets, and redirect restrictions are checked before direct fallback requests. | Regression-tested; no live adversarial security test |
| Cache/revalidation policy | Content/evaluation/explanation caches are separated. Detail revalidation defaults to seven days and shortens to three for recent, saved, or applied jobs; configurable. | Mocked contract; live unchanged-URL cache behavior not exercised |

## Current checks

The V3 baseline had 109 mocked backend tests, a successful production build, and Demo browser smoke. Hardening added focused regression cases. Final checks for the current tree are recorded below after execution:

| Check | Result | What it establishes |
|---|---|---|
| Python regression suite | **125 passed** | Mocked contracts; current test harness clears configured provider credentials |
| Frontend production build | **Passed** | TypeScript and Vite compilation |
| Demo browser smoke | **Passed** | Provider-free scripted UI workflow and 390px responsive check |
| Diff whitespace check | **Passed** | No whitespace errors |
| Live provider pipeline | Passed bounded runs | Connectivity and sample-specific observations only |

## Targets and remaining unknowns

The thresholds in the V3 request remain goals, not achieved measurements:

| Metric | Target | Evidence |
|---|---:|---|
| Valid job precision | ≥95% | 13/14 after replay in a small convenience sample; target not met in this sample |
| Recall within verified inventory | ≥90% | Unknown; no complete source inventories and board access was blocked |
| Posting-date accuracy when evidence exists | ≥95% | One Bosch direct confirmation; one FPT conflict; insufficient observations |
| False-new classifications | 0 | No false-new in the two selected live slices; broader behavior is mocked/replay-tested |
| False identity merges | 0 | Regressions cover same-content distinct vacancies; live sample did not create an observed duplicate merge |
| Repeat-sync idempotency | 100% | Interaction state was preserved, but the selected live URL slices differed; deterministic tests cover unchanged inputs |
| Unchanged effective evaluation cache reuse | 100% | Mocked cache contract passes; live repeat had zero unchanged candidates and zero cache hits |
| Recommendation precision | ≥85% | Unknown; one Strong and three review-routed Possible results, too small for a rate claim |

Do not infer full source recall from TinySearch result counts. Do not describe Jev fit diagnostics as hiring probabilities. Live extraction errors, source blocks, and unknown dates should remain visible in the UI.

## Reproducible validation

Run local mocked checks from the repository root:

```sh
.venv/bin/python -m pytest -q
npm run build --prefix frontend
git diff --check
```

The scripted browser smoke uses Demo mode with a temporary database; it does not require provider keys and does not measure live extraction. Live validation must remain bounded, use an isolated database, and keep provider usage cumulative against the authorized limits.
