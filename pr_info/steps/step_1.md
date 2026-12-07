# Step 1 — Extract `poll_branch_status` / `BranchStatusPollResult`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`).
> Use TDD: write `tests/checks/test_branch_status_poll_result.py` first, then change
> `src/mcp_workspace/checks/branch_status_polling.py`, then add the release-notes entry.
> This is a refactor only: do not modify existing tests, and keep `async_poll_branch_status`'s
> output unchanged. Run pylint, mypy, pytest (`-n auto`), tach and lint-imports; all must
> pass. Produce exactly one commit.

## Precondition

`src/mcp_workspace/checks/branch_status_polling.py` must define `_poll_remote(...) -> str`,
`_wait_both` and `async_poll_branch_status(..., fail_on_reviews, *, target)`. If it doesn't,
write one line to `pr_info/.blocked.txt` and stop.

## 1. Tests first

**WHERE:** create `tests/checks/test_branch_status_poll_result.py`.

Mirror the patching style of `tests/checks/test_branch_status_polling_orchestrator.py` and
`tests/checks/test_branch_status_polling_remote.py`:
- set `_MOD = "mcp_workspace.checks.branch_status_polling"`;
- patch module globals: `get_current_branch_name`, `remote_branch_exists`,
  `collect_branch_status`, `collect_remote_branch_status`, `CIResultsManager`,
  `PullRequestManager`, `branch_head_or_none`, and `_wait_for_ci` / `_wait_for_pr` as
  `AsyncMock`;
- mark tests `@pytest.mark.asyncio`;
- build real `BranchStatusReport` instances (`replace` is used on the gate-skip path).

Tests (assert on the returned `BranchStatusPollResult`):

1. **Local, no wait.** The branch is `"feature/x"` with default timeouts →
   `result.report is collected_report` and `result.wait_context is None`. Neither wait
   helper nor `remote_branch_exists` is called.
2. **Local, remote-gate skip.** `remote_branch_exists=False` with `ci_timeout=30, pr_timeout=120` →
   - `wait_context is None` and no waits run;
   - `result.report.recommendations == ["Push branch to remote before waiting for PR or CI", *original]`.
3. **Local, both waits.** `remote_branch_exists=True`, CI returns `12.3`, PR returns `7.7`,
   `ci_timeout=30, pr_timeout=30` →
   `result.wait_context == WaitContext(ci_elapsed=12.3, ci_timeout=30, pr_elapsed=7.7, pr_timeout=30)`,
   and `result.report` is the collected report.
4. **Remote target.** Use a remote `BranchStatusTarget` (see `_remote_target()` in the remote test
   file), with patched managers, `branch_head_or_none`, CI `5.0` and `ci_timeout=30` →
   - `result.report` is the `collect_remote_branch_status` return value;
   - that collector was called with `(project_dir, target, 300)`;
   - `result.wait_context == WaitContext(ci_elapsed=5.0, ci_timeout=30, pr_elapsed=None, pr_timeout=0)`;
   - `get_current_branch_name` is not called.
5. **Local, no current branch.** `get_current_branch_name` returns `None`, `ci_timeout=30` →
   - `result.wait_context is None`;
   - `result.report is collected_report` (unchanged, no added recommendation);
   - neither wait helper nor `remote_branch_exists` is called.
6. **Remote target, managers cannot be built.** Remote target with `CIResultsManager`
   patched to raise (`side_effect=RuntimeError(...)`), `ci_timeout=30` →
   - `result.wait_context is None`;
   - `result.report is` the `collect_remote_branch_status` return value (unchanged);
   - neither wait helper is called.

## 2. Implementation

**WHERE:** `src/mcp_workspace/checks/branch_status_polling.py`.

**HOW (imports):** add `dataclass` to the `dataclasses` import, and import
`BranchStatusReport` next to `collect_branch_status` from `mcp_workspace.checks.branch_status`.
Update the module docstring: `poll_branch_status` returns the report and wait context, and
`async_poll_branch_status` formats them for the LLM.

**DATA:**

