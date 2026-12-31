# Step 2: the target carries the PR; local collector

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_2.md`. Step 1 is done.
> Implement step 2 only, test first. The resolver does not produce PR targets yet; tests
> build them directly. Finish with the project's checks passing, as one commit's worth of
> work.

## WHERE

- `src/mcp_workspace/checks/branch_status_target.py`
- `src/mcp_workspace/checks/branch_status.py`
- `src/mcp_workspace/checks/branch_status_remote.py` (issue-read guard only)
- `src/mcp_workspace/checks/branch_status_rendering.py` (comment only)
- `tests/checks/test_branch_status_local_target.py`,
  `tests/checks/test_branch_status_target.py`, `tests/checks/test_branch_status_remote.py`

## WHAT

```python
# BranchStatusTarget
issue_number: int | None
pull_request: PullRequestCandidate | None = None   # last field

# linked_branch_fields() -> tuple[LinkedBranchStatus, tuple[str, ...], int | None, ClosingPRRef | None]

def _collect_pr_info(pr_manager, branch_name, pr_number: int | None = None) -> (unchanged)
def _collect_pr_section(..., trusted, pr_number: int | None = None) -> _PRSection
```

## HOW

- `collect_branch_status` passes `target.pull_request.pr.number` to `_collect_pr_section`,
  which passes it to `_collect_pr_info`.
- The local issue read already skips a `None` issue number.
- `collect_remote_branch_status`: call `_collect_issue_context` only when
  `target.issue_number is not None`, else `(None, None)`.
- `LinkedBranchStatus.NOT_CHECKED` comment: branch name yields no issue number, or a PR
  target without exactly one closing issue.
- Update the docstrings of `linked_branch_fields` and `collect_branch_status`.

## ALGORITHM

```
linked_branch_fields:
  closing_pr set        -> (LINKED_VIA_PR, (), issue_number, closing_pr)
  pull_request set      -> (NOT_CHECKED, (), None, None)
  otherwise             -> (OK, (branch,), issue_number, None)

_collect_pr_info with pr_number (inside the existing try):
  pr = pr_manager.get_pull_request(pr_number)
  if not pr: return (None,) * 5          # undeterminable, never "no PR"
  prs = [pr] if pr["state"] == "open" else []
  (existing result code follows)

base branch, after the malformed check:
  if pull_request: issue_data's base_branch or pull_request.base_branch
  else: detect_base_branch(...)          # unchanged
```

In the PR case the chosen base is also the `base_branch_result` used for recommendations.

## DATA

Report fields are unchanged. `linked_branch_issue_number` is `None` with `NOT_CHECKED`,
also when `issue_number` is set.

## TESTS

Local target (`get_pull_request` mocked; do not patch `_collect_pr_info` in these tests):

- two open PRs on one head: the asked-for PR number is reported and its base is used;
  `detect_base_branch` is not called
- the issue's Base Branch section wins over the PR base
- `state="closed"` -> `PR=NOT_FOUND`
- `{}` -> `Review Gate: UNKNOWN` (with `fail_on_reviews=True`)
- `issue_number=None` -> no issue read, label `unknown`
- `NOT_CHECKED` -> no `Linked Branch:` line, gate not blocked, and
  `linked_branch_issue_number is None` although `issue_number` is set
- with `closing_pr` -> `OK via PR`

Target: `linked_branch_fields` for the three cases.

Remote: `issue_number=None` -> no `get_issue` or `get_comments` call.

Slow or integration tests: none.
