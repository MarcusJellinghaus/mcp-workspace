# Step 7 — Rewire `github_subissue_list`: 2 requests, rows from one GraphQL query

Read `pr_info/steps/summary.md` first (sections 2, 3 and 5). Steps 2 and 3
provide `enable_connection_stop` and `graphql_reads.py`. If either is missing,
write one line to `pr_info/.blocked.txt` and stop.

## LLM prompt

> Implement step 7 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_7.md`. Tests first, then code. Keep `list_sub_issues` and
> `list_dependencies` unchanged. Remove the per-child blocker lookups and the
> "degraded (rate limit)" output. One commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/graphql_reads.py` — `SubIssueRow`, `query_sub_issue_rows`
- `src/mcp_workspace/github_operations/issues/sub_issues_mixin.py` — `list_sub_issue_rows`
- `src/mcp_workspace/toolset/github_read.py` — `github_subissue_list` body + description
- `src/mcp_workspace/toolset/_work_order.py` — works on rows
- `src/mcp_workspace/toolset/_github_common.py` — remove `BlockerLookup`,
  `blocker_lookups`, `blocked_markers` and `dependency_refs` (its last caller
  was `blocker_lookups`; step 6 kept it for that reason)
- tests: `tests/github_operations/issues/test_graphql_reads.py` (extend),
  `tests/github_operations/issues/test_sub_issues_mixin.py` (extend),
  `tests/github_operations/test_github_subissue_list_requests.py` (new),
  `tests/github_operations/_github_read_tools_helpers.py`,
  `tests/github_operations/test_github_read_tools_work_order.py`,
  `tests/github_operations/test_github_read_tools_dependencies.py` (sub-issue parts),
  delete `tests/github_operations/test_blocker_lookups.py`,
  `tests/toolset/tool_schemas/*` (description)

## WHAT

```python
# graphql_reads.py
class SubIssueRow(NamedTuple):
    number: int
    title: str
    state: str                       # lower case
    repo: str                        # "owner/repo", case preserved
    login: str | None                # bot_login form; None for ghost
    association: str | None          # normalize_author_association
    blocked_by_open: int             # issueDependenciesSummary.blockedBy, 0 when absent
    blockers: list[DependencyRef] | None   # None: connection null

def query_sub_issue_rows(manager: BaseGitHubManager, owner: str, name: str,
                         parent_number: int, first: int) -> list[SubIssueRow]:
    """One GraphQL request for the sub-issues and their blockers.

    Raises GitHubRateLimitError (RATE_LIMITED body), ValueError (no sub-issue
    data), GithubException / requests errors unchanged.
    """

# sub_issues_mixin.py
def list_sub_issue_rows(self, parent_number: int, max_results: int = 30) -> list[SubIssueRow] | None:
    """REST load of the parent (rejects PRs, reports transferred issues), then the rows."""
```

## HOW

- Query: `repository.issue(number).subIssues(first: $first) { nodes { number
  title state repository{nameWithOwner} author{__typename login}
  authorAssociation issueDependenciesSummary{blockedBy}
  blockedBy(first:100, orderBy:{field:DEPENDENCY_ADDED_AT, direction:ASC})
  {nodes{number state repository{nameWithOwner}}} } }`. Reuse `_post_graphql`
  and `_dependency_refs` from step 3. Sub-issue order is GraphQL's default
  (matches REST).
- Logins: `trust.bot_login(login, __typename)` so trust checks see `name[bot]`.
- `list_sub_issue_rows`: `validate_issue_number`; `_get_repository()` None →
  None; `_fetch_issue(self, repo, parent_number)` (the existing REST guard);
  `max_results <= 0` → `[]`; else `query_sub_issue_rows(self, repo.owner.login,
  repo.name, parent_number, min(max_results, 100))`.
- Tool: `enable_connection_stop(manager._github_client)` before the load;
  `rows = manager.list_sub_issue_rows(parent, WORK_ORDER_FETCH if work else max_results)`;
  trust prefixes from `row.login` / `row.association`; base repo from
  `repo_full_name(manager) or manager.repo_identifier.full_name`.
  Epic order marker: `format_blocked_marker(r.blocked_by_open, r.blockers, base)`
  for open rows with `blocked_by_open > 0`, else "".
