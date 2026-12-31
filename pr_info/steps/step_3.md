# Step 3: base branch detection in `git_operations`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_3.md`. Implement step 3
> only, tests first. Keep the change minimal. Run the project's checks and leave
> them green. One commit.

## WHERE

- `src/mcp_workspace/git_operations/base_branch.py`
- `src/mcp_workspace/github_operations/base_branch.py` (docstrings only)

## WHAT

`_fetch_issue_data(issue_manager, branch) -> Optional["IssueData"]` (unchanged).

## HOW

Use `issue_manager.find_issue(number)`. The result is used **outside** the `try`,
so it needs an explicit `None` check, which replaces the `number <= 0` check.
Update the `_fetch_issue_data` docstring, and the three docstrings in
`github_operations/base_branch.py` that name `IssueManager.get_issue`.

## ALGORITHM

```
try: issue = find_issue(number)
except Exception: logger.warning(...); return None
if issue is None: return None
if issue.get("base_branch_error"): debug log; return None
return issue
```

## DATA

`IssueData`, or `None` (no number, missing, failed, malformed section).

## TESTS

`git_operations/test_base_branch_source.py`:

- One parametrized test through a real `IssueManager`: 404 falls through to the
  next source with nothing at WARNING or above; 500 falls through with one ERROR
  and a WARNING.
- Turn the `number=0` test into a `None` return.

Switch the mocks in that file and in `github_operations/test_base_branch.py`.

Slow or integration tests: `git_integration`,
`tests/git_operations/test_base_branch_git.py`.
