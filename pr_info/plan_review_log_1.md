# review-plan review log 1

## Round 1 — 2026-12-02

**Findings**:

pr_info/steps/step_2.md:83 — medium — The step 2 tests cover only `updated`, detached HEAD and non-repository. Step 2 also implements the `up_to_date` branch (including the local-only count), `diverged`, `blocked`, `no_origin_branch` and the full-ref lookup, but no step 2 test drives any of them. That breaks TDD for this commit, and `branches.py`'s contract is then tested only through the tool in `tests/toolset/` (planning principle: tests mirror src). Add one parametrized library test, or at least `diverged`, `blocked` and `up_to_date` with local commits.
pr_info/steps/step_3.md:132 — low — Cases 3 and 10 need a local tracking branch (`feature`, `gone`) in `origin_clone` under the "no manual git fetch" rule. The plan doesn't say how to set it up, for example by creating the branch in `origin_clone` and pushing it with `-u` before the second clone changes or deletes it.
pr_info/steps/step_3.md:36 — low — The `do_git_branch` docstring (Args/Returns: `Switched to <name>`, `Created ...`, `Error: <reason>`) isn't in step 3's update list. Its Args need `update`, and its Returns need the `<Switched to|Already on> <name>; ...` and `Error: <switched to|already on> <name>, but not updated: ...` lines. Today only the tool docstring is covered.
pr_info/steps/summary.md:49 — low — `FastForwardResult` is added to `core.py` but not to `git_operations/__init__.py` imports/`__all__`, while every other result TypedDict there (e.g. `RemoteBranchesResult`, `CommitResult`) is exported.

**Decisions**:

tasks

- In pr_info/steps/step_2.md (around line 83), add library-level tests to step 2 in the mirrored tests/ location for branches.py. Use one parametrized test that drives `up_to_date` (including the local-only commit count), `diverged`, `blocked` and `no_origin_branch`, and that exercises the full-ref lookup. These go alongside the existing `updated`, detached HEAD and non-repository cases.
- In pr_info/steps/step_3.md (around line 132), say how cases 3 and 10 set up the local tracking branches (`feature`, `gone`) in `origin_clone` without a manual git fetch. Create the branch in `origin_clone` and push it with `-u`, then have the second clone change it (case 3) or delete it (case 10).
- In pr_info/steps/step_3.md (around line 36), add the `do_git_branch` docstring to step 3's update list. Its Args must document `update`. Its Returns must add the `<Switched to|Already on> <name>; ...` success form and the `Error: <switched to|already on> <name>, but not updated: ...` error form.
- In pr_info/steps/summary.md (around line 49) and the step that adds `FastForwardResult` to core.py, add `FastForwardResult` to the imports and `__all__` in `git_operations/__init__.py`, the same way the other result TypedDicts such as `RemoteBranchesResult` and `CommitResult` are exported.

**Changes**:

applied
applied
applied
applied
applied

## Round 2 — 2026-12-02

**Findings**:

pr_info/steps/step_3.md:61 — medium — The new `switch_branch` hint tells the caller to use `git_branch(update=True) fetches first`. A call that already passed `update=True` and names a branch on neither side gets that same advice right after its own fetch, which is a contradiction. No integration case covers this (cases 1–15 never use an unknown name with `update=True`). Add a case asserting the exact line, and word the hint so it doesn't tell an `update=True` caller to retry with `update=True`.
pr_info/steps/step_1.md:36 — low — Adding `fetch_origin_pruned` leaves the `origin_fetch.py` module docstring wrong: it says "Fetch a reference project's `origin`, retrying once", but the new helper fetches the workspace, with `--prune` and no retry. Step 1 must update that docstring as well.

**Decisions**:

tasks

- In pr_info/steps/step_3.md (around line 61), change the `switch_branch` not-found hint so a caller that already passed `update=True` is not told to retry with `git_branch(update=True)`. Either word it conditionally or drop the retry advice when the fetch has already run. Also add an integration case that calls `git_branch` with `update=True` and a branch name that exists neither locally nor on origin, and asserts the exact returned line.
- In pr_info/steps/step_1.md (around line 36), add an update to the `origin_fetch.py` module docstring to step 1. The docstring must also cover the new `fetch_origin_pruned` helper, which fetches the workspace's origin with `--prune` and does not retry, alongside the existing retrying fetch for reference projects.

**Changes**:

applied
applied
applied

## Round 3 — 2026-12-02

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