- Errors: catch `GithubException, RetryError, GitHubRateLimitError, ValueError`
  → `api_error` (rate limit → normal rate-limit message); catch
  `requests.RequestException` → `f"Error: {_format_error_message(exc)}{ref_suffix(reference_name)}"`
  (today these escape as raw tool errors).
- `work_order_rows(rows, prefixes, max_results, base)`: same ranking and
  rendering, keys from `(row.repo.lower(), row.number)`, edges from
  `row.blockers`, `extra_blocked` from `row.blocked_by_open > 0`; no manager,
  no lookups, no `_child_repo`, no "degraded (rate limit)" line.
- Description of `github_subissue_list`: replace "Each such child costs one
  extra request" with "The blockers come with the sub-issues in one request";
  remove the "degraded (rate limit)" sentence; say a rate limit returns the
  rate-limit error for the whole listing.

## ALGORITHM

```
result = _post_graphql(manager, _SUB_ISSUES_QUERY, vars)
if (rl := graphql_rate_limit_error(result)): raise rl
conn = (((result.get("data") or {}).get("repository") or {}).get("issue") or {}).get("subIssues")
if conn is None: raise ValueError(f"sub-issues of #{parent_number} could not be read")
return [_row(node) for node in conn.get("nodes") or [] if node]
```

## DATA

`list[SubIssueRow]` in epic order; `[]` → "No sub-issues."; `None` → repo access
error. Output rows unchanged in format; `(+K not readable)` / `N open` still
come from `format_blocked_marker` using the summary's open count.

## TESTS (write first)

- `test_graphql_reads.py`: rows parsed (lower-case state, `[bot]` login,
  cross-repo repo, blockers ascending, `blocked_by_open` 0 when summary missing);
  null child node skipped; `RATE_LIMITED` → `GitHubRateLimitError`; no data → `ValueError`.
- `test_sub_issues_mixin.py`: PR parent → `ValueError`; transferred parent →
  `IssueIdentityMismatchError`; GraphQL not sent in both cases.
- `test_github_subissue_list_requests.py` (fake API, real manager patched in as
  in step 6): epic and work order → 2 requests (+1 repo on first use); parent
  `ConnectionError` → error text "network error", no GraphQL; repo
  `ConnectionError` → repo access error, no further request; GraphQL
  `RATE_LIMITED` → the rate-limit message, no "degraded" line; unreadable
  blocker (summary open 2, one listed) → marker shows the readable one plus
  the not-readable count as today.
- Rework `make_child` / `make_sub_manager` to build `SubIssueRow`s and wire
  `list_sub_issue_rows`; keep all rendered-output assertions in
  `test_github_read_tools_work_order.py`; delete
  `test_work_order_rate_limit_degrades` and `tests/github_operations/test_blocker_lookups.py`.
- In `tests/github_operations/test_github_read_tools_dependencies.py`:
  - `test_subissue_rate_limit_stops_lookups` — rewrite (rename
    `test_subissue_rate_limit_returns_error`): `list_sub_issue_rows` raises
    `GitHubRateLimitError` → the result is the rate-limit message, no rows.
  - `test_subissue_lookup_error_falls_back_to_count` — rewrite (rename
    `test_subissue_null_blockers_fall_back_to_count`): row #12 with
    `blocked_by_open=2, blockers=None`, row #13 with `blocked_by_open=1,
    blockers=[#4 open]` → `#12  open  [blocked by 2 open]  Title` and
    `#13  open  [blocked by #4]  Other`.
  - `test_subissue_repository_url_error_affects_only_its_row` — delete: rows
    carry `repo` from GraphQL `repository.nameWithOwner`; nothing reads
    `repository_url` any more.

Slow / integration tests exercising this step: `github_integration` tests that
list sub-issues (`tests/github_operations/test_github_issue_links_integration.py`)
— they need credentials.
