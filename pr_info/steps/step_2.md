# Step 2 — `github_issue_view` shows PRs into epic branches

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` exactly: tests first, then the code. Step 1 is done: reuse `branch_belongs_to_issue` from `issues/branch_naming.py`. Do not change `issues/issue_prs.py`. One commit for the whole step.

## Goal

The view lists PRs from the issue's timeline too, as part of the request it already sends: only PRs from the issue's own repository whose head branch belongs to the issue, each shown once. PRs GitHub links from other repositories stay visible as today.

## WHERE

- `src/mcp_workspace/github_operations/issues/graphql_reads.py`
- `src/mcp_workspace/toolset/github_read.py` (`github_issue_view` docstring)
- `README.md` (the sentence "`github_issue_view` lists only PRs linked by `Closes #N` or by hand." — edit in place, add no line: the file is at the 750-line limit)
- `docs/release-notes.md`

## WHAT

```python
# graphql_reads.py
_PR_FIELDS = (
    "number state isDraft baseRefName repository { nameWithOwner } "
    "author { __typename login } authorAssociation createdAt mergedAt closedAt"
)

def _with_timeline_prs(
    issue: dict[str, Any], this_repo: str, issue_number: int
) -> dict[str, Any]:
    """The issue node with qualifying timeline PRs appended to its closing PRs."""

def _links_from_result(
    result: dict[str, Any], this_repo: str, issue_number: int
) -> IssueLinks: ...
```

## HOW

- `_ISSUE_LINKS_QUERY`:
  - `closedByPullRequestsReferences(first: 100, includeClosedPrs: true) {{ nodes {{ {_PR_FIELDS} }} }}` (same fields as today)
  - add `prTimeline: timelineItems(itemTypes: [CROSS_REFERENCED_EVENT], first: 100) {{ nodes {{ ... on CrossReferencedEvent {{ source {{ ... on PullRequest {{ {_PR_FIELDS} headRefName }} }} }} }} }}`
  - the existing `timelineItems(itemTypes: [CLOSED_EVENT], last: 1)` stays unaliased: `_parse_closer` reads it.
- `query_issue_links` passes `issue_number` to `_links_from_result`.
- `_links_from_result`: when `prs_readable`, call `_parse(_with_timeline_prs(issue, this_repo, issue_number), this_repo)`; otherwise `None` as today.
- Import `branch_belongs_to_issue` from `.branch_naming`.
- `github_read.py` docstring: replace "only PRs with "Closes #N" or a manual link are found" with: PRs with "Closes #N" into the default branch, manual links, and PRs of this repository whose branch is named after the issue (`<N>-…`, `…/<N>-…`) are found.
- README: same content in the existing sentence.
- Release notes: entry "Next minor release — github_issue_view: PRs into epic branches (#526)": the new rule, still one request.

## ALGORITHM

```
closing = issue.closedByPullRequestsReferences.nodes (dicts only)
seen = {(repo.lower(), number) for each closing node}
extra = []
for node in (issue.get("prTimeline") or {}).nodes (dicts only):
    src = node.get("source"); keep only dict with number, headRefName, repository.nameWithOwner
    if repo.lower() == this_repo.lower() and branch_belongs_to_issue(headRefName, issue_number)
       and (repo.lower(), number) not in seen: extra.append(src); seen.add(key)
return {**issue, "closedByPullRequestsReferences": {"nodes": closing + extra}}
```

`_parse` ignores `headRefName` and sorts the combined list as today.

## DATA

- `IssueLinks.issue_prs` stays `IssuePRs | None`; its `prs` tuple can now hold timeline PRs (same `IssuePR` shape, `association` set because they are same-repo PRs, so the trust rules apply unchanged).
- `prTimeline` null or missing → only the closing PRs; no failure line.

## TESTS

Write first, in `tests/github_operations/issues/test_graphql_reads.py` (add `prTimeline` to the answer fixture where needed):

- the epic example: closing PRs empty; timeline holds `#2000` (`1994-fix`, merged into `epic/session-restart`) and `#2008` (`epic/session-restart` → `main`) → `prs` holds only `#2000`, with `base == "epic/session-restart"` and state `merged`
- a PR both closing and in the timeline → listed once
- a same-repo timeline PR (`1994-x`) by an author with `authorAssociation: NONE` → the `github_issue_view` output shows `PR: [untrusted @login] #N …` (test in `tests/github_operations/test_github_read_tools_issues.py`, via the existing `query_issue_links` stub returning that `IssuePR`; plus a `test_graphql_reads.py` assertion that the row's `association` is `NONE`, not `None`)
- a timeline PR from another repository with a matching branch → dropped; a closing PR from another repository → still listed as `owner/repo#N`
- `prTimeline: null` → the closing PRs as today
- the same PR twice in the timeline → listed once
- the query text contains `prTimeline:` and still `CLOSED_EVENT` (guards the alias)

Existing tests in `tests/github_operations/test_github_issue_view_requests.py` and `tests/github_operations/test_github_read_tools_issues.py` must still pass unchanged (request count stays the same).

Slow / integration tests: `tests/github_operations/test_github_issue_links_integration.py` (marker `github_integration`) sends `_ISSUE_LINKS_QUERY` to GitHub and catches a schema error in the new alias.
