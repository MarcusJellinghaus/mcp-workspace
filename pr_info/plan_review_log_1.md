# review-plan review log 1

## Round 1 — 2026-12-08

**Findings**:

pr_info/steps/step_10.md:67 — medium — Step 5 reads the destination with `abs.read_bytes()`, but only `ValueError` from render/hash (line 92) and `OSError` on write (line 82) become `failed`. An unreadable destination, which the issue lists as a `failed` dry-run case, would raise out of the worker thread and fail the whole call. Catch `OSError` on the read and make that item `failed`, and add a test.
pr_info/steps/step_10.md:90 — medium — `staged = index2.get(fold(rel)).mode == source_mode` raises `AttributeError` when `git add` refused the path. That happens for an exposed, gitignored, untracked `100755` destination under `core.fileMode=false`, which the issue says must give `staged: false` plus a warning. Handle a missing index entry as `False`, and add an apply_items test for that case.
pr_info/steps/step_10.md:54 — medium — Step 10 is one commit that covers case-spelling mapping, two filter-driver passes, render and round-trip, compare, mode detection, `decide`, write, chmod, staging, index confirmation, dry-run diff and capping, plus nine integration tests. That is too big for one TDD commit. Split it, e.g. compare plus dry run first, then the real-run write, chmod and staging.
pr_info/steps/step_9.md:69 — low — `elif chmod_needed or stage_needed` gives `mode_set` with no `overwrite` for a tracked POSIX destination under `core.fileMode=false` whose index mode matches the source but whose disk mode differs. Under the issue's Destination mode rule that mode matches, and "Same content and mode → `identical`". Decide which applies and state it.
pr_info/steps/step_10.md:80 — low — The Windows `core.fileMode=true` "mode 100755 not applied" warning fires for every `100755` source, including `identical`/`refused` items whose index mode is already `100755`. A tracked mode-only difference there still reports `mode_set` even though nothing is chmodded or staged. The issue says to report the mode as not applied.
pr_info/steps/step_5.md:20 — low — The new `fold_path` in `utils/git_paths.py` duplicates the existing `_folded` in `file_tools/path_utils.py:176`, which the issue names as the convention. Have `_folded` use `fold_path` so only one folding rule exists.
pr_info/steps/step_2.md:20 — low — `read_object_format` falls back to `"sha1"` on any unexpected output and doesn't say what happens on rc != 0. The issue makes a failing workspace `rev-parse` a whole-call error (step 5 line 43 claims this), and a silent `"sha1"` fallback would hide a SHA-256 mismatch. Specify: raise `ValueError` on rc != 0.
pr_info/steps/step_11.md:25 — low — Test files don't mirror the modules they test. `tests/toolset/test_copy_reference_files.py` tests `reference_copy.py`. `test_reference_copy_decide.py` and `test_reference_copy_run.py` both test `_reference_copy_run.py`. `test_ref_snapshot_entry.py`/`test_ref_snapshot_ref.py` sit beside the existing `test_ref_snapshot.py`. If these splits are on purpose (file size), say so in the plan.

**Decisions**:

tasks

- pr_info/steps/step_10.md (~line 67): in step 5, catch OSError from `abs.read_bytes()` on the destination and mark that item `failed`, as the issue requires for an unreadable destination in dry run. Add a test step for an unreadable destination that gives `failed` without aborting the call.
- pr_info/steps/step_10.md (~line 90): treat a missing index entry (`index2.get(fold(rel))` returns None, because `git add` refused the path) as `staged = False` and emit the warning the issue requires. Add an apply_items test for an exposed, gitignored, untracked `100755` destination under `core.fileMode=false`.
- pr_info/steps/step_10.md: split step 10 into at least two TDD steps, each with its own tests and commit. First: case-spelling mapping, filter passes, render/round-trip, compare and dry-run diff/capping. Second: the real-run write, chmod, staging and index confirmation. Renumber the later steps and their references.
- pr_info/steps/step_9.md (~line 69): follow the issue's Destination mode rule. A tracked destination under `core.fileMode=false` whose index mode matches the source counts as a matching mode, so same content gives `identical`, not `mode_set`. Fix the `decide` branch and state this case in the step's tests.
- pr_info/steps/step_10.md (~line 80): emit the Windows `core.fileMode=true` 'mode 100755 not applied' warning only for items whose mode would actually change. Report a tracked mode-only difference there as not applied, as the issue says, not as `mode_set`.
- pr_info/steps/step_5.md (~line 20): make `_folded` in `file_tools/path_utils.py` call the new `fold_path` from `utils/git_paths.py` (or reuse `_folded`) so only one folding rule exists.
- pr_info/steps/step_2.md (~line 20): make `read_object_format` raise ValueError when rc != 0 or the output is not `sha1`/`sha256`. Drop the silent `sha1` fallback, keep it consistent with the whole-call error in step 5, and add tests for both cases.

