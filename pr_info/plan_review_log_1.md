# review-plan review log 1

## Round 1 — 2026-12-18

**Findings**:

pr_info/steps/step_3.md:11 — high — The precondition caps `tools/traffic_log_report.py` at 750 lines and stops with `.blocked.txt` if it doesn't fit. The file is 491 lines today, and step 3 adds roughly 250 (new parse branch, `Window` rewrite, `new_windows`, `flag_windows`, `selection_bounds`, `has_rate_data`/`process_key`/`window_length`, the new report sections and host/token tables, a longer docstring). That makes a stall at step 3 likely. Name a split fallback instead, e.g. window logic in `tools/traffic_log_windows.py` with its own mirrored test file.
pr_info/steps/step_3.md:55 — medium — The plan doesn't say what happens when `--command`/`--filter` leave `ranked` empty but `all_lines` isn't. The current `main` returns 1 with "No matching lines". The new `report()` would crash: `hours_between(lines[-1])`, `max(buckets.values())` on an empty Counter, and `table()` dividing by `total=0`. Specify the behaviour: windows printed and rankings skipped, or exit 1.
pr_info/steps/step_3.md:47 — medium — `selection_bounds` decides `partial`, which in turn excludes windows from the 90 % check. It has no unit test in the tests section (lines 85–109), and the plan doesn't say its datetimes must be timezone-aware. `Line.ts` and `fromtimestamp(reset, UTC)` are aware, so a naive local-midnight bound raises TypeError when compared. Require aware bounds and add tests for `--last`, `--days`/`--all` and the end bound `now`.
pr_info/steps/step_1.md:58 — medium — The README edit only replaces the sentence at README.md:148. The separate sentence at README.md:176, "A failed write skips the line and never affects the request.", stays as it is. The issue explicitly asks to correct it, and keeping it duplicates the new text without the warning. Delete or reword it in step 1.

**Decisions**:

tasks

- In pr_info/steps/step_3.md (precondition near line 11), replace the stop-with-.blocked.txt outcome with a named split fallback: if tools/traffic_log_report.py would exceed 750 lines, move the window logic (Window, new_windows, flag_windows, selection_bounds, window_length and related helpers) into tools/traffic_log_windows.py, with its own mirrored test file.
- In pr_info/steps/step_3.md (around line 55), specify what happens when --command/--filter leave `ranked` empty while `all_lines` is non-empty. Keep the current behaviour: print 'No matching lines' and return 1 before report() runs, so hours_between, max() on an empty Counter and table() with total=0 are never reached. Add a test case for this path to the tests section.
- In pr_info/steps/step_3.md (selection_bounds, around line 47), state that selection_bounds returns timezone-aware (UTC) datetimes so they compare against Line.ts and fromtimestamp(reset, UTC). Add unit tests for selection_bounds to the tests section (lines 85–109) covering --last, --days, --all, and the end bound `now`.
- In pr_info/steps/step_1.md (around line 58), extend the README edit to also delete or reword the sentence at README.md:176 ('A failed write skips the line and never affects the request.') so it agrees with the corrected text at README.md:148, as the issue requires.

**Changes**:

applied
applied
applied
applied
applied

## Round 2 — 2026-12-18

**Findings**:

Review only; no plan files changed.

pr_info/steps/step_3.md:78 — medium — `flag_windows` checks `explained > 1` and `explained < min/100`, but step_3.md:36 makes `explained` `None` when `spent == 0`. A new-format window with `max(used) == 0` is possible, for example one holding only non-counting responses such as 304s. Comparing `None` raises `TypeError` and crashes the whole report. The plan should say to skip both flags when `explained is None`, and add a parametrized case to the `flag_windows` tests.
pr_info/steps/step_3.md:45 — low — `heuristic_windows` sets `end = start + window_length(resource)`, but the plan doesn't say whether the open-window cutoff stays at the existing `WINDOW_LENGTH` (1 h 1 min) or uses `window_length`. `WINDOW_LENGTH` is also missing from the split list at step_3.md:11. The plan should name which constant the heuristic uses, so `WINDOW_LENGTH` isn't left as an unused or duplicate constant.

**Decisions**:

tasks

- In pr_info/steps/step_3.md (flag_windows, around line 78), say that flag_windows skips both the `explained > 1` and the `explained < min/100` checks when `explained is None` (spent == 0, per line 36). Add a parametrized flag_windows test case for a new-format window with max(used) == 0, for example only 304 responses, and assert it is not flagged and raises nothing.

**Changes**:

applied
applied

## Round 3 — 2026-12-18

**Findings**:

`pr_info/steps/step_3.md:47` — medium — `selection_bounds` uses only the first and last file dates. With `--date` values that skip days (or `--days N` across days with no file), a window that runs past midnight into an unselected day is not marked `partial`. Its lines from that day are missing, so the explained share drops and the window can wrongly get `<90%`. Fix: build the bounds per selected day, or mark windows partial when they run into a day whose file was not selected.

**Decisions**:

dismiss

**Changes**:

dismiss
