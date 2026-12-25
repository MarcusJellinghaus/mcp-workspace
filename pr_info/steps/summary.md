# Summary — #526: PRs into epic branches in `github_issue_view`; filtered branch lookup; joined search blocks

Three independent changes, one step each:

| Step | Change | Main file |
|---|---|---|
| 1 | Branch lookup ignores timeline PRs that only mention the issue | `github_operations/issues/branch_manager.py` |
| 2 | `github_issue_view` shows same-repo timeline PRs whose branch belongs to the issue | `github_operations/issues/graphql_reads.py` |
| 3 | `search_files` / `search_reference_files` join overlapping context blocks | `file_tools/search.py` |

## Architectural / design changes

### One shared rule: "the branch belongs to the issue"

- New function `branch_belongs_to_issue(branch, issue_number)` in `issues/branch_naming.py`.
- It is the regex `_pattern_lookup` already uses: `(^|/)<N>[-_]` → `1994-x`, `feature/1994_x` match; `19940-x`, `epic/session-restart` don't.
- Used in three places: `_pattern_lookup` (step 1, no behaviour change), the branch-lookup PR filter (step 1) and the issue-view timeline filter (step 2).
- `branch_naming.py` has no project imports, so importing it from `branch_manager.py` and `graphql_reads.py` creates no cycle.

### Branch lookup (`resolve_branch_for_issue`): filter once, before the existing steps

- `_TIMELINE_PRS_QUERY` additionally reads each PR's `repository { nameWithOwner }` and the issue's `closedByPullRequestsReferences(includeClosedPrs: true)` (numbers + repository). Still one request, now sent through `requestJsonAndCheck`: an errored closing list reads as "no closing PRs"; any other error still raises.
- "Closes the issue" comes from `closedByPullRequestsReferences`, not from `willCloseTarget` (the issue measured `willCloseTarget` as unreliable for merged PRs; the closing-PR list is already used across this codebase).
- A new module-level function `issue_timeline_prs` in `branch_naming.py` (next to `branch_belongs_to_issue`, keeping `branch_manager.py` under its 750-line limit) filters the timeline nodes **once**:
  - only PRs from the issue's own repository (`repo_owner/repo_name`, case-insensitive)
  - the PRs whose branch belongs to the issue; if none, the PRs that close the issue
  - a PR that only mentions the issue is dropped
- The existing open-PR step, closed-PR step and pattern fallback run unchanged on the filtered nodes. Branch matches therefore win across open and closed PRs.
- Behaviour change: an issue whose only timeline PR is an epic PR (`epic/session-restart`) no longer resolves to that branch; it falls through to the pattern search.

### Issue view (`query_issue_links`): extend the existing query, reuse the existing parser

- `_ISSUE_LINKS_QUERY` gets a second timeline connection under the alias `prTimeline` (CROSS_REFERENCED_EVENT); the existing `timelineItems` (CLOSED_EVENT) for the `Closed:` line stays. Still one request.
- The PR field list is one string constant `_PR_FIELDS`, used by `closedByPullRequestsReferences` and by the timeline `source`, so the two never drift apart. The timeline source adds `headRefName`.
- A new helper adds the qualifying timeline PRs (same repo, branch belongs to the issue, not already listed) to the closing-PR nodes and passes the combined issue dict to the existing `issue_prs._parse`. No new PR type, sort or trust code: `_parse` builds the `IssuePR` rows, sorts them, and same-repo PRs carry `authorAssociation` for the existing trust rules.
- An unreadable `prTimeline` part shows the closing PRs only (no failure line).
- `issue_prs.py` (`query_issue_prs`, `_ISSUE_PRS_QUERY`, `_parse`) is not changed — mcp_coder uses it.

### Search (`search_paths` → `_scan`): join while scanning

- Only with `context_lines > 0`: a match whose window `[i-c, i+c]` overlaps or touches the previous block of the same file extends that block with the new lines only.
- A joined block: `{"file", "line": <first match>, "lines": [<every match>], "text"}`. A single match keeps today's shape (no `lines` key). `context_lines == 0` output is unchanged.
- `max_results` and `total_matches` count matches; the character and size budgets count only the added lines.
- Shortening instead of dropping:
  - in the scan, an extension that does not fit stops the collection and the block keeps the part that fit;
  - after the final `fit_prefix` in `_content_result`, a dropped joined block is put back trimmed to as many of its matches as fit.
- Both tools go through `search_paths`, so `search_reference_files` gets the same behaviour with no code of its own.

## Files created or modified

### Source

| File | Change |
|---|---|
| `src/mcp_workspace/github_operations/issues/branch_naming.py` | add `branch_belongs_to_issue` and the timeline-PR filter `issue_timeline_prs` |
| `src/mcp_workspace/github_operations/issues/branch_manager.py` | extend `_TIMELINE_PRS_QUERY`; send it via `requestJsonAndCheck`; `_pattern_lookup` uses the shared check; `resolve_branch_for_issue` calls `issue_timeline_prs`; docstring |
| `src/mcp_workspace/github_operations/issues/graphql_reads.py` | `_PR_FIELDS`, `prTimeline` alias in `_ISSUE_LINKS_QUERY`; add `_with_timeline_prs`; `_links_from_result` takes `issue_number` |
| `src/mcp_workspace/toolset/github_read.py` | `github_issue_view` docstring: which PRs are found |
| `src/mcp_workspace/file_tools/search.py` | `_scan` joins blocks; add `_cap_line`, `_trim_block`; `_content_result` puts back a trimmed block; docstrings |
| `src/mcp_workspace/toolset/read.py` | `context_lines` description of `search_files` |
| `src/mcp_workspace/toolset/reference.py` | `context_lines` description of `search_reference_files` |

### Docs

| File | Change |
|---|---|
| `README.md` | line about which PRs `github_issue_view` lists (edit in place: the file is at the 750-line limit) |
| `docs/release-notes.md` | one entry per step |

### Tests

| File | Change |
|---|---|
| `tests/github_operations/issues/test_branch_naming.py` | tests for `branch_belongs_to_issue` |
| `tests/github_operations/issues/test_branch_manager_timeline_filter.py` | **new**: the filter rules of the branch lookup |
| `tests/github_operations/issues/test_branch_manager_resolve.py`, `test_branch_manager_resolution.py`, `test_branch_manager_pr_fallback_a.py`, `test_branch_manager_pr_fallback_b.py` | timeline fixtures: add the PR repository and issue-matching branch names (or a closing-PR entry) so they keep testing what they test |
| `tests/github_operations/issues/test_graphql_reads.py` | timeline PRs in the view's links |
| `tests/file_tools/test_search_paths_join.py` | **new**: block joining, budgets, trimming |

No new folders or modules besides the two new test files.