**Changes**:

applied
applied
applied
applied
applied
applied
applied
applied

## Round 2 — 2026-12-08

**Findings**:

pr_info/steps/step_10.md:83 — medium — Step 8 says to "put a mode difference in `reason`", but `decide()` (step 9) already sets `reason`: `a real copy needs overwrite=True`, the read-only text, or `exists and differs (mode …)`, and the dry-run `needs_overwrite` path replaces that last one. The plan doesn't say how the reasons combine. So either the mode difference that acceptance criterion 5 requires is lost, or the exact `read-only — a real copy would be refused` reason that criterion 7 checks is overwritten. Specify one rule, e.g. the mode difference goes in item `notes`, or the reason strings are joined in a fixed order.
pr_info/steps/step_11.md:40 — low — When staging fails (gitignored path refused by `git add`, or a safecrlf error) for an untracked, same-content item whose only action was staging (Windows, `core.fileMode=false`, no chmod), the item keeps outcome `mode_set` even though the index check shows nothing changed. The issue says `mode_set` only "if the mode was changed or staged, else `identical`". State whether the outcome is downgraded after the index check.
pr_info/steps/step_8.md:92 — low — The "ref appears after the forced fetch" test can't tell the forced fetch from the first one. `read_sources` calls `fetch_if_stale` first, and that also calls the mocked `fetch_origin` when no fetch record exists. A mock that creates the tag on any call makes the tag resolve on the first attempt. Make the mock create the tag only on its second call, or seed a fresh fetch record first.

**Decisions**:

tasks

- pr_info/steps/step_10.md (~line 83): define one rule for how the mode difference is reported next to `decide()`'s reason. Put the mode difference in the item's `notes` and leave `reason` unchanged, so the exact `read-only — a real copy would be refused` reason (criterion 7) is kept. Add tests that check both criterion 5 (mode difference reported) and criterion 7 (exact reason) on an item that has both.
- pr_info/steps/step_11.md (~line 40): after the index check, change the outcome from `mode_set` to `identical` when nothing was chmodded and staging didn't take effect (index mode unchanged, e.g. `git add` refused a gitignored path or hit a safecrlf error). This follows the issue's rule: `mode_set` only if the mode was changed or staged. Add a test for that case.
- pr_info/steps/step_8.md (~line 92): make the 'ref appears after the forced fetch' test tell the two fetches apart. The mocked `fetch_origin` should create the tag only on its second call, or the test should seed a fresh fetch record so `fetch_if_stale` skips the first fetch. Assert that the forced fetch is the call that made the ref resolve.

**Changes**:

applied
applied
applied
applied

## Round 3 — 2026-12-08

**Findings**:

pr_info/steps/step_10.md:57 — medium — On Windows, the untracked-destination spelling step calls `os.listdir(parent)`, but the plan doesn't say what happens when the parent directory doesn't exist yet. That is the main use case: copying into a new `tools/` folder. The call raises `FileNotFoundError`, which is outside the read-`OSError`/render-`ValueError` handling, so the whole call fails in both dry and real runs. Acceptance test 1 would hit this on the Windows CI agents. Fix: when the parent is missing, use `rel` as given.

**Decisions**:

dismiss

**Changes**:

dismiss
