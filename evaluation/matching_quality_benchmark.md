# Matching and evidence quality benchmark

## Daily-use readiness update — 2026-12-05

The latest 29-pair reviewer-labeled benchmark, separate no-CV and synthetic-CV results, one-case held-out observation, final recommendation policy, explanation-generation defects, and remaining live-validation constraints are reported in [daily_use_readiness.md](daily_use_readiness.md). These are small development/calibration labels, not independent hiring ground truth. The earlier 4/8 manual review and four-explanation evidence validation below are retained as historical experiments, not presented as the current end-to-end quality estimate. Current cumulative spend is repriced in the daily-use report using today's published DeepSeek peak rates.

**Evaluation date:** 2026-12-05 (Asia/Ho_Chi_Minh). **CV state:** no consented CV was supplied. **Evidence:** verified job records from the Bosch structured live database and the previous live VietnamWorks sample; original posting links are included below.

**Preference snapshot:** AI Engineer, Software Engineer, Backend Engineer; build AI agents, LLM applications, RAG systems and backend APIs; Ho Chi Minh City/HCMC; Intern/Fresher/Junior; Internship/Full-time.
**Labeling:** manual reviewer labels based on the actual role responsibilities and requirements. A Strong label requires high career alignment and no clearly material qualification/eligibility uncertainty. Possible means relevant enough to consider, including adjacent roles, while qualification evidence may remain incomplete. Insufficient evidence is distinct from Not relevant.

## Small manual decision benchmark

