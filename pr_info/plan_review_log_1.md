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

## Round 2 — 2026-12-06

**Findings**:

`pr_info/steps/step_7.md:119` — medium — The "no network while locked" test only checks manager methods. It misses the newly-blocked search that runs on every incremental refresh: `reread_newly_blocked_issues` calls `search_issues_advanced(issue_manager._github_client, …)` (`cache_dependencies.py:156`). The issue's acceptance criterion needs every network call checked. Also patch `cache_dependencies.search_issues_advanced` (or the client's search) to assert the flag is off.
`pr_info/steps/step_6.md:155` — medium — The API-failure case sets `last_checked` outside the duplicate window, but the fixture does not stop a full refresh from becoming due. If `last_full_refresh`, `updates_covered_through` or `version=3` is missing or old, `full_refresh_will_run` drops cached issue `n` from step 2's `to_fetch` (`cache.py:561-565`). Then `get_issue` is never called, and tests 9 and 10 can't tell the right snapshot from the wrong one. State that the fixture needs a recent `last_full_refresh`, an `updates_covered_through` cursor and `version: 3`.

**Decisions**:

tasks

- In pr_info/steps/step_7.md (around line 119), extend the 'no network while locked' test so it also patches cache_dependencies.search_issues_advanced, the search that reread_newly_blocked_issues runs on every incremental refresh (cache_dependencies.py:156). The patch must assert that the lock-held flag is off whenever the search is called, the same check the test already applies to the manager methods.
- In pr_info/steps/step_6.md (around line 155), state that the fixture for the API-failure tests (tests 9 and 10) must hold a recent last_full_refresh, an updates_covered_through cursor and version: 3. This stops full_refresh_will_run from dropping cached issue n from to_fetch (cache.py:561-565). Also state that the test asserts get_issue was called for issue n, so the snapshot check actually runs.

**Changes**:

applied
applied
applied

## Round 3 — 2026-12-06

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
