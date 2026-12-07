# Summary — Branch-status polling entry point that returns data (#459)

## Goal

`async_poll_branch_status` (`src/mcp_workspace/checks/branch_status_polling.py`) returns only
`format_for_llm` text. The mcp_coder CLI (mcp_coder#1614) needs the report object and the wait
context. Extract a data-returning entry point. Behaviour and output stay the same.

## Architectural / design changes

- **New public API** in `checks/branch_status_polling.py`:
  - `BranchStatusPollResult`: frozen dataclass with `report: BranchStatusReport` and
    `wait_context: WaitContext | None`.
  - `async poll_branch_status(project_dir, max_log_lines=300, ci_timeout=0, pr_timeout=0, *, target=None) -> BranchStatusPollResult`.
    It takes the parameters of `async_poll_branch_status` minus `fail_on_reviews`, which only
    affects formatting.
- **Layering:** `poll_branch_status` waits and collects. `async_poll_branch_status` only
  formats: it calls `poll_branch_status`, then
  `report.format_for_llm(max_lines=…, wait_context=…, fail_on_reviews=…)`.
- **`_poll_remote`** drops `fail_on_reviews` and its formatting and returns a
  `BranchStatusPollResult`.
- **Local path:** the current-branch read, remote gate, waits and collection run in one flow,
  with one collect call and one return. The separate early return for "no current branch"
  goes away. The calls, their order and the recommendations stay the same.
- **`wait_context is None`** in four cases, documented on `BranchStatusPollResult`:
  1. no timeout > 0 was requested;
  2. there is no current branch (detached HEAD, not a git repo, read error);
  3. the local remote gate skipped the wait ("Push branch to remote…" recommendation);
  4. (remote target) the CI/PR managers could not be built.
- **Unchanged:**
  - the MCP tool (`toolset/checks.py`) still calls `async_poll_branch_status`;
  - `_wait_for_ci`, `_wait_for_pr` and `_wait_both`;
  - the module-global helper calls that existing tests patch;
  - all existing tests.

## Files

| Action | Path |
|--------|------|
| Modify | `src/mcp_workspace/checks/branch_status_polling.py` |
| Create | `tests/checks/test_branch_status_poll_result.py` |
| Modify | `docs/release-notes.md` |

No new modules or packages, and no import-graph changes (`BranchStatusReport` comes from
`checks.branch_status`, which this module already imports).

## Steps

1. [step_1.md](./step_1.md): extract `poll_branch_status` / `BranchStatusPollResult`, with tests
   and a release-notes entry (one commit).
