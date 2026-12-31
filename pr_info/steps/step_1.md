# Step 1: parse a pull request node

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_1.md`. Implement step 1 only,
> test first. Do not change the query or any caller. Finish with the project's checks
> passing, as one commit's worth of work.

## WHERE

- `src/mcp_workspace/github_operations/issues/issue_branch_candidates.py`
- `tests/checks/test_branch_status_target.py`

## WHAT

```python
class PullRequestCandidate(NamedTuple):
    repository_id: str          # target repository node id
    pr: ClosingPRNode           # number, state, head name/exists/repository
    base_branch: str
    closing_issue: int | None   # the one closed issue in this repository

def _single_closing_issue(node: dict[str, Any], repository_id: str) -> int | None: ...

def parse_pull_request_candidate(
    repository_id: str, node: dict[str, Any]
) -> PullRequestCandidate | None: ...
```

## HOW

- Reuse `_closing_pr(node)` for number, state and head, and `_nodes` / `_object_id` for
  `closingIssuesReferences`.
- Add `PullRequestCandidate` and `parse_pull_request_candidate` to `__all__`.
- Update the `ClosingPRNode` docstring: it now also describes a requested PR in any state.

## ALGORITHM

```
refs = _nodes(node, "closingIssuesReferences"); unreadable -> None
for ref in refs:
    ref not a dict, number not an int (bool excluded) or no repository id -> None
    keep number if repository id == repository_id
return the number if exactly one was kept else None
```

`parse_pull_request_candidate`: return `None` when `_closing_pr` returns `None` or
`baseRefName` is not a string.

## DATA

`PullRequestCandidate`, or `None` when number, state, head name or base is unreadable.

## TESTS

`tests/checks/test_branch_status_target.py`, parametrized:

- all fields parsed
- one, several and no closing issues
- only an issue in another repository -> `None`
- one here plus one in another repository -> the one here
- one readable plus one unreadable reference -> `None`
- unreadable list (`None`, `{}`, `{"nodes": None}`) -> `None`
- missing `number`, `state`, `headRefName` or `baseRefName` -> parser returns `None`

Slow or integration tests: none.
