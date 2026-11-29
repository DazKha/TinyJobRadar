# TinyJobRadar V2 — Career profile and CV feature specification

## User outcome

A user can upload one active PDF CV, inspect/edit its extracted text, consent to provider processing, and receive job matching that accounts for both career direction and demonstrated experience. The CV is private local data, not a public repository asset.

## Scope

### Upload and lifecycle
- One active CV profile in the first release.
- PDF only; initial maximum 10 MB.
- Validate file signature and parseability; do not trust filename or browser MIME type.
- Generate a random server-side storage filename. Never use the original filename as a filesystem path.
- Store PDF and extracted text under a private local directory outside frontend static roots.
- Use local PDF text extraction (pypdf is a candidate; inspect project dependencies and test before adding).
- If the document is image-only or extracted text is too short, report that OCR is unsupported; do not silently proceed with an empty CV.
- Show extracted text to the user, allow editing, and require explicit consent before any provider call.
- Replace/delete must remove the prior PDF, extracted text, consent state, and CV-dependent cache.
- Preserve jobs, saved/applied/read state, and user preferences on CV deletion.
- Keep the original local filename for display only if needed; never send it to providers.

### Privacy boundary
- Do not send PDF bytes, filesystem path, original filename, email, phone, street address, or personal contact links to Jev or DeepSeek.
- Send only the user-approved extracted text after redacting contact PII.
- Retain professional evidence: role/company names, dates, education, projects, publications, skills, responsibilities, and measurable outcomes.
- Do not log CV text, extracted text, raw provider payloads, or PII.
- Do not return extracted text in general /api/state; expose it only through a dedicated local profile endpoint used by the preview/edit screen.
- Add the private CV directory to .gitignore; tests use synthetic fixtures, never the user's actual CV.
- Explain in UI that approved sanitized CV content is sent to TypeSafe Jev for matching and DeepSeek for explanations.
- No provider request until consent is explicitly saved.

## CV-aware matching contract

Career preferences and CV evidence are distinct:
- Preferences: desired role/work, preferred location, seniority, employment type, career direction.
- CV evidence: skills, roles, projects, research/publications, education, dates, achievements.

In JD mode, shared Jev state contains sanitized CV evidence once, preferences once, and candidate records. For each candidate submit:
- one Choice: strong / possible / not_relevant / insufficient_evidence;
- Score: overall fit, skill evidence, responsibility alignment, experience fit, career alignment.

The Score primitive accepts an ordered rubric with 2–10 levels. Use five ordered levels for this product. Map the expected ordered position/index (0–4) to a display score (0–100) by multiplying by 25. Preserve the raw provider result, probabilities, and confidence. Verify the exact response schema against the official provider contract before coding; do not assume an undocumented numeric field name.

Score is not hiring probability. Choice remains the canonical decision band. Score is for within-band ranking and diagnostic explanation. If Choice and overall Score conflict materially, or confidence is low, set needs_review.

No Python weighted average or second semantic scoring model. Python may validate outputs, enforce explicit hard constraints, normalize the documented ordered Score output, and persist it.

If no active CV or no consent, preserve preference-only matching and do not imply that CV evidence was evaluated.

## Explanation output

DeepSeek returns structured JSON per candidate:
- verdict: specific, actionable conclusion;
- evidence_pairs: 2–4 pairs with exact CV excerpt, exact JD excerpt, and why they align;
- score_breakdown: explain the Jev dimensions without recalculating them;
- gaps_and_risks: classify as not demonstrated in CV, partial evidence, explicit requirement gap, or unknown;
- role_reality: summarize actual responsibilities from the JD;
- career_relevance: distinguish qualification fit from fit with the user's stated direction;
- application_strategy: actual CV experiences/projects/research to emphasize, keywords to surface, and relevant interview preparation;
- caveats: missing/ambiguous evidence.

Validate candidate IDs, schema, and every quote against the sanitized CV or fetched JD. Drop unsupported quotes. DeepSeek may not alter Jev Choice, scores, confidence, or invent facts. Do not describe a skill as absent solely because the CV does not mention it.

