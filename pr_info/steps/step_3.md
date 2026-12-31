# Step 3: remote collector reports the asked-for PR

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_3.md`. Steps 1 and 2 are done.
> Implement step 3 only, test first. Finish with the project's checks passing, as one
> commit's worth of work.

## WHERE

- `src/mcp_workspace/checks/branch_status_remote.py`
- `tests/checks/test_branch_status_remote.py`

## WHAT

```python
def _base_and_rebase(
    pr_manager, branch, issue_data, default_branch, pr_base: str | None = None
) -> tuple[str, str | None, int | None, bool | None, str]: ...
```

## HOW

- `collect_remote_branch_status` reads `target.pull_request` and passes its `base_branch`
  to `_base_and_rebase` and its `pr.number` to `_collect_pr_section`.
- Update the `_base_and_rebase` docstring.

## ALGORITHM

```
base = issue_data's base_branch
       or pr_base
       or _pr_base_or_none(pr_manager, branch)   # not reached for a PR target
       or default_branch
```

## DATA

Unchanged.

## TESTS

`find_pull_request_by_head` returns a different PR than `get_pull_request`:

- the asked-for PR number is reported and its base is compared; no lookup by head
- the issue's Base Branch section wins
- PR merged during the wait (`state="closed"` at collection) -> `PR=NOT_FOUND`
- `{}` -> `Review Gate: UNKNOWN`
- `Target:` line reads `o/ref#<PR number> → <branch>`
- no issue number: base from the PR, label `unknown`, no `Linked Branch:` line

Slow or integration tests: none.
