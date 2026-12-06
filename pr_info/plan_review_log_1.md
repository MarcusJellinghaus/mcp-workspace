# review-plan review log 1

## Round 1 — 2026-12-06

**Findings**:

`pr_info/steps/step_1.md:60` — medium — The pseudocode passes `O_RDWR|O_CREAT|O_BINARY` to `os.open` unconditionally. `os.O_BINARY` exists only on Windows, so the code raises AttributeError and fails mypy on Linux. CI runs only on Ubuntu, while local runs on Windows would pass and hide the bug. Specify `getattr(os, "O_BINARY", 0)`, the way `traffic_log._append` already does.
`pr_info/steps/step_6.md:108` — medium — No test covers `_save_fetched_keeping_parents` after it gains `loaded`. Nothing checks that a label written to disk since the load wins on the duplicate-protected path or on the API-failure path. Nothing checks that a lock failure on those paths skips the save without raising. The issue's acceptance criteria name both paths for the conflict rule and the lock-failure rule, but steps 6 and 7 only test `merge_into_cache_file` directly, `refresh_issue_in_cache`, and the normal step-6 save. An implementer who passes the wrong snapshot (e.g. `issues_snapshot`) would go undetected.

**Decisions**:

tasks

- In pr_info/steps/step_1.md:60, change the os.open flags from O_RDWR|O_CREAT|O_BINARY to os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), matching traffic_log._append, so the code runs and passes mypy on Linux.
- In pr_info/steps/step_6.md (around line 108), or in step 7 if that fits better, add tests for _save_fetched_keeping_parents with the new `loaded` parameter. (a) On the duplicate-protected path, a label written to disk after the load must survive the save. (b) On the API-failure path, a label written to disk after the load must survive the save. (c) On both paths, a lock-acquisition failure must skip the save without raising. Each test must fail if the wrong snapshot is passed as `loaded`, for example issues_snapshot.

**Changes**:

applied
applied
applied
