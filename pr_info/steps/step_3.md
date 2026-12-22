# Step 3 — One GraphQL query for an issue's links (`query_issue_links`)

Read `pr_info/steps/summary.md` first (section "3. One GraphQL module for both reads").

## LLM prompt

> Implement step 3 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_3.md`. Tests first, then code. Add the new module only; no
> tool calls it yet. Keep `query_issue_prs` unchanged. One commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/graphql_reads.py` (new)
- `tests/github_operations/issues/test_graphql_reads.py` (new)

## WHAT

```python
class IssueLinks(NamedTuple):
    """An issue's PRs, linked branches and blockers; None = lookup failed."""
    issue_prs: IssuePRs | None = None
    linked_branches: list[str] | None = None
    blocked_by: list[DependencyRef] | None = None
    blocking: list[DependencyRef] | None = None
    rate_limited: bool = False

def query_issue_links(manager: BaseGitHubManager, issue_number: int) -> IssueLinks:
    """One GraphQL request for PRs, closer, linked branches and both blocker directions. Never raises."""

def _post_graphql(manager: BaseGitHubManager, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    """POST via requestJsonAndCheck, so partial answers keep their data."""

def _dependency_refs(connection: Any) -> list[DependencyRef] | None:
    """Refs of a blockedBy/blocking connection; None when the connection is null."""
```

## HOW

- Query `_ISSUE_LINKS_QUERY` (static, no `@include`):
  `repository(owner,name).issue(number)` with the fields of
  `issue_prs._ISSUE_PRS_QUERY` (`closed`, `stateReason`,
  `closedByPullRequestsReferences(first:100, includeClosedPrs:true)`,
  `timelineItems(itemTypes:[CLOSED_EVENT], last:1)`), plus
  `linkedBranches(first:100){nodes{ref{name}}}` and
  `blockedBy(first:100, orderBy:{field:DEPENDENCY_ADDED_AT, direction:ASC})` /
  `blocking(...)` same, each `{nodes{number state repository{nameWithOwner}}}`.
- Reuse `issue_prs._parse` and `issue_prs._only_issue_not_found` (import them;
  no copy). Owner/name from `manager._get_repository()` (already cached on the
  manager by the issue load, so no request).
- Rate limit: `caching.errors.graphql_rate_limit_error(result)` for a
  `RATE_LIMITED` body; `format_rate_limit_error(exc)` for an HTTP rate limit.
- Requester access as in `issue_prs.query_issue_prs`
  (`manager._github_client._Github__requester`).

## ALGORITHM

```
try: repo = manager._get_repository(); if None: return IssueLinks()
     result = _post_graphql(...)
except Exception as exc: return IssueLinks(rate_limited=format_rate_limit_error(exc) is not None)
if graphql_rate_limit_error(result): return IssueLinks(rate_limited=True)
issue = ((result.get("data") or {}).get("repository") or {}).get("issue")
if issue is None: return IssueLinks(issue_prs=IssuePRs() if _only_issue_not_found(errors) and data else None)
return IssueLinks(_parse(issue, repo.full_name), branches(issue.get("linkedBranches")),
                  _dependency_refs(issue.get("blockedBy")), _dependency_refs(issue.get("blocking")))
```

## DATA

- `IssueLinks()` (all None) means "everything unknown" — a failed request, a
  schema error (no `data`), or no repository.
- A null part (`linkedBranches`, `blockedBy`, `blocking`) → that field is None
  → "unknown (lookup failed)". Null nodes inside a connection are skipped.
- `DependencyRef(nameWithOwner, number, state.lower())`; API order
  (oldest link first, as REST).
- Unreadable links are not computed here; the view derives them from the REST
  payload totals (`blocked_by_total` / `blocking_total`).

## TESTS (write first)

`tests/github_operations/issues/test_graphql_reads.py` (mock the requester's
`requestJsonAndCheck`, as `test_issue_prs.py` does):
- full answer → PRs parsed like `query_issue_prs`, branch names, blocker refs
  with lower-case states, cross-repo `nameWithOwner` kept.
- the query text asks for `DEPENDENCY_ADDED_AT` ascending on both connections.
- partial answer: `blockedBy` null with an error at its path → `blocked_by`
  None, other parts filled.
- null node inside `blocking.nodes` is skipped.
- schema error (`{"errors": [...]}`, no `data`) → `IssueLinks()`.
- HTTP 200 with `errors[0].type == "RATE_LIMITED"` → `rate_limited=True`, all None.
- `GithubException` 403 with `X-RateLimit-Remaining: 0` → `rate_limited=True`.
- `requests.ConnectionError` → `IssueLinks()`, `rate_limited=False`.
- PR number (null issue, only NOT_FOUND at `repository.issue`) →
  `issue_prs == IssuePRs()`, other parts None.
- `_get_repository()` returns None → `IssueLinks()`, no request.

Slow / integration tests exercising this step: none.
