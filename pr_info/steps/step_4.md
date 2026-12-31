# Step 4: `resolve_base_branch`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_4.md`. Implement step 4
> only, tests first. Keep the change minimal. Run the project's checks and leave
> them green. One commit.

## WHERE

`src/mcp_workspace/toolset/_github_common.py`

## WHAT

`resolve_base_branch(project_dir, branch, pr_manager, stop=None)
-> tuple[str | None, str | None]` (unchanged).

## HOW

Assign `manager.find_issue(number)` straight to `issue_data`; drop `fetched` and
the `number > 0` filter. Keep both handlers, `IssueIdentityMismatchError` first.
The broad `except` would hide a wrong `None` handling, so tests must cover it.

## ALGORITHM

```
try: issue_data = manager.find_issue(number)     # None when missing
except IssueIdentityMismatchError: warning
except Exception: debug
(rest unchanged: `issue_data and ...` already handles None)
```

## DATA

Unchanged: `(base, None)` or `(None, "Error: issue #N: ...")`.

## TESTS

`test_server_get_base_branch.py`:

- One parametrized test through a real `IssueManager` (`make_issue_manager()`):
  404 and 500 both fall through to detection with `issue_data=None`.
- The existing connection-failure tests (fake GitHub API) must still show that
  `ConnectionStop` skips the PR lookup. Adjust only what the new method changes.
- Turn `test_empty_issue_sentinel_falls_through` into a `None` return, and switch
  the other mocks.

Slow or integration tests: none.
