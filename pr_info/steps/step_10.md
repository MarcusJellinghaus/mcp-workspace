# Step 10 — Polling: dispatch on `target`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_10.md`. Add the keyword-only `target` parameter to `async_poll_branch_status`: a remote target is handled before any local git call; a local target takes today's path. Existing orchestrator tests (exact call arguments) must pass unchanged. Tests first, then code, all checks, one commit.

## WHERE

- `src/mcp_workspace/checks/branch_status_polling.py`
- New test: `tests/checks/test_branch_status_polling_remote.py`

## WHAT

```python
async def async_poll_branch_status(
    project_dir: Path,
    max_log_lines: int = 300,
    ci_timeout: int = 0,
    pr_timeout: int = 0,
    fail_on_reviews: bool = False,
    *,
    target: BranchStatusTarget | None = None,
) -> str: ...

async def _wait_both(
    project_dir: Path,
    branch: str,
    ci_timeout: int,
    pr_timeout: int,
    ci_kwargs: dict[str, Any],
    pr_kwargs: dict[str, Any],
) -> WaitContext:
    """gather(_wait_for_ci, _wait_for_pr) and build the WaitContext."""

async def _poll_remote(
    project_dir: Path, target: BranchStatusTarget, max_log_lines: int,
    ci_timeout: int, pr_timeout: int, fail_on_reviews: bool,
) -> str: ...
```

## HOW

- Import `collect_remote_branch_status`, `branch_head_or_none` from `checks.branch_status_remote`; `BranchStatusTarget` from `checks.branch_status_target`.
- `if target is not None and target.remote: return await _poll_remote(...)` — first statement, before `get_current_branch_name` (works with a detached workspace HEAD) and without `remote_branch_exists`.
- Local path: unchanged; `_wait_both` replaces the inline gather with empty kwargs dicts, so `_wait_for_ci(project_dir, branch, ci_timeout)` / `_wait_for_pr(project_dir, branch, pr_timeout)` keep their exact call arguments. Both `collect_branch_status` calls pass `target=target` **only when** `target is not None` (keeps `to_thread(collect_branch_status, project_dir, max_log_lines)` exact).
- `_poll_remote`: when `ci_timeout > 0 or pr_timeout > 0`, build `CIResultsManager(**kw)` / `PullRequestManager(**kw)` from `target.manager_kwargs(project_dir)` in a `try` (failure → log, no waiting); `head_sha` = small function returning `branch_head_or_none(pr_mgr, target.branch)` sha or `None`; `wait_ctx = await _wait_both(..., {"ci_manager": ci_mgr, "head_sha": head_sha}, {"pr_manager": pr_mgr})`. Then `report = await asyncio.to_thread(collect_remote_branch_status, project_dir, target, max_log_lines)`; return `report.format_for_llm(max_lines=…, wait_context=wait_ctx, fail_on_reviews=…)`.

## ALGORITHM

```
if target and target.remote: return await _poll_remote(...)
branch = await to_thread(get_current_branch_name, project_dir)      # unchanged path
... remote_branch_exists gate, _wait_both(..., {}, {}) ...
report = await to_thread(collect_branch_status, project_dir, max_log_lines, **({"target": target} if target else {}))
```

## DATA

Unchanged (formatted string).

## Tests (write first)

`tests/checks/test_branch_status_polling_remote.py`:
- Remote target: `get_current_branch_name` and `remote_branch_exists` never called (patch to raise); `collect_remote_branch_status` called with `(project_dir, target, max_log_lines)`; output starts with `Target:`.
- Remote target with `ci_timeout>0`: `_wait_for_ci` gets `ci_manager=` and `head_sha=` keywords; `_wait_for_pr` gets `pr_manager=`; managers built with `repo_url` for a reference target.
- Remote target, manager construction raises → no waiting, report still returned.
- Local target: `collect_branch_status` called with `target=target`; `None` target → called without `target` keyword.
- Existing `tests/checks/test_branch_status_polling_orchestrator.py` passes unchanged.

## Commit

`feat(checks): poll a remote branch-status target`
