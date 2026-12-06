# Step 8 — CI and wait helpers: optional manager and head-SHA parameters

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_8.md`. Add trailing keyword-only optional parameters to `_collect_ci_status`, `_wait_for_ci` and `_wait_for_pr`. Defaults keep today's behaviour and call shapes; `_is_stale_ci_run` is not changed. Tests first, then code, all checks, one commit.

## WHERE

- `src/mcp_workspace/checks/branch_status_ci.py`
- `src/mcp_workspace/checks/branch_status_polling.py`
- New test: `tests/checks/test_branch_status_ci_remote_head.py`

## WHAT

```python
def _collect_ci_status(
    project_dir: Path,
    branch_name: str,
    max_log_lines: int,
    *,
    ci_manager: CIResultsManager | None = None,
    head_sha: Callable[[], str | None] | None = None,
) -> tuple[CIStatus, str | None, list[str]]: ...

async def _wait_for_ci(
    project_dir: Path,
    branch_name: str,
    timeout: int,
    *,
    ci_manager: CIResultsManager | None = None,
    head_sha: Callable[[], str | None] | None = None,
) -> float: ...

async def _wait_for_pr(
    project_dir: Path,
    branch_name: str,
    timeout: int,
    *,
    pr_manager: PullRequestManager | None = None,
) -> float: ...
```

## HOW

- `ci_manager` / `pr_manager`: used when given, else built from `project_dir` exactly as today (`is None` check, not truthiness).
- `head_sha` given = remote mode: staleness is `run.commit_sha` set and `!= head_sha()`; `_is_stale_ci_run` (local refs) is not called.
- `_collect_ci_status`: `head_sha()` returns `None` while a run exists → `(CIStatus.UNKNOWN, None, [])` — never `PASSED` for an unverified head. Stale → `PENDING` (as local).
- `_wait_for_ci`: `head_sha()` (via `asyncio.to_thread`) returns `None` → raise inside the `try`, so it counts as a poll error. Move `errors = 0` to the end of a fully successful iteration (after the staleness check) so head-lookup failures count consecutively against `_MAX_CONSECUTIVE_ERRORS`.
- Docstrings describe the new parameters.

## ALGORITHM (`_collect_ci_status` staleness)

```
if head_sha is not None:
    head = head_sha()
    if head is None: return UNKNOWN, None, []
    if run.commit_sha and run.commit_sha != head: return PENDING, None, []
elif _is_stale_ci_run(project_dir, branch, run.commit_sha): return PENDING, None, []
```

## DATA

Unchanged return types.

## Tests (write first)

`tests/checks/test_branch_status_ci_remote_head.py`:
- `_collect_ci_status` with a given `ci_manager` → `CIResultsManager` not constructed (patch it to raise); success run with `commit_sha == head` → `PASSED`; `!=` → `PENDING`; `head_sha` → `None` → `UNKNOWN`; `_is_stale_ci_run` never called when `head_sha` is given.
- `_wait_for_ci` with `head_sha` always `None` and a terminal run → returns after 3 errors (patch `_CI_POLL_INTERVAL`/`asyncio.sleep` as existing polling tests do); with matching head → returns on first poll.
- `_wait_for_pr` with a given `pr_manager` → uses it, `PullRequestManager` not constructed.
- Existing polling/CI tests pass unchanged.

## Commit

`feat(checks): manager and head-SHA overrides for CI and wait helpers`
