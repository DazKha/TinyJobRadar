# Two-minute demo

1. **Show the problem.** Open Discover with a completed live batch. Explain how JobRadar collects public openings from company pages and recruitment boards in one feed.
2. **Show TinyFish working.** Open Watchlist and select **Sync source** for Mozilla. Open Sync history to show progress, then point to a completed run with its elapsed time and remote run ID. Use the completed history for the rest of the demo while the new run is pending.
3. **Show the user workflow.** Search for a role, open its source link, save the job, and mark it applied. Show both state views. Explain that the recorded repeat run returned the same 60 URLs and created zero new records.
4. **Show the engineering trade-off.** Open the benchmark. Both TinyFish and the configured browser matched the reference snapshot. The browser was faster and required per-site extraction mappings. TinyFish used one reusable goal.

A preloaded live run works well for a recording with a tight time limit. Use Demo mode if you need to present offline, and call out the simulated data label.

## Suggested CV bullets

- Built a local-first job discovery app with React, TypeScript, FastAPI, SQLite, and TinyFish Web Agent. Streamed progress and validated structured job records across three public sources using one extraction template.
- Verified 60 live job URLs against a reviewed reference snapshot and ran a second sync with zero duplicate inserts and saved, applied, and read state preserved.
- Benchmarked indexed search, static HTTP, Chromium, and TinyFish across three sites and documented the accuracy, latency, and source-specific implementation trade-offs.
