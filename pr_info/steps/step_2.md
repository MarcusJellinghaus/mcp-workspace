# Step 2 — `CIResultsManager.get_latest_ci_status`: `islice` for consistency

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_2.md`).
> This is a one-line consistency change, and the existing tests cover it.
> Make all checks pass and produce exactly one commit.

## WHERE

`src/mcp_workspace/github_operations/ci_results_manager.py`: method
`CIResultsManager.get_latest_ci_status`, the line
`all_runs: list[Any] = list(runs_paged[:25])  # cap iteration`.

## WHAT / HOW

- Add `from itertools import islice` to the stdlib imports.
- Replace the line with `all_runs: list[Any] = list(islice(runs_paged, 25))  # cap iteration`.
- Keep the `runs_paged[0]` / `except IndexError` guard: it still produces the "no runs" result for that method.

## Tests

No new test. Every existing `get_latest_ci_status` test sets
`get_workflow_runs.return_value` to a plain list, which `islice` iterates
the same way. The pagination behaviour of `islice` is covered by step 1's
`test_later_empty_page_does_not_raise`.

## DATA

Unchanged: `CIStatusData(run=RunData, jobs=list[JobData])`.

## Checks

- `run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/github_operations/"])`
- `run_mypy_check`, `run_ruff_check`
- Unit suite: `run_pytest_check(markers=["not git_integration and not github_integration"])`
- `run_format_code`, then commit with `git_commit` (pass `paths`). Suggested message:
  `refactor(ci): islice workflow runs in get_latest_ci_status (#485)`

If any existing `ci_results_manager` test fails because it mocks slicing
(`__getitem__`) rather than iteration, write one line to
`pr_info/.blocked.txt` and stop.
