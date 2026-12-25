# Step 1 — Branch lookup ignores timeline PRs that only mention the issue

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly: tests first (the epic-PR test must fail before the change), then the code. Change only the files listed in this step. One commit for the whole step.

## Goal

`resolve_branch_for_issue` must not return the branch of a PR that only mentions the issue (e.g. `epic/session-restart` for a sub-issue). A timeline PR counts only if it is from the issue's own repository and its head branch belongs to the issue, or it closes the issue. Branch matches win. Adds the shared check "the branch belongs to the issue" that step 2 reuses.

## WHERE

- `src/mcp_workspace/github_operations/issues/branch_naming.py` (`branch_belongs_to_issue` and the timeline-PR filter `issue_timeline_prs`, both module-level)
- `src/mcp_workspace/github_operations/issues/branch_manager.py` (currently 694 lines; the file-size limit is 750 — only the query, the request/error handling and the call to `issue_timeline_prs` go here; the filter lives in `branch_naming.py`)
- `docs/release-notes.md`

## WHAT

```python
# branch_naming.py
def branch_belongs_to_issue(branch: str, issue_number: int) -> bool:
    """True when the branch name starts with "<N>-"/"<N>_", optionally after a "prefix/"."""

# branch_naming.py, module-level, next to branch_belongs_to_issue
def issue_timeline_prs(
    issue_data: dict[str, Any], issue_number: int, this_repo: str
) -> list[dict[str, Any]]:
    """Timeline nodes of the PRs that count for the issue."""
```

## HOW

- `branch_belongs_to_issue` uses the regex `_pattern_lookup` builds today: `re.search(r"(^|/)" + str(issue_number) + r"[-_]", branch)`.
- `_pattern_lookup` drops its local `pattern` and calls `branch_belongs_to_issue(name, issue_number)` in both passes. No behaviour change.
- `_TIMELINE_PRS_QUERY`:
  - inside `... on PullRequest { ... }` add `repository { nameWithOwner }`
  - next to `timelineItems` add `closedByPullRequestsReferences(first: 100, includeClosedPrs: true) { nodes { number repository { nameWithOwner } } }`
  - this is the source for "closes the issue"; `willCloseTarget` is not used.
