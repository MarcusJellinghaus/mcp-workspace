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

## Round 2 — 2026-12-07

**Findings**:

`pr_info/steps/step_4.md:93` — low — `test_get_branch_diff_detached_head_returns_empty` can never fail. It detaches at the initial commit and diffs against `"main"`. If `main` exists, `main...HEAD` is empty; if the default branch is `master`, the "no such branch" path returns `""`; and any exception is caught and returns `""`. So it does not guard the detached-HEAD behaviour that Decision 4 says to keep. Detach at a feature commit while the base branch exists, so that skipping the detached check would produce a non-empty diff.
`pr_info/steps/step_4.md:103` — low — The MagicMock spec only makes `repo.remotes` iterate to an `origin` remote. `_branch_diff` reads `repo.remotes.origin.refs`, which is a separate mock attribute, so the spec as written leaves the fallback unreachable. Name both `repo.remotes.origin.refs` and the `.name` assignment after construction (`MagicMock(name=...)` does not set `.name`).
`pr_info/steps/step_4.md:113` — low — The `git_integration` open-count test is added to `tests/git_operations/test_compact_diffs.py`, whose module docstring says "all synthetic string inputs, no git repos". Either update that docstring in this step or put the test in `tests/git_operations/test_compact_diffs_integration.py`.
`pr_info/steps/step_5.md:54` — low — "Other tests unchanged" leaves the inline feature-branch setup from step 4's open-count tests in place, next to the new `_add_feature_commit` / `feature_repo` helpers that do the same thing. Introduce the helper in step 4, or have step 5 switch `test_get_branch_diff_opens_repo_once` to `feature_repo`.

**Decisions**:

tasks

- In pr_info/steps/step_4.md (around line 93), change the test_get_branch_diff_detached_head_returns_empty setup so the test can fail. Create a feature commit on top of the base branch and make sure the base branch exists under the name passed to get_branch_diff. Detach HEAD at that feature commit, then assert the result is empty. The setup must be such that, without the detached-HEAD check, the diff would be non-empty.
- In pr_info/steps/step_4.md (around line 103), fix the MagicMock spec so the remote-fallback path can be reached. Configure repo.remotes.origin.refs explicitly, not just iteration over repo.remotes. Set each mock's .name by assignment after construction, not via MagicMock(name=...).
- In pr_info/steps/step_4.md (around line 113), put the git_integration open-count test for get_compact_diff in tests/git_operations/test_compact_diffs_integration.py, not in tests/git_operations/test_compact_diffs.py. That module's docstring says it uses synthetic inputs and no git repos.

**Changes**:

applied
applied
applied
applied

## Round 3 — 2026-12-07

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
