# Step 1 — `issue_prs.py`: types, parser, query

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`)
for issue #440. TDD: write `tests/github_operations/issues/test_issue_prs.py`
first, then `src/mcp_workspace/github_operations/issues/issue_prs.py`. Use the
MCP tools from `.claude/CLAUDE.md`. Run pylint, pytest (`-n auto`) and mypy;
all must pass. Run `run_format_code`, then commit only the files of this step
with one commit.

## WHERE

- New: `src/mcp_workspace/github_operations/issues/issue_prs.py`
- New: `tests/github_operations/issues/test_issue_prs.py`
- Do not touch `linked_branches_mixin.py` (its open-only query is a #316 decision).

## WHAT

```python
class IssuePR(NamedTuple):
    """One pull request linked to an issue as closing it."""
    ref: str                 # "#12" or "owner/repo#12"
    state: str               # "open" | "merged" | "closed"
    is_draft: bool
    base: str                # baseRefName
    author: str              # bot_login(...) form, "" for ghost
    association: str | None  # None for a PR in another repo

class IssuePRs(NamedTuple):
    """An issue's PRs and how it was closed; IssuePRs() means no data."""
    prs: tuple[IssuePR, ...] = ()
    closed: bool = False
    state_reason: str | None = None   # raw GraphQL: COMPLETED, NOT_PLANNED, DUPLICATE, ...
    closer: str | None = None         # "PR #14", "PR o/r#3", "commit abc1234", "commit o/r@abc1234"

def query_issue_prs(manager: BaseGitHubManager, issue_number: int) -> IssuePRs | None: ...
def _parse(issue: dict[str, Any], this_repo: str) -> IssuePRs: ...
```

`BaseGitHubManager` imported under `TYPE_CHECKING` only. Runtime imports:
`logging`, `typing`, `..trust` (`bot_login`, `normalize_author_association`).

## HOW

- Query constant `_ISSUE_PRS_QUERY` (variables `$owner`, `$repo`, `$issueNumber`):
  ```graphql
  repository(owner: $owner, name: $repo) {
    issue(number: $issueNumber) {
      closed
      stateReason
      closedByPullRequestsReferences(first: 100, includeClosedPrs: true) {
        nodes { number state isDraft baseRefName
                repository { nameWithOwner }
                author { __typename login } authorAssociation }
      }
      timelineItems(itemTypes: [CLOSED_EVENT], last: 1) {
        nodes { ... on ClosedEvent { closer { __typename
          ... on PullRequest { number repository { nameWithOwner } }
          ... on Commit { abbreviatedOid repository { nameWithOwner } } } } }
      }
    }
  }
  ```
  `closed` is selected so the parser alone decides whether a `Closed` line exists.
- Requester: `manager._github_client._Github__requester` (same
  `# type: ignore[attr-defined]  # pylint: disable=protected-access` comment as
  `_query_linked_branches`), then
  `requester.requestJsonAndCheck("POST", requester.graphql_url, input={"query": ..., "variables": ...})`.
- Read every level with `or {}` / `or []`: a partial response nulls the field that errored.

## ALGORITHM

`query_issue_prs`:
```
try:
    repo = manager._get_repository(); if repo is None: return None
    _, result = requester.requestJsonAndCheck(POST, graphql_url, query + {owner, repo.name, issue_number})
    repository = (result.get("data") or {}).get("repository"); if repository is None: return None
    issue = repository.get("issue")
    if issue is None:   # PR number → no line
        errors = result.get("errors") or []
        return IssuePRs() if all(e.get("type") == "NOT_FOUND" and e.get("path") == ["repository", "issue"] for e in errors) else None
    return _parse(issue, repo.full_name)
except Exception: logger.debug(..., exc_info=True); return None   # pylint: disable=broad-exception-caught
```

`_parse`:
```
for node in closedByPullRequestsReferences.nodes: skip None or nodes without repository.nameWithOwner
    other = name if name.lower() != this_repo.lower() else None
    IssuePR(ref=f"{other}#{n}" if other else f"#{n}", state=node["state"].lower(), is_draft, base,
            author=bot_login(login or "", __typename), association=None if other else normalize_author_association(...))
sort by (other is not None, (other or "").lower(), number)
closer = last timeline node's closer → "PR <ref>" / "commit <sha7>" / "commit <repo>@<sha7>" (abbreviatedOid[:7]); None otherwise
    (a PR/Commit closer with null repository or nameWithOwner → None, as for PR nodes above → "Closed: completed")
return IssuePRs(tuple(prs), bool(issue.get("closed")), issue.get("stateReason"), closer)
```

## DATA

- Success → `IssuePRs` (possibly empty `prs`).
- `issue` null without `errors`, or with only `NOT_FOUND` errors at path
  `["repository","issue"]` (GitHub may report a PR number this way) → `IssuePRs()`.
- `issue` null with any other error, `data`/`repository` null, no repository, HTTP
  error, rate limit, parse error → `None`.

## Tests (`test_issue_prs.py`)

`_parse` with plain dicts:
- open / draft / merged / closed PR → `state`, `is_draft`, `base`, `ref="#N"`.
- another repo (case differs from `this_repo` → still this repo; different name →
  `ref="o/r#N"`, `association is None`).
- Bot author (`__typename: "Bot"`, `login: "dependabot"`) → `"dependabot[bot]"`;
  null author → `""`.
- Ordering: this repo by number first, then other repos by name/number.
- Null PR node and node without `repository` are skipped; others kept.
- Closer: PR this repo → `"PR #14"`; PR other repo → `"PR o/r#3"`; commit →
  `"commit abc1234"` (longer oid cut to 7); commit other repo →
  `"commit o/r@abc1234"`; null closer / no timeline nodes / other `__typename` /
  PR or commit closer with null `repository` or `nameWithOwner` → `None`.
- `closed` and `state_reason` passed through.

`query_issue_prs` with a `MagicMock` manager
(`manager._github_client._Github__requester.requestJsonAndCheck.return_value = ({}, body)`,
`manager._get_repository.return_value.full_name = "owner/repo"`):
- success → parsed result; assert one POST to `requester.graphql_url` with
  `includeClosedPrs: true` in the query and `issueNumber` in variables.
- partial: `errors` present but issue node with one null PR → remaining PRs returned.
- issue null, no errors → `IssuePRs()`; issue null with a `NOT_FOUND` error at
  path `["repository","issue"]` → `IssuePRs()`; issue null with any other error
  (e.g. `FORBIDDEN`, or `NOT_FOUND` at another path) → `None`.
- `{"errors": [...]}` without `data` → `None`; `_get_repository` returns None → `None`.
- `requestJsonAndCheck` raises (e.g. `GithubException`) → `None`.