```python
@dataclass(frozen=True)
class BranchStatusPollResult:
    """Report and wait context from `poll_branch_status`.

    ``wait_context`` is ``None`` when no wait ran: no timeout > 0 was requested;
    no current branch (detached HEAD, not a git repo, read error); the local
    remote gate skipped it (the report then carries the "Push branch to
    remote…" recommendation); or, for a remote target, the CI/PR managers
    could not be built.
    """

    report: BranchStatusReport
    wait_context: WaitContext | None
```

**WHAT:**

- `async def _poll_remote(project_dir, target, max_log_lines, ci_timeout, pr_timeout) -> BranchStatusPollResult`.
  Remove the `fail_on_reviews` parameter and the `format_for_llm` call, and return
  `BranchStatusPollResult(report, wait_ctx)`. Keep everything else as it is: the manager
  `try/except`, the `head_sha` closure over `pr_mgr`, `_wait_both(...)`, and
  `collect_remote_branch_status(project_dir, target, max_log_lines)` with positional arguments.
  Update the docstring's Returns section.
- `async def poll_branch_status(project_dir: Path, max_log_lines: int = 300, ci_timeout: int = 0, pr_timeout: int = 0, *, target: BranchStatusTarget | None = None) -> BranchStatusPollResult`.
  Its docstring gives the Args from `async_poll_branch_status` minus `fail_on_reviews`.

**ALGORITHM (`poll_branch_status`):**

```
if target is not None and target.remote: return await _poll_remote(project_dir, target, max_log_lines, ci_timeout, pr_timeout)
collect_kwargs = {} if target is None else {"target": target}
branch = await to_thread(get_current_branch_name, project_dir); wait_ctx = skip_msg = None
if branch is not None and (ci_timeout > 0 or pr_timeout > 0):
    if await to_thread(remote_branch_exists, project_dir, branch): wait_ctx = await _wait_both(project_dir, branch, ci_timeout, pr_timeout, {}, {})
    else: skip_msg = "Push branch to remote before waiting for PR or CI"
report = await to_thread(collect_branch_status, project_dir, max_log_lines, **collect_kwargs)
if skip_msg: report = replace(report, recommendations=[skip_msg, *report.recommendations])
return BranchStatusPollResult(report, wait_ctx)
```

- `async_poll_branch_status`: keep the signature and docstring. The body becomes:

```python
result = await poll_branch_status(
    project_dir, max_log_lines, ci_timeout, pr_timeout, target=target
)
return result.report.format_for_llm(
    max_lines=max_log_lines,
    wait_context=result.wait_context,
    fail_on_reviews=fail_on_reviews,
)
```

Constraints the existing tests pin. Keep all of them:
- call the helpers as module globals;
- with no target, call `collect_branch_status(project_dir, max_log_lines)` without a `target` keyword;
- `_wait_both` always awaits both helpers (e.g. `_wait_for_pr(…, 0)`);
- pass `format_for_llm` its arguments as keywords.

## 3. Release notes

**WHERE:** `docs/release-notes.md`. Insert at the top, directly under `# Release notes`:

```markdown
## Next minor release — branch-status polling returns data (#459)

- New `poll_branch_status(project_dir, max_log_lines=300, ci_timeout=0, pr_timeout=0, *, target=None) -> BranchStatusPollResult` in `mcp_workspace.checks.branch_status_polling`: the same waits and collection as `async_poll_branch_status`, returning `report` (`BranchStatusReport`) and `wait_context` (`WaitContext | None`) instead of text.
- `wait_context` is `None` when no wait ran: no timeout requested, no current branch, branch not on the remote (report carries "Push branch to remote…"), or the remote target's managers could not be built.
- `async_poll_branch_status` and the `check_branch_status` tool output are unchanged.
```

## 4. Checks and commit

- Run `run_pylint_check`, `run_mypy_check`, `run_pytest_check(extra_args=["-n", "auto"])`,
  `run_tach_check` and `run_lint_imports_check`. All must pass, with existing tests unmodified.
- Run `run_format_code`, then commit with `git_commit(paths=[…three files…])`, for example
  `refactor(checks): poll_branch_status returns report and wait context`.