## Suggested API shape

Use existing FastAPI patterns and inspect current state/preferences endpoints before deciding final names:
- POST /api/cv: multipart PDF upload; returns parse status and a profile identifier, not extracted text in shared state.
- GET /api/cv: local profile metadata and preview text for the dedicated CV screen.
- PUT /api/cv: update user-edited extracted text.
- DELETE /api/cv: remove active profile and invalidate dependent caches.
- POST /api/cv/consent: record explicit consent/version for sanitized provider use.

Use CSRF/origin and loopback protections consistent with existing app. Limit upload body before reading entire file. Ensure path traversal is impossible. Avoid exposing uploaded content via static file serving.

## UI acceptance
- Upload, parse, preview, edit, consent, replace, delete.
- Clear active/consent status.
- Clear message for scanned PDF / unsupported OCR.
- Explain which providers receive sanitized CV text.
- User can continue using TinyJobRadar without uploading a CV.
- A CV change visibly invalidates prior CV-based match results and triggers rematching only on the next explicit sync.

## Test cases
- valid text PDF;
- invalid PDF signature despite .pdf extension;
- oversized PDF;
- empty/image-only PDF;
- PII redaction;
- no provider call before consent;
- payload contains sanitized CV but no file bytes/path/contact details;
- replace/delete cleanup;
- CV hash changes cache key;
- job interaction state preserved;
- malicious filename/path traversal;
- no CV data in /api/state, logs, static assets, or Git.

## Implemented behavior (2026-11-29)

- The local API stores one random-named PDF and extracted text under `data/private/cv/` with owner-only directory/file permissions. It never uses the uploaded filename as a storage path. The whole `data/` tree is ignored by Git.
- `POST /api/cv` validates the PDF signature and parser output, caps uploads at 10 MB, and rejects near-empty or scanned/image-only PDFs with an OCR-unavailable message. Browser MIME type is not trusted.
- `GET /api/cv` is the dedicated local editor/preview endpoint. `/api/state` contains no CV profile, text, filename, or storage path. Provider payloads contain sanitized extracted text only after consent is saved for that exact content hash.
- PII sanitization removes a likely name-only first line, labelled names/addresses, email addresses, phone numbers, and LinkedIn/GitHub profile links. The UI shows the resulting preview. Users can edit the extraction; each edit or replacement clears consent and CV-dependent cached match fields. Deletion also removes both local files and clears CV-dependent match fields while preserving jobs and their saved/applied/read state.
- A CV hash is included in the cache key and match profile only when consent is active. With no active consent, Jev receives career preferences without CV evidence.
- The Jev request carries one Choice and five Score questions per candidate. The five dimensions are overall fit, skill evidence, responsibility fit, experience fit, and career alignment. Jev's overall Score is normalized by ×25; sub-scores are diagnostics, never averaged in Python. Choice remains canonical. Missing/low-confidence overall scores or a material Choice/overall-score conflict route Strong/Possible results to review.
- DeepSeek receives only Strong/Possible candidates plus sanitized CV evidence and Jev diagnostics. Python accepts CV/JD quotes only when they are source substrings. Displayed verdict, score interpretation, gap wording, and application advice are assembled from Jev's band and validated evidence; free-form DeepSeek claims are not displayed.
- The first-line name detector is heuristic; inspect the preview because some CV layouts can make a role heading look like a name. OCR and password-protected PDFs are not supported.

## Sanitizer and provider payload hardening (2026-11-30)

The sanitizer now removes names in a header sharing a line with a professional title, common Vietnamese/international phone formats, email, social profile links, and unlabelled portfolio domains in the CV header. Phone detection requires 9–15 digits, preserving date ranges, GPA, academic years, and years-of-experience evidence. The original PDF and extracted text remain local. Only sanitized extracted text may enter Jev/DeepSeek shared state after consent; no path or PDF binary is included.

The CV content hash participates in Jev and explanation fingerprints only when consent is active. Editing, replacement, deletion, or consent withdrawal invalidates CV-dependent results. Synthetic fixtures cover these safeguards; no real CV content is used in automated tests.