| Verified posting | Jev decision (overall / career / qualification) | Manual label | Evidence-based review |
|---|---:|---|---|
| [AI Developer, Vietnam Investments Group](https://www.vietnamworks.com/ai-developer-full-stack-ai-agent-applications-1795674985249999531-2135279-jv) | Strong (74 / 91 / 2) | Possible | Responsibilities include Python/Next.js APIs, React, LLMs and AI/agent features, matching the career direction closely. The posting also asks for a degree, at least one year of backend and frontend experience, cloud, and containers. Without consented CV evidence, Strong overstates qualification fit. |
| [AI Developer, Suntek](https://www.vietnamworks.com/ai-developer-1795684799384775452-2135404-jv) | Strong (77 / 87 / 1) | Possible | The role integrates generative AI/LLM features and AI APIs into games and backend systems. Its stated 1–4 years of related experience and degree requirement cannot be checked without CV evidence; Strong is overconfident even though career alignment is high. |
| [AI Engineer Intern, Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000164986785-ai-engineer-intern) | Insufficient evidence (64 / 67 / 2) | Insufficient evidence | GenAI prototyping and AI/ML work align with the user's direction. Eligibility requires current third/final-year student status and a stamped university recommendation letter. Neither can be verified without profile evidence, so an insufficiency decision is appropriate. |
| [DevOps Engineer Intern, Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000164987409-devops-engineer-intern) | Possible (38 / 40 / 2) | Possible | Python automation, Jenkins, CI/CD, and software integration make this a weak adjacent software/backend opportunity. Embedded integration and mandatory student eligibility limit its priority; Jev's low scores are directionally consistent. |
| [JavaScript Developer Intern, Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000163835629--bd-javascript-developer-intern-6-month-fulltime-internship-) | Possible (47 / 40 / 1) | Possible | JavaScript workflow applications and software development are adjacent to the Software Engineer preference, but the described work is not centered on AI/LLM or backend APIs. Treat as low-priority rather than a strong AI match. |
| [Embedded Software Engineer Intern, Bosch Q1 2027](https://jobs.smartrecruiters.com/BoschGroup/744000164490295--internship-program-q1-2027-embedded-software-engineer-intern-c-c-linux-) | Possible (34 / 36 / 2) | Not relevant | The actual requirements center on C/C++, embedded systems, and microcontrollers. The title's “Software Engineer” wording does not make the hardware-focused responsibilities relevant to the stated AI/backend direction. This is a false-positive recommendation in the sample. |
| [Embedded Software Engineer Intern, Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000164987199-embedded-software-engineer-intern) | Possible (36 / 36 / 2) | Not relevant | The role requires embedded knowledge and strong C/C++, with microcontroller exposure. General software development language in the responsibilities does not offset the specialist requirements. This is a second false-positive recommendation. |
| [PCB Layout Expert, Bosch](https://jobs.smartrecruiters.com/BoschGroup/744000164009009-pcb-layout-expert-automotive-hpc-embedded-platforms) | Not relevant (4 / 13 / 1) | Not relevant | The posting is for high-speed PCB layout and requests 10+ years of specialist experience. Its mention of AI-assisted layout tooling is incidental to the job's core hardware responsibilities. The rejection is appropriate. |

## Results and interpretation

- Exact decision agreement: **4/8**. Both Strong decisions were labeled Possible because their career alignment was high but qualifications could not be confirmed; two Possible embedded roles were labeled Not relevant. The other four labels agreed.
- False-positive recommendations in the sampled Possible class: **2/4**. Both are embedded C/C++/microcontroller roles whose titles overlap with Software Engineer terminology but whose responsibilities do not match the stated work direction.
- False rejection of a manually relevant role: **0 observed**. The Bosch AI Engineer Intern result is career-relevant but was correctly labeled Insufficient evidence because mandatory eligibility could not be verified. This is not counted as Not relevant.
- Insufficient-evidence handling: **1/1 appropriate** in this sample.
- Strong calibration: **0/2 exact Strong decisions** under the stated conservative manual rubric. The two over-strong decisions have qualification-alignment scores of 1–2/100 and no consented CV evidence. Jev remains authoritative in the application; this benchmark documents the mismatch but does not adjust its thresholds.
- These are small, reviewer-assigned labels, not an objective hiring ground truth. The sample intentionally includes attractive title matches and specialist near-misses; it does not estimate recall or generalize to all sources.

## AI Engineer Intern result change

The exact Bosch posting URL and employer-scoped requisition `744000164986785` was previously Strong 80/100 (career 67, qualification 3, confidence 0.45; 1,900 input/105 output tokens). In the current SmartRecruiters record it is Insufficient evidence 64/100 (career 67, qualification 2, confidence 0.24; 1,332 input/111 output tokens). Both snapshots had the same preferences, no consented CV, Jev model `jev-1.14.0`, rubric `job-fit-v1`, and prompt `jev-fit-v1`. The stored job descriptions differ materially: 4,971 characters in the earlier TinyFish-derived record versus 2,095 in the current official structured detail, with different company/location normalization and content fingerprints. Consequently, these are **not identical effective Jev inputs** and do not isolate model nondeterminism. The current record explicitly includes third/final-year eligibility and a mandatory stamped university recommendation letter, making Insufficient evidence defensible. The prior Strong output remains poorly calibrated against its low qualification score. Raw provider request/response bodies were not retained in the earlier benchmark; only the mapped Choice/Score result and token counts are available, so a provider-response-level causal comparison is not possible without a new Jev call.

## Evidence-ID explanation validation

The live pipeline was run on a fresh copy of the already verified Bosch database; it did not repeat discovery, fetch job details, or call Jev. The selected four cached Possible jobs were `DevOps Engineer Intern`, `Embedded Software Engineer Intern (C/C++/Linux)`, `[BD] JavaScript Developer Intern`, and `Embedded Software Engineer Intern`.

| Measure | First pass | Unchanged repeat |
|---|---:|---:|
| DeepSeek Flash explanation calls | 4 | 0 |
| Jev network calls / cache hits | 0 / 4 | 0 / 4 |
| DeepSeek cache hits | 0 | 4 |
| Explanations accepted and persisted | 4/4 (100%) | 4/4 reused |
| Exact, source-matched references | 92/92 (100%) | unchanged |
| Unsupported claims accepted | 0 | 0 |
| Input / output tokens | 7,238 / 1,425 | 0 / 0 |
| Wall time | 2,314.56 ms | 12.42 ms |

The accepted response includes 25 claims across four jobs; Python resolves the evidence IDs to exact stored source text. Job location/employment metadata and preference fields are separate source types. Unknown IDs and weakly supported claims are rejected; a labeled deterministic fallback remains available when validation/provider retries are exhausted. CV consent was false, and no CV content was sent.

The final bounded sample met the 90% target (**100%**) and the exact-reference target (**100%**). This is a four-job acceptance sample, not a large-scale reliability estimate. Iterative prompt/validator experiments used **44 of 50** additional explanation requests available for this sprint; several early iterations were rejected for response-shape, source-grounding, and fabricated-ID defects before the final 4/4 run. Those iterations are included in cumulative usage, not hidden as production success. Six authorized calls remained unused. The local source database and preferences were never modified by these explanation experiments.

At DeepSeek's published peak rates of $0.30/M input and $1.20/M output tokens, the final pass cost estimate is **$0.0038814**. The cumulative ledger estimate after the sprint is **$0.05851721**; it is a conservative token estimate, not a provider invoice. See [official DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) and the raw [isolated live report](live_matching_evidence.json). The final run database is `runtime/matching_evidence_sprint_20261205T053341Z_c39cba.sqlite3` (gitignored).

## Regression and UI verification

- Regression suite: **70 passed**, including 16 targeted evidence-grounding tests for stable IDs, exact citations, location/preference pairs, employment metadata, oversized valid ID lists, fabricated-ID rejection, no-CV evidence, compound claims, safe legacy migration, fallback, and unchanged cache reuse.
- Frontend production build: **passed** (`tsc -b` and Vite production build).
- Browser verification: the API served 15 persisted Bosch postings and four live DeepSeek explanations from the final isolated database. Playwright verified four recommendation rows, Jev assessment content, opened an exact evidence quote in the detail drawer, rendered Watchlist/Settings/mobile Radar, and reported no browser runtime errors. Updated captures are in [screenshots](screenshots/).
- Existing acquisition, identity, source-health, cache, and incremental refresh paths were left intact. No new screen or product flow was added for this sprint.
