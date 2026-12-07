# review-plan review log 1

## Round 1 — 2026-12-07

**Findings**:

`pr_info/steps/step_2.md:6` — medium — The TDD red phase is unsafe. Until `clone_repo` is changed, patching `core._NoGcRepo.clone_from` does not intercept the base-class `git.Repo.clone_from` that `remotes.py:87` calls. "Confirm they fail" therefore runs a real clone of `https://github.com/org/repo.git` in `test_clone_success` / `test_clone_into_empty_existing_dir`, with no `GIT_TERMINAL_PROMPT=0` / `GCM_INTERACTIVE=never`. On a headless Windows agent that can wait on a credential prompt or reach the network. The red check should avoid running real clones, for example by not running these tests before the implementation lands.
`pr_info/steps/step_4.md:73` — medium — No test covers Decision 4 itself (one repo open per `get_branch_diff` / `get_compact_diff` call). All the planned tests also pass if helpers still reopen the repo; only the MagicMock `_branch_diff` test fails first. A test that counts `_close_repo_safely` calls (as `tests/git_operations/test_ref_snapshot.py` does) should assert 1 open per `get_branch_diff` call and 1 per `get_compact_diff` call.
`pr_info/steps/step_4.md:75` — low — `test_not_a_repository_returns_empty` and `test_local_branch_error_falls_back_to_remote` are planned with no marker, but the plan doesn't say where they go. `test_diffs.py` marks its whole `TestDiffOperations` class `git_integration`, so they must be module-level functions or go in a new unmarked class.
`pr_info/steps/step_4.md:76` — low — The `get_compact_diff` case of the not-a-repository test is placed in `tests/git_operations/test_diffs.py`. Tests mirror source structure, so it belongs in `tests/git_operations/test_compact_diffs.py`.

**Decisions**:

tasks

- In pr_info/steps/step_2.md (around line 6), make the TDD red phase safe. Do not run test_clone_success or test_clone_into_empty_existing_dir before the clone_repo change lands. Alternatively, have those tests also patch git.Repo.clone_from so that no real clone of https://github.com/org/repo.git can run. State explicitly which tests are confirmed failing in the red phase.
- In pr_info/steps/step_4.md (around line 73), add a planned test for Decision 4. Count _close_repo_safely calls, following the pattern in tests/git_operations/test_ref_snapshot.py. Assert exactly one repo open/close per get_branch_diff call and exactly one per get_compact_diff call.
- In pr_info/steps/step_4.md (around line 75), say where test_not_a_repository_returns_empty and test_local_branch_error_falls_back_to_remote go. Make them module-level functions or put them in a new unmarked class, outside the git_integration-marked TestDiffOperations class in tests/git_operations/test_diffs.py.
- In pr_info/steps/step_4.md (around line 76), move the planned get_compact_diff not-a-repository test from tests/git_operations/test_diffs.py to tests/git_operations/test_compact_diffs.py, so the tests mirror the source structure.

**Changes**:

applied
applied
applied
applied
applied
