# Step 4: accept PR numbers (query, resolution, texts, docs)

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_4.md`. Steps 1 to 3 are done.
> Implement step 4 only, test first. Finish with the project's checks passing, as one
> commit's worth of work.

## WHERE

- `src/mcp_workspace/github_operations/issues/issue_branch_candidates.py`
- `src/mcp_workspace/github_operations/issues/branch_manager.py`
- `src/mcp_workspace/checks/branch_status_target.py`
- `src/mcp_workspace/toolset/checks.py`
- `README.md`, `docs/release-notes.md`
- `tests/checks/test_branch_status_target.py`,
  `tests/github_operations/issues/test_issue_branch_candidates.py`

## WHAT

```python
# issue_branch_candidates.py
def parse_issue_or_pull_request(
    repository_id: str, node: dict[str, Any]
) -> IssueBranchCandidates | PullRequestCandidate | None: ...

# branch_manager.py
def get_issue_branch_candidates(
    self, issue_number: int
) -> IssueBranchCandidates | PullRequestCandidate: ...

# branch_status_target.py
def _select_pull_request(
    number: int, candidate: PullRequestCandidate
) -> tuple[int | None, ClosingPRRef | None]:   # (issue number, closing PR)
```

## HOW

Query (`ISSUE_BRANCH_CANDIDATES_QUERY`, same variables):

```graphql
repository(owner: $owner, name: $repo) {
  id
  issueOrPullRequest(number: $issueNumber) {
    __typename
    ... on Issue {
      linkedBranches(first: 100) { nodes { ref { name repository { id } } } }
      closedByPullRequestsReferences(first: 100, includeClosedPrs: false) {
        nodes { number state headRefName headRef { name } headRepository { id } }
      }
    }
    ... on PullRequest {
      number state baseRefName headRefName headRef { name } headRepository { id }
      closingIssuesReferences(first: 100) { nodes { number repository { id } } }
    }
  }
}
```

- Do not request `state` in the `Issue` fragment: its type differs from the PR's.
- Keep `requestJsonAndCheck` and the rate-limit check, so partial responses still work.
- The resolver imports `extract_issue_number_from_branch` from
  `mcp_workspace.git_operations.branch_queries`.

## ALGORITHM

```
parse_issue_or_pull_request:
  __typename == "PullRequest" -> parse_pull_request_candidate
  else                        -> parse_issue_branch_candidates

manager:
  repository, node or repository id missing -> "no issue or pull request #N"
  parsed is None                            -> "could not read PR #N"

_select_pull_request:
  reason = _closing_pr_ignore_reason(pr, repository_id)
  pr.state != "OPEN" -> TargetResolutionError "PR #N is <reason>"
  reason             -> TargetResolutionError "PR #N '<head>' cannot be checked (<reason>)"
  closing_issue set  -> (closing_issue, ClosingPRRef(number, head))
  else               -> (extract_issue_number_from_branch(head), None)
```

`resolve_branch_status_target`:

- lookup failures read `could not resolve #N: …`
- a `PullRequestCandidate` gives branch = head, `pull_request` = the candidate, and the
  issue number and closing PR from `_select_pull_request`
- an issue goes through `select_branch` as today
- `remote` and `label` (`owner/repo#N`, N as requested) are computed as today

## DATA

`BranchStatusTarget`; `closing_pr` stays `None` unless the PR closes exactly one issue.

## Texts and docs

- `_ISSUE_DESCRIPTION`: "Issue or pull request whose branch to check. For an issue the
  branch is taken from GitHub (its single linked branch, else the single open PR that
  closes it), never from a branch name; for an open pull request it is its head branch. A
  branch other than the checked-out one is checked from GitHub only (task tracker not
  checked)." The parameter name stays `issue`.
- Update the `check_branch_status` and `_resolve_target` docstrings, and the module,
  class and function docstrings of the target and candidates modules.
- `README.md`: the `check_branch_status` table row and the cross-repo access bullet say
  `issue` takes an issue or PR number. Edit in place, adding no lines.
- `docs/release-notes.md`: new top section
  `## Next minor release — check_branch_status: pull request numbers (#537)`. Cover: PR
  numbers accepted; which issue is used; `NOT_CHECKED` never blocks for a PR target, even
  where the call without `issue` would report `NOT_LINKED`, `MISMATCH` or `AMBIGUOUS`;
  the new error prefix.

## TESTS

`tests/checks/test_branch_status_target.py` (mocked manager):

- open PR: branch, `pull_request`, label, `manager_kwargs`
- head is the checked-out branch -> `remote is False`; other branch -> `True`
- with `repo_url` (the `reference_name` case) -> `remote is True`
- closed, merged -> exact error, also when the PR is from a fork (state checked first)
- fork, deleted fork, deleted head branch -> exact error
- one closing issue -> that issue and `closing_pr`; `None` with and without a number in
  the head name -> branch number or `None`, `closing_pr is None`
- unknown number -> `could not resolve #7: no issue or pull request #7`
- through `parse_issue_or_pull_request`: both `__typename` values

`tests/github_operations/issues/test_issue_branch_candidates.py`: change `_response` to
`issueOrPullRequest` with `__typename: "Issue"`, and the expected not-found messages. The
existing single-request assertion covers "one lookup per issue number".

Add there the unreadable-PR case: `get_issue_branch_candidates(456)` gets a node with
`__typename: "PullRequest"` and no `baseRefName`, and raises `BranchLookupError` with
`could not read PR #456`. In the same test, call `resolve_branch_status_target` with
`IssueBranchManager` patched to that manager; it fails with
`could not resolve #456: could not read PR #456`.

Update the two `could not resolve issue #7` assertions in the target tests.

Slow or integration tests: none.
