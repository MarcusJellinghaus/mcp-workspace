# Step 5 — Repository-aware issue branch candidates (raising manager method)

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_5.md`. Add a new raising `IssueBranchManager.get_issue_branch_candidates` plus a parser module. Do not change `get_linked_branch_and_closing_prs_or_none`, `ClosingPRRef` or `_LINKED_BRANCH_AND_CLOSING_PRS_QUERY`. Tests first, then code, all checks, one commit.

## WHERE

- New: `src/mcp_workspace/github_operations/issues/issue_branch_candidates.py`
- Modified: `src/mcp_workspace/github_operations/issues/branch_manager.py`
- New test: `tests/github_operations/issues/test_issue_branch_candidates.py`

## WHAT

`issue_branch_candidates.py`:

```python
class LinkedBranchNode(NamedTuple):
    name: str | None            # None: ref is null (branch deleted)
    repository_id: str | None   # Ref.repository.id

class ClosingPRNode(NamedTuple):
    number: int
    state: str                  # "OPEN" | "MERGED" | "CLOSED"
    head_ref_name: str
    head_exists: bool           # headRef non-null
    head_repository_id: str | None   # None: deleted fork

class IssueBranchCandidates(NamedTuple):
    repository_id: str          # target repository node id
    linked: tuple[LinkedBranchNode, ...]
    closing_prs: tuple[ClosingPRNode, ...]
    unreadable: tuple[str, ...]  # e.g. "linked branch 2", "closing PR 1"

ISSUE_BRANCH_CANDIDATES_QUERY: str

def parse_issue_branch_candidates(
    repository_id: str, issue: dict[str, Any]
) -> IssueBranchCandidates: ...
```

Query:

```graphql
query($owner: String!, $repo: String!, $issueNumber: Int!) {
  repository(owner: $owner, name: $repo) {
    id
    issue(number: $issueNumber) {
      linkedBranches(first: 100) { nodes { ref { name repository { id } } } }
      closedByPullRequestsReferences(first: 100, includeClosedPrs: false) {
        nodes { number state headRefName headRef { name } headRepository { id } }
      }
    }
  }
}
```

`branch_manager.py`:

```python
@log_function_call
def get_issue_branch_candidates(self, issue_number: int) -> IssueBranchCandidates:
```

## HOW

- Request like `issues/issue_prs.py::query_issue_prs`: `requester = self._github_client._Github__requester`; `requester.requestJsonAndCheck("POST", requester.graphql_url, input={"query": …, "variables": …})` (keep the existing `type: ignore` / pylint comments pattern). A partial response keeps its readable parts.
- **No** `@_handle_github_errors`; transport/API errors propagate.
- Rate limit in the body: `graphql_rate_limit_error(result)` from `..caching.errors` → `raise` it. Import it function-locally (same reason as `_invalidate_branch_cache`: load-time cycle through `caching`).
- Invalid number → `ValueError` (`validate_issue_number` from `issues/base.py`, which raises; not `validate_issue_number_or_log`, which only logs and returns `False`). `_get_repository()` is `None` → `raise BranchLookupError(self._last_repository_error or "Failed to get repository")`. `repository` or `issue` null → `raise BranchLookupError(f"Issue #{n} not found")`.
- Parser uses `.get()` everywhere: a null/non-dict node, or a closing-PR node without `number`/`headRefName` or with a missing or non-string `state` → appended to `unreadable` (`"linked branch {i}"`, `"closing PR {i}"`, 1-based). Never raises on a readable `issue` dict.
- Export nothing new from `issues/__init__.py` (import from the module directly).

## ALGORITHM

```
validate_issue_number(n)   # raises ValueError
repo = _get_repository() or raise BranchLookupError
_, result = requester.requestJsonAndCheck(POST, graphql_url, query, {owner, repo, issueNumber})
if (rl := graphql_rate_limit_error(result)): raise rl
repository = (result.get("data") or {}).get("repository"); issue = repository and repository.get("issue")
if not issue or not repository.get("id"): raise BranchLookupError(f"Issue #{n} not found")
return parse_issue_branch_candidates(repository["id"], issue)
```

## DATA

`IssueBranchCandidates` as above.

## Tests (write first)

`tests/github_operations/issues/test_issue_branch_candidates.py`:
- Parser: linked branch with ref + repository id; linked branch with `ref: null` → `name=None`; closing PR fields incl. `headRef: null` → `head_exists=False`, `headRepository: null` → `head_repository_id=None`; `None` node in each list → `unreadable` entry; PR node missing `headRefName` → unreadable; PR node without `state` → unreadable.
- Method (mock `_get_repository`, `_github_client` requester): sends the query via `requestJsonAndCheck`; partial response with `errors` + one null closing-PR node still returns the readable linked branch; `RATE_LIMITED` body → `GitHubRateLimitError`; `issue: null` → `BranchLookupError`; `_get_repository()` `None` → `BranchLookupError`; `GithubException` from the requester propagates; `issue_number=0` → `ValueError`.
- Regression: `get_linked_branch_and_closing_prs_or_none` still returns `(list[str], list[ClosingPRRef])` (one simple test).

## Commit

`feat(issues): repository-aware issue branch candidates query`
