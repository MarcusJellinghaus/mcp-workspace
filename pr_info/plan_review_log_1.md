# review-plan review log 1

## Round 1 — 2026-12-21

**Findings**:

pr_info/steps/step_4.md:28 — medium — The size check comes after the `max_result_lines` check. At defaults the `max_result_lines` budget is 24,000 characters, below the 30,000 limit, so a match too large for the result limit is labelled `max_result_lines`. This includes the step's own `context_lines=200` test. The hint then says `max_result_lines=400 returns more match text`, but raising it cannot help, which breaks the issue rule that limits are named only when that parameter, not the size limit, caused the cut. Fix: check `chars_used + len(context) > RESULT_CHAR_LIMIT` before the `max_result_lines` check.

pr_info/steps/step_4.md:61 — medium — The `context_lines=200` test (first match does not fit) asserts only that the `context_lines=0` hint is present. It should also assert that no `max_result_lines=` hint appears. Without that, the wrong hint above goes uncaught.

pr_info/steps/step_6.md:57 — medium — In files mode, `summarize(counts, output="files", ...)` receives `scan.counts`, which counts matches per file. `summary.md:82-83` and step 6's own DATA say folder counts are file counts in `output="files"`. Neither the HOW (`step_6.md:44`) nor the ALGORITHM converts them to `{p: 1}`, so `folders` would carry match counts.

pr_info/steps/step_6.md:73 — low — The test "2,000 files flat in one folder, size cut → only the fallback hint" does not raise `max_results`. At the default of 50, `max_results` cuts the result first, so a `max_results=` hint appears and the fallback hint does not. The test needs `max_results=5000`, as in the test on line 71.

pr_info/steps/step_5.md:47 — low — For the issue's example caller glob `src/**`, the last segment is `**`, so the candidate becomes `/src/pkg/**/**`. Its pathspec behaviour is unverified, and if it is dropped, the step 5 test on line 70 fails. Map a last segment of `**` to `*`, or add this case to the planned scratch probe.

pr_info/steps/summary.md:91 — low — The fallback hint "a more specific pattern narrows the result" cannot be pasted as a parameter change. For `output="files"` cut by size with all files in one flat folder, it is the only hint. The issue's Done-when requires at least one concrete narrowing hint in every truncated content-search result.

pr_info/steps/summary.md:119 — low — The new test files go against the "tests mirror source structure" principle. `test_search_limits.py` mostly tests `search.py` behaviour through `search_paths` (steps 1–4), and `test_search_hints.py` has no matching source module. Name them after what they test, e.g. `test_search_paths_limits.py`, or put the pure helper tests in `test_search_limits.py` and the end-to-end engine tests elsewhere.

**Decisions**:

tasks

- pr_info/steps/step_4.md:28 — In the ALGORITHM/HOW, move the size check (`chars_used + len(context) > RESULT_CHAR_LIMIT`) before the `max_result_lines` check. A match that exceeds the result size limit must be labelled as a size cut, not a `max_result_lines` cut, so no `max_result_lines=` hint is emitted for it.
- pr_info/steps/step_4.md:61 — Extend the `context_lines=200` test (first match does not fit). Besides asserting the `context_lines=0` hint is present, it must also assert that no `max_result_lines=` hint appears in the output.
- pr_info/steps/step_6.md:44/57 — In the HOW and ALGORITHM for `output="files"`, specify that per-file match counts are converted to file counts (`{p: 1 for p in scan.counts}`) before calling `summarize`. Folder counts must be file counts, as summary.md:82-83 and step 6's DATA state. Add or adjust a test that asserts folder counts equal file counts in files mode when files have multiple matches.
- pr_info/steps/step_6.md:73 — In the test '2,000 files flat in one folder, size cut → only the fallback hint', pass `max_results=5000`, as the line 71 test does, so the size limit, not `max_results`, causes the cut.
- pr_info/steps/step_5.md:47 — When building the narrowing glob candidate, map a caller-glob last segment of `**` to `*` so `src/**` yields `src/pkg/**/*` (not `src/pkg/**/**`). Add this case to the planned scratch probe, and keep the line 70 test covering the `src/**` example.
- pr_info/steps/summary.md:119 (and the steps that create these files) — Rename the new test files to match what they test. Put the end-to-end `search_paths` limit/truncation tests in `test_search_paths_limits.py`. Keep the pure helper tests in a file named after the helper module they exercise. Update every step reference to the old names.

**Changes**:

applied
applied
applied
applied
applied
applied
applied

## Round 2 — 2026-12-21

**Findings**:

pr_info/steps/step_4.md:43 — medium — The scan's size stop counts only the raw `len(context)`. It ignores the per-entry `file`/`line`/indent overhead, so empty or short matching lines (pattern `^$` or `^`) with a raised `max_results` never reach it. Collection then runs up to `max_results` entries, and `fit_prefix` runs about 17 pure-Python `json.dumps(indent=2)` passes over a list that can hold 100k entries. That contradicts the claim at `summary.md:32-35` that the stop "bounds memory and fitting cost when the parameters are raised". Fix: add a per-match overhead (path length plus a fixed constant) to the size-check tally. The tally stays a lower bound of the JSON size. Also add a test with empty matching lines and `max_results=100_000`.
pr_info/steps/step_3.md:73 — low — When the first match alone exceeds the `max_result_lines` budget, the hint `max_result_lines=<2N>` can still be too small: with N=1 and a 550-character line, 240 characters still don't fit. The issue requires each hint to be something the caller can act on. Fix: suggest at least `ceil((chars_used + len(context)) / 120)`, or `2N` if that is larger, and assert the suggested value in the "first match larger than the budget" test (`step_3.md:102`).

**Decisions**:

tasks

- pr_info/steps/step_4.md:43 — Make the scan's size-stop tally count a per-match overhead as well as `len(context)`: the path length plus a fixed constant for the `file`/`line`/indent JSON overhead. The tally must stay a lower bound of the serialized JSON size. Update summary.md:32-35 if needed so the bounding claim matches. Add a test with empty matching lines (pattern `^$` or `^`) and `max_results=100_000` that asserts the scan stops early on size instead of collecting up to `max_results` entries.
- pr_info/steps/step_3.md:73 — When the first match alone exceeds the `max_result_lines` budget, compute the suggested value as `max(2N, ceil((chars_used + len(context)) / 120))` so the hinted value actually fits the match. In the 'first match larger than the budget' test (step_3.md:102), assert the exact suggested `max_result_lines=` value.

**Changes**:

applied
applied
applied

## Round 3 — 2026-12-21

**Findings**:

`pr_info/steps/step_2.md:52` — medium — Unlike content mode, glob-only collection has no size-based cutoff. With a raised `max_results`, `file_result["files"]` can hold up to `max_results` paths, for example 100k. `result_size` then runs and `fit_prefix` makes about 17 full `json.dumps(indent=2)` passes over that list. This repeats the unbounded fitting cost that round 2 fixed for content mode. Fix: before fitting, cut `files` to a lower-bound prefix, adding `len(path) + <per-entry JSON overhead>` per path until the total exceeds `RESULT_CHAR_LIMIT`.

**Decisions**:

dismiss

**Changes**:

dismiss
