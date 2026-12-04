# Novelty Engine V3

The Novelty Engine separates a vacancy's identity from the URL that exposed it. Its job is to prevent false-new recommendations and repeated AI work while retaining conservative behavior when evidence is incomplete.

## Identity records

- job_identities stores a stable internal ID, corroborating identity fields, an optional namespaced external requisition ID, and lifecycle state.
- job_url_aliases maps every observed canonical posting URL to an internal ID.
- job_observations records the URL, source, run, observation time, publication-date evidence, source update, content fingerprint, acquisition method, and coverage.
- jobs remains the compatibility row used by existing UI/API flows. Saved, applied, unread, and first/last-seen fields remain on that row.

V2 rows are backfilled one-to-one. Migrations are additive and rerunnable.

## Resolution hierarchy

1. **Known canonical URL.** Recognized tracking parameters are removed. Query parameters that can identify a requisition stay.
2. **Namespaced external ID.** An ID is paired with its ATS/employer namespace; it is not assumed to be globally unique.
3. **Exact corroborating fingerprint.** Normalized employer, title, location, employment type, and substantive JD content must all be present.
4. **Potential near duplicate.** Similarity is limited to the same normalized employer and location with a close title. A match is stored in potential_duplicates for review and never auto-merges a vacancy.

Distinct reliable requisition IDs prevent exact-content or near-duplicate auto-merging. Matching does not use an LLM or embedding model.

## Freshness and lifecycle

These timestamps mean different things:

| Field | Meaning |
|---|---|
| posted_at + raw/source/confidence | Source-reported publication evidence |
| first_seen / last_seen | First and latest system observations |
| last_verified_at | Latest successful detail verification |
| source_updated_at | Source-reported update signal |
| content_changed_at | System observation of substantive JD change |
| reposted_at | System observation of a newer reliable publication date |
| closed_at | Explicit reliable closure evidence |

Search time, first discovery, a generic modified date, and application deadlines do not substitute for publication date. When reliable dates conflict, the stored date is not replaced by a lower-ranked evidence type. ATS publication evidence ranks above Schema.org datePosted, which ranks above visible date labels. Equal-or-stronger newer evidence can establish a repost.

Publication date, discovery date, content change, repost, and unread state remain separate. First sync is a baseline: a job can be newly discovered without being a verified recent posting. Missing dates remain unknown and are excluded from verified-recent counts.

Explicit closed/expired evidence can close a job. Missing search results, a blocked page, partial coverage, or a candidate cap cannot. Historical identity rows remain after a role disappears. Saved and applied jobs remain visible with a closed label.

## Incremental content and evaluation

Normalized JD content uses the versioned jd-normalize-v1 rules. Whitespace, basic formatting, and recognized navigation boilerplate are removed conservatively; numbers, negations, technologies, responsibilities, experience, location, and eligibility are preserved. A substantive fingerprint change invalidates the job's displayed assessment.

The local content cache stores text, normalized fingerprint, source metadata, verification timestamp, and status. Generic-source details are reused inside a seven-day revalidation window when source update signals are unchanged. Unseen, unresolved, source-updated, failed-retryable, or overdue details are fetched again. TinyFetch provider TTL is handled separately from this local cache.

The shared Jev key includes normalized title, employer, location, employment type, substantive JD, canonical preferences, the consented CV fingerprint, model, rubric, prompt, and policy versions. The DeepSeek explanation cache is independent and also includes validated evidence and the explanation-validator version. URL, posting timestamp, sync ID, and save/read state are not evaluation inputs.

Identical effective evaluation inputs can share a result without merging vacancy identity. Material changes such as an experience requirement change produce a different Jev key even if most of the JD text is unchanged.

## Candidate overflow and recovery

The generic TinyFish path sorts unseen URLs and external IDs ahead of unresolved, recent, changed, due-for-revalidation, and other known candidates. Each source has a bounded detail budget. Overflow is persisted to discovery_queue and remains available on later refreshes, even if a search index stops returning the result. Failed details use a bounded retry delay; paid requests with uncertain outcomes are not replayed automatically.

The Lever structured path also queues candidates beyond its per-refresh detail cap and no longer drops older postings merely because they fall outside the current inbox window.

## Counting semantics

Each sync summary counts canonical identities once:

- newly_discovered, reposted_jobs, updated_jobs, and already_known are disjoint categories;
- verified_recent_new_jobs is a subset of newly_discovered, not a separate category to add;
- duplicates_reconciled counts extra source observations that resolve to an already-counted identity;
- unique_candidates counts distinct canonical identities observed in that batch;
- incomplete coverage is independent from the candidate counts.

Near-duplicate hints do not reduce these counts until later evidence resolves an identity.
