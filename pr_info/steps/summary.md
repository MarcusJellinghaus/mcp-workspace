# Summary — #432: tools to add and remove native "blocked by" links

Step 2a of epic #430. Builds on #431 (PR #446): reuses `IssueManager.list_dependencies`,
`DependencyRef`, `format_dependency_ref` and `cache_dependencies.reread_blocked_issues`.

## Goal

- Two write tools, `github_issue_blocked_by_add(number, blocker, reference_name=None)` and
  `github_issue_blocked_by_remove(...)`, set native "blocked by" links, also across repos
  (workspace + reference projects only).
- The issue cache notices issues that became blocked, because link changes don't move `updated_at`.
- Removes duplicate or misgrouped integration tests (its own step).

## Architecture / design changes

| Layer | Change |
|---|---|
| `github_operations/issues/dependencies_mixin.py` (new) | `DependenciesMixin.write_blocked_by()`: fetches both issues (via `_fetch_issue` from `sub_issues_mixin`), pre-checks the current blockers with `list_dependencies`, writes with PyGithub `Issue.add_blocked_by` / `remove_blocked_by`, and reads the open-blocker count from the written issue's `issue_dependencies_summary` attribute. No `@_handle_github_errors`. |
| Errors | One error type: the GitHub layer raises plain `ValueError` with the final text (fetch errors labelled with the issue they came from; write errors as GitHub `message` + `errors[].message`). Rate limits are re-raised untouched. The toolset catches `(GithubException, RetryError, ValueError)` → existing `api_error()`, which stays unchanged. |
| `IssueManager` | Gains `DependenciesMixin` in its base classes (one line). |
| `toolset/github_dependencies.py` (new) | Blocker parsing (`N`, `#N`, `owner/repo#N`, issue URL), same-host check, allowed-repo map (workspace + reference projects, keyed by `(hostname, owner/repo)` lowercased), self-link check, reply rendering. No request before the write path. PyGithub/GitPython imported lazily. |
| `toolset/_github_common.py` | Gains `reference_name_text()` (moved from `github_write.py`). |
| `toolset/__init__.py` | `github_dependencies.register` in `_GROUPS`. |
| `github_operations/search.py` | `search_issues_advanced(..., per_page=None)`. |
| `github_operations/issues/cache_dependencies.py` | Re-read loop extracted into `_reread_keys()` (returns the re-read keys). New `blocked_search_query()` (the single source of the query), `search_blocked_numbers()` (one `is:blocked` advanced search, the patch point for tests) and `reread_newly_blocked_issues()`. `reread_blocked_issues()` now returns the keys it re-read. |
| `github_operations/issues/cache.py` | Step 5b2 runs both re-reads with one shared skip set. |

Single source of truth: GitHub. The tools never write to the cache.

## Files

### Created
- `src/mcp_workspace/github_operations/issues/dependencies_mixin.py`
- `src/mcp_workspace/toolset/github_dependencies.py`
- `tests/github_operations/issues/test_dependencies_mixin.py`
- `tests/github_operations/test_github_dependencies_tools.py`
- `tests/github_operations/issues/test_cache_newly_blocked.py`
- `tests/github_operations/test_github_dependencies_integration.py`
- `tests/toolset/tool_schemas/github_issue_blocked_by_add.json`
- `tests/toolset/tool_schemas/github_issue_blocked_by_remove.json`

### Modified
- `src/mcp_workspace/github_operations/issues/manager.py` (base-class list only)
- `src/mcp_workspace/github_operations/issues/cache_dependencies.py`
- `src/mcp_workspace/github_operations/issues/cache.py` (step 5b2 + header docstring)
- `src/mcp_workspace/github_operations/search.py` (`per_page`)
- `src/mcp_workspace/toolset/_github_common.py` (`reference_name_text`)
- `src/mcp_workspace/toolset/github_write.py` (uses the moved helper)
- `src/mcp_workspace/toolset/__init__.py` (`_GROUPS` + import)
- `tests/toolset/test_toolset.py` (`EXPECTED`)
- `tests/github_operations/test_github_write_tools_reference.py` (`_TOOL_CASES`, `_TOOL_IDS`)
- `tests/github_operations/issues/conftest.py` (autouse patch of `search_blocked_numbers`)
- `tests/github_operations/issues/test_cache_dependencies.py` (return value of `reread_blocked_issues`)
- `tests/github_operations/test_github_utils.py`, `tests/github_operations/test_github_integration_smoke.py`,
  `tests/github_operations/issues/test_manager_integration.py`, `tests/github_operations/issues/test_manager.py` (step 1)
- `README.md`, `docs/LIBRARY_USE.md`, `.claude/CLAUDE.md`, `SECURITY.md`, `tests/LLM_Test.md`

## Steps

1. Integration-test cleanup.
2. GitHub layer: `DependenciesMixin.write_blocked_by`.
3. Toolset: the two tools, parsing, allowed repos, registration and tool-list tests.
4. Documentation of the new tools.
5. Cache: `is:blocked` search re-reads issues that became blocked.
6. Integration test against the test repo.

## Decisions (from the issue, kept)

- Same-repo blocker forms build exactly one `IssueManager` and do no workspace-remote lookup.
- Pre-check with `list_dependencies` → "already blocked by <ref>" / "not blocked by <ref>".
- Reply `<ref>` is relative to the blocked issue's repo (`format_dependency_ref`).
- Post-write count from `issue.issue_dependencies_summary` (PyGithub updates the attributes from
  the write response, not `_rawData`), omitted when the summary is `None`.
- Cache search: one page of 100, this repo, issues only. A search rate limit or any search failure
  logs a warning and skips the step. A core rate limit from the re-reads propagates.
