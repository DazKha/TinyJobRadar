# Job freshness and posting dates

Job identity and user interaction state remain unchanged: canonical posting URLs identify jobs, `first_seen` records first discovery, `last_seen` records the latest discovery, and `is_new` continues to mean unread. Posting freshness is derived from source-reported dates and is a separate concept.

## Stored date evidence

SQLite stores the posting date, original source value, provenance, and confidence separately from discovery timestamps. It also stores an optional source-reported `dateModified` and provenance. Extraction accepts structured ATS fields, Schema.org `JobPosting.datePosted` / `dateModified`, and explicit visible labels such as “Date posted” or “Posted on”. Search result timestamps, crawler timestamps, HTTP fetch time, and `first_seen` are never used as posting dates.

The supported source provenance labels are `ats_api`, `schema_date_posted`, and `visible_text`; high/medium confidence source dates are eligible for recency filtering. Unsupported, ambiguous, future, or low-confidence dates stay in the unknown-date group.

## Freshness labels and filtering

- **New**: reliable posting date within the last 7 days. Discovery time cannot make a job New.
- **Posted recently**: reliable posting date within 30 days but older than 7 days.
- **Recently updated**: source-reported update within 7 days; this label does not make an older posting eligible for the default 30-day posting filter.
- **Stale**: reliable posting date more than 30 days old.
- **Newly discovered · date unavailable**: unknown posting date first seen within 30 days.
- **Date unavailable**: no reliable posting date and not recently discovered.

The UI defaults to postings from the last 30 days and shows unknown-date jobs in a separate, explicit group. “Any time” includes reliable historic postings. Unknown-date records do not pass a date-window filter; users can include them through the separate toggle.

Date-only values preserve their calendar date. ISO timestamps with offsets normalize to UTC. The app does not infer dates from unlabelled text or use `last_seen` as freshness evidence.
