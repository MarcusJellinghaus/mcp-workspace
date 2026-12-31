# Step 8: delete `get_issue`, release note

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_8.md`. Implement step 8
> only, in the order given. Keep the change minimal. Run the project's checks and
> leave them green. One commit.

## Order

1. **Confirm the log counts while `get_issue` still exists.** Write a temporary
   test `.scratch/test_probe_536_logs.py` that uses a real `IssueManager` over a
   mocked repository and counts ERROR records of `get_issue` and `find_issue` for:
   404, 500, network error, inaccessible repository, 401, 403, rate limit,
   transferred issue. Run it, then delete the file. If it cannot be run, write
   one line to `pr_info/.blocked.txt` and stop.
2. Switch the remaining tests.
3. Delete `get_issue`.
4. Fix docstrings and comments, write the release note from the measured counts.

## WHERE

- `github_operations/issues/manager.py`: delete `get_issue`
- `github_operations/issues/issue_reads_mixin.py`: docstrings and comments that
  name `get_issue` (keep the reason `find_issue` does not call
  `get_issue_or_raise`; drop the `get_issue` one)
- `docs/release-notes.md`

## WHAT / HOW / ALGORITHM

No new functions or logic. `create_empty_issue_data` stays in use by the writes.

## DATA

Release note, a new top section "IssueManager.get_issue removed (#536)":

- Removed; use `find_issue` or `get_issue_or_raise`.
- Cache fix: a failed read keeps the cached issue; a missing one is now also
  dropped by the re-read path.
- `github_issue_edit`: "could not be read" text.
- Log changes of the issue read (correct them if the probe differs):
  - missing: two ERRORs → none; 5xx/network: two → one
  - `transition_issue_label`: stays at two in both cases
  - inaccessible repository: three → two with `find_issue`
  - 401, 403, rate limits: three → one; transferred: two → one (with `find_issue`)
  - new WARNING for a failed read: `_fetch_issue_data`,
    `_put_back_session_issues` (was INFO), `_fetch_additional_issues` (was none)
  - `_reread_keys`: failed read, only the WARNING text changes; missing issue
    becomes INFO

## TESTS

- `issues/test_raising_reads.py`: delete only `test_get_issue_404_returns_empty`,
  `test_get_issue_unreachable_returns_empty`,
  `test_get_issue_rate_limit_propagates`; fix class and test docstrings.
- `issues/test_manager.py`, `issues/test_manager_base_branch.py` (including the
  `"get_issue"` parametrize value and helper): use `get_issue_or_raise`.
- `issues/test_manager_issue_reads.py`: docstring.
- `issues/test_manager_integration.py`,
  `github_operations/test_github_dependencies_integration.py`: use
  `get_issue_or_raise`. Edit only; they need GitHub.

Finally search `src/` and `tests/` for `get_issue\b`: only PyGithub
`repo.get_issue` / `_repository.get_issue` uses and test names about them remain.

Slow or integration tests: `git_integration`,
`tests/github_operations/issues/test_manager.py`.