- Send `_TIMELINE_PRS_QUERY` through `requestJsonAndCheck` instead of `graphql_query` (the pattern of `get_issue_branch_candidates`), so one closing PR the token can't read doesn't fail the whole lookup (#440 rule):
  - `graphql_rate_limit_error(result)` → raise it (function-local import from `..caching.errors`, as in `get_issue_branch_candidates`);
  - an `errors` entry whose `path` starts with `["repository", "issue", "closedByPullRequestsReferences"]` is tolerated: null nodes are skipped, and a null or missing closing list reads as "no closing PRs";
  - any other `errors` entry → `BranchLookupError`, so every other failure still raises, as with `graphql_query`.
- `resolve_branch_for_issue`: after reading `issue_data`, replace
  `timeline_items = issue_data.get("timelineItems", {}).get("nodes", [])`
  with
  `timeline_items = issue_timeline_prs(issue_data, issue_number, f"{repo_owner}/{repo_name}")`
  (imported from `.branch_naming` with `branch_belongs_to_issue`; `branch_naming.py` adds `Any` to its `typing` import and still has no project imports).
  The 100-items debug log reads the raw node count before filtering. The open-PR step, closed-PR step and pattern fallback stay unchanged.
- Update the `resolve_branch_for_issue` docstring: steps 2 and 3 consider only PRs from this repository whose branch belongs to the issue or, if there are none, PRs that close it.
- Release notes: new entry "Next minor release — branch lookup: ignore PRs that only mention the issue (#526)", 1–2 bullets (behaviour change: an epic PR is no longer returned for a sub-issue).

## ALGORITHM

```
same_repo = [n for n in timeline nodes
             if n is CrossReferencedEvent, source has "state" and "headRefName",
             source.repository.nameWithOwner lower == this_repo lower]
closing = {node.number for node in closedByPullRequestsReferences.nodes (or [])
           if node.repository.nameWithOwner lower == this_repo lower}
by_branch = [n for n in same_repo if branch_belongs_to_issue(n.source.headRefName, issue_number)]
return by_branch or [n for n in same_repo if n.source.number in closing]
```

Missing or null connections/fields read as empty (`or {}` / `or []`); a source without a readable repository is dropped.

## DATA

- `branch_belongs_to_issue` → `bool`.
- `issue_timeline_prs` → list of timeline node dicts in the shape `_extract_prs_by_states` already reads, so that helper stays unchanged.
- `resolve_branch_for_issue` keeps returning `BranchLookup` (`found` / `ambiguous` / `not_found`).

## TESTS

Write first:

- `tests/github_operations/issues/test_branch_naming.py`: `branch_belongs_to_issue` — `1994-x`, `1994_x`, `feature/1994-x` → true; `19940-x`, `x1994-y`, `epic/session-restart`, `1994` → false.
- `tests/github_operations/issues/test_branch_manager_timeline_filter.py` (new; small local `_pr_node(number, state, head, repo="test-owner/test-repo")`, `_timeline(nodes, closing=())` and setup helpers, modelled on `test_branch_manager_resolve.py`):
  - only open PR `epic/session-restart`, not closing → not `found` with that branch (falls through to the pattern lookup; mock it to `not_found`). **Must fail before the change.**
  - open epic PR plus open `123-x` PR → `found 123-x` (today: `ambiguous`)
  - open hand-named branch `fix-thing` listed in `closedByPullRequestsReferences` → `found fix-thing`
  - branch match and a closing-only PR → the branch match wins
  - same-named `123-x` PR from `other/repo` → ignored
  - closed PRs: only a closed `epic/...` PR → no `repo.get_branch` probe for it; a closed `123-x` PR → found as today
  - closing-PR entry from another repository with the same number → does not count
  - partial answer: `data` with a `123-x` timeline PR and a null closing node, plus an `errors` entry with path `["repository", "issue", "closedByPullRequestsReferences", "nodes", 0]` → no exception, `found 123-x`
  - an `errors` entry with any other path → `BranchLookupError`
  - a RATE_LIMITED body returned by `requestJsonAndCheck` → the rate-limit error is raised

Update existing fixtures so they keep testing what they test (mock the timeline request on `requestJsonAndCheck` instead of `graphql_query`; move every `assert_not_called()` / call-count guard on the timeline query in `test_branch_manager_resolve.py`, `test_branch_manager_pr_fallback_a.py` and `test_branch_manager_pr_fallback_b.py` (e.g. `test_found_via_linked_branch`) onto `requestJsonAndCheck`, or it passes even when the timeline is queried; the timeline rate-limit test `test_timeline_rate_limited_body_raises` returns the RATE_LIMITED body from `requestJsonAndCheck` instead of raising `GithubException` from `graphql_query`; `test_linked_query_rate_limited_body_raises` and `test_get_linked_branches_rate_limited_body_returns_empty` stay on `graphql_query` unchanged, because the linked-branch query still uses it; add `"repository": {"nameWithOwner": "test-owner/test-repo"}` to every PR source, and use issue-matching head names, e.g. `123-feature`, where a test expects a PR's branch to be found):

- `tests/github_operations/issues/test_branch_manager_resolve.py`
- `tests/github_operations/issues/test_branch_manager_resolution.py`
- `tests/github_operations/issues/test_branch_manager_pr_fallback_a.py`
- `tests/github_operations/issues/test_branch_manager_pr_fallback_b.py`

Do not weaken an existing assertion to make it pass; if a test asserted that a non-matching branch is returned, change it to assert the new rule.

Slow / integration tests: none exercise `_TIMELINE_PRS_QUERY` against GitHub (`test_branch_manager_integration.py` covers branch creation only).
