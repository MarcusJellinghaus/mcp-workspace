# Summary — #431 Show native issue dependencies in issue reads and search

Step 1 of epic #430. #432 and mcp_coder#1527 depend on `dependency_summary`, the
`IssueData` counts and `IssueManager.list_dependencies` from this issue.

## Goal

GitHub's native issue dependencies ("blocked by" / "blocking") become visible:

- `IssueData` carries `blocked_by_open`, `blocked_by_total`, `blocking_total`.
- `github_issue_view` shows `Blocked by:` / `Blocking:` lines.
- `github_issue_list` shows a `[blocked by N open]` marker and gains a `blocked` filter.
- `github_subissue_list` shows `[blocked by #3, owner/repo#5]` for open children with open blockers.
- `github_search` sends `advanced_search=true` for dependency qualifiers.
- The issue cache re-reads issues cached as blocked, since link changes don't move `updated_at`.

## Architectural / design changes

| Area | Change | Why |
|------|--------|-----|
| `issues/types.py` | `DependencySummary` NamedTuple + `dependency_summary(issue)` read `issue._rawData["issue_dependencies_summary"]`; `DependencyRef` NamedTuple and `DependencyKind` Literal. Module stays free of runtime PyGithub imports. | One place reads the summary; never triggers a lazy GET; #432 imports it from here. |
| `IssueData` | Three `NotRequired[int \| None]` keys, always set by `issue_to_data` (`None` = unknown). Readers use `.get()`. | mcp_coder filters on `blocked_by_open`; old cache entries lack the keys. |
| `IssueManager` list loop | PR detection from the raw payload (`"pull_request" in issue._rawData`); `blocked` filter applied before `issue_to_data` and before the `max_results` count. | Removes the per-item lazy GET; filtered-out issues cost no body-trust lookup. |
| `IssueManager.list_dependencies` | New method; `PaginatedList(Issue, requester, "/repos/{repo}/issues/{n}/dependencies/{kind}", {"per_page": 50})`. No `@_handle_github_errors`. | Cross-repo capable, no re-fetch of the issue, errors reach callers. |
| `base_manager.repo_full_name_from_api_url` | Small pure helper extracted from `_get_issue_checked`. | Reused for dependency items and sub-issue children (avoids lazy `.repository`). |
| `formatters.py` | Pure helpers: `format_dependency_ref`, `render_refs`, `format_dependency_text`, `format_blocked_marker`; `format_issue_view` gets `blocked_by` / `blocking` text kwargs; `format_issue_list` gets the marker slot and `blocked`. | Keeps `toolset/github_read.py` under the file-size limit; rendering stays testable without mocks. |
| `toolset/_github_common.py` | `dependency_refs` (None on failure, rate limit re-raised), `dependency_lines` (view), `blocked_markers` (sub-issue list). The first rate limit stops further lookups in that call. | One module owns lookup + fallback policy, next to the `linked_branches` precedent. |
| `github_operations/search.py` | `_TOKEN_START = r"(?:^|[\s(])"` shared by the regexes; `SearchSpec.needs_advanced_search`; sort/order validation and query wrapping only on that path; `search_issues_advanced` transport (direct `PaginatedList` on `/search/issues`). | `Github.search_issues` cannot send URL params; other queries stay unchanged. |
| Issue cache | `CACHE_SCHEMA_VERSION = 2`; a lower/missing version clears the parsed `last_full_refresh`, so both `_is_full_refresh_due` callers agree on one full refresh. New `issues/cache_dependencies.py` re-reads open issues cached as blocked on each incremental refresh. | Link events don't move `updated_at`; pre-upgrade entries would look unblocked for 24 h. |

### Output formats

- View (after the untrusted-summary line and `Linked branches`):
  `Blocked by: #12 (open), MarcusJellinghaus/mcp_coder#7 (closed)` · `Blocked by: none readable (2 total)` ·
  `Blocked by: #12 (open) (+1 not readable)` · `Blocked by: unknown (lookup failed)` ·
  `Blocking: 3 total` (lookup skipped after a rate limit). Omitted when the total is 0 or `None`.
- List row: `#12 [open] [blocked by 2 open] [untrusted @x] Title  labels`.
- Sub-issue row: `#12  open  [blocked by #3, owner/repo#5]  [untrusted @x] Title`; fallback `[blocked by 2 open]`. Closed children get no marker.
- Refs are relative to the repo the tool reads: `#N` for the same repo (case-insensitive), `owner/repo#N` otherwise.

### Rate-limit policy (tools)

`dependency_refs` swallows every error except rate limits. The first rate limit in a call
marks the lookup as failed (`unknown (lookup failed)` in the view, count marker in the
sub-issue list) and skips all further lookups in that call; skipped ones render their counts.

## Files

### Created

- `src/mcp_workspace/github_operations/issues/cache_dependencies.py`
- `tests/github_operations/issues/test_dependency_summary.py`
- `tests/github_operations/issues/test_manager_dependencies.py`
- `tests/github_operations/test_formatters_dependencies.py`
- `tests/github_operations/test_github_read_tools_dependencies.py`
- `tests/github_operations/test_search_advanced.py`
- `tests/github_operations/issues/test_cache_dependencies.py`

### Modified

- `src/mcp_workspace/github_operations/issues/types.py`
- `src/mcp_workspace/github_operations/issues/manager.py`
- `src/mcp_workspace/github_operations/base_manager.py`
- `src/mcp_workspace/github_operations/formatters.py`
- `src/mcp_workspace/github_operations/search.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- `src/mcp_workspace/toolset/_github_common.py`
- `src/mcp_workspace/toolset/github_read.py`
- `README.md`
- Tests: `tests/github_operations/issues/test_types.py`, `tests/github_operations/issues/test_manager.py`,
  `tests/github_operations/conftest.py`, `tests/github_operations/issues/test_cache_full_refresh.py`,
  `tests/github_operations/issues/test_cache_refresh.py`, plus any exact-dict assertion on manager output.

## Steps

| # | Commit |
|---|--------|
| 1 | `dependency_summary` + `IssueData` counts |
| 2 | List loop: raw-payload PR detection + `blocked` filter in the manager |
| 3 | `IssueManager.list_dependencies` + `repo_full_name_from_api_url` |
| 4 | Formatter helpers, view lines, list marker |
| 5 | `github_issue_view` dependency lines |
| 6 | `github_issue_list` `blocked` param + marker |
| 7 | `github_subissue_list` blocked markers |
| 8 | `SearchSpec`: shared prefix, `needs_advanced_search`, wrapping, sort/order validation |
| 9 | Advanced-search transport + `github_search` wiring |
| 10 | Cache schema version 2 forces one full refresh |
| 11 | Cache re-read of issues cached as blocked |
| 12 | README |

## Checks per step

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`run_lint_imports_check`, `check_file_size(max_lines=750)`; `run_format_code` before committing.
