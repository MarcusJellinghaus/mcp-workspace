# Step 8 — `get_base_branch` stops GitHub requests after a connection failure

Read `pr_info/steps/summary.md` first (section 2). Step 2 provides
`ConnectionStop` / `enable_connection_stop`. If it is missing, write one line
to `pr_info/.blocked.txt` and stop.

## LLM prompt

> Implement step 8 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_8.md`. Tests first, then code. `github_pr_create`'s call
> of `resolve_base_branch` stays as it is. One commit.

## WHERE

- `src/mcp_workspace/toolset/checks.py` — `get_base_branch`
- `src/mcp_workspace/toolset/_github_common.py` — `resolve_base_branch`
- `tests/test_server_get_base_branch.py` (extend)

## WHAT

```python
def resolve_base_branch(
    project_dir: Path, branch: str, pr_manager: Any, stop: "ConnectionStop | None" = None
) -> tuple[str | None, str | None]:
    """... ``stop``: attached to the issue manager's client, shared with pr_manager's."""
```

## HOW

- `get_base_branch`: `stop = ConnectionStop()` first; inside the existing
  `try` that builds `PullRequestManager`, also
  `enable_connection_stop(pr_manager._github_client, stop)`; pass `stop=stop`
  to `resolve_base_branch`.
- `resolve_base_branch`: build `IssueManager(project_dir=project_dir)` once;
  when `stop` is given, `enable_connection_stop(issue_manager._github_client, stop)`
  inside the existing `try` around the issue fetch.
- After a connection failure on the issue fetch (or its swallowed trust
  lookup), the PR lookup raises `ConnectionSkipped` without a request;
  `_detect_from_pr` already catches it, so detection goes on locally
  (merge-base, then default) as today.
- All imports stay lazy, inside the functions.

## ALGORITHM

```
stop = ConnectionStop()
try: pr_manager = PullRequestManager(dir); enable_connection_stop(pr_manager._github_client, stop)
except Exception: pr_manager = None
branch = get_current_branch_name(dir) ...
base, error = resolve_base_branch(dir, branch, pr_manager, stop=stop)
```

## DATA

Unchanged return values ("main", a branch name, or "Error: issue #N: …").

## TESTS (write first)

In `tests/test_server_get_base_branch.py`, following its existing setup:
- `resolve_base_branch` with a stop: the issue fetch raises `ConnectionError`
  → the PR manager's client skips (shared stop); `detect_base_branch` still
  runs and its result is returned.
- with `tests/_fake_github_api.py` (marker `git_integration` if a real repo is
  needed): issue GET fails with `ConnectionError` → no PR request is sent; the
  tool returns the local detection result.
- without a stop (as `github_pr_create` calls it) behaviour is unchanged.

Slow / integration tests exercising this step: `git_integration` tests in
`tests/test_server_get_base_branch.py` and `tests/git_operations/test_base_branch_git.py`.
