# Step 5: branch status

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_5.md`. Implement step 5
> only, tests first. Keep the change minimal. Run the project's checks and leave
> them green. One commit.

## WHERE

`src/mcp_workspace/checks/branch_status.py` (714 of 750 lines)

## WHAT

`_collect_issue_context(issue_manager, issue_number, trusted)
-> tuple[IssueData | None, CommentData | None]` (unchanged). Never raises.

## HOW

Assign `issue_manager.find_issue(issue_number)` straight to `issue_data`. Keep
both handlers around it. Update the "Mirrors the get_issue branch" comment.

## ALGORITHM

```
try: issue_data = find_issue(issue_number)       # None when missing
except IssueIdentityMismatchError: warning
except Exception: debug
(comments block unchanged)
```

## DATA

Unchanged; `issue_data` is `None` when missing or unreadable.

## TESTS

- `checks/test_branch_status_shared_helpers.py`: one parametrized test through a
  real `IssueManager` (404, 500): no issue data, no exception. Don't assert an
  absence of ERROR logs: `get_comments` logs them for a missing issue.
- Turn the `number=0` test into a `None` return.
- Switch every `get_issue` mock in `checks/test_branch_status*.py`, including the
  `assert_not_called()` ones in `_remote.py` and `_local_target.py`.
  `_repository.get_issue` mocks stay.

Slow or integration tests: none.
