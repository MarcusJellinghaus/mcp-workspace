# Summary — query_issue_prs: PR created / merged / closed times, public API (#494)

## Goal

mcp-coder's hub needs the times when an issue's closing PRs were opened, merged and closed. `query_issue_prs` already returns those PRs in one GraphQL request; this change:

1. adds three timestamps to each `IssuePR`, read from the same request;
2. exports `IssuePR`, `IssuePRs` and `query_issue_prs` from `mcp_workspace.github_operations.issues`.

`github_issue_view` output and tool schemas are unchanged.

## Architectural / design changes

- **Data model (`IssuePR` NamedTuple):** three new trailing fields `created_at`, `merged_at` and `closed_at`, typed `str | None` with default `None`. Existing positional constructions (6 arguments) keep working. Names are snake_case, like `PullRequestData` / `EventData` / `CommentData`.
- **Values:** raw GraphQL ISO 8601 strings with `Z` (e.g. `2026-12-01T10:20:30Z`), no parsing and no `datetime` conversion. They are read with `.get()`, so a missing key gives `None`. `mergedAt` / `closedAt` are null unless the PR is merged / closed.
- **Query (`_ISSUE_PRS_QUERY`):** the `closedByPullRequestsReferences` nodes also request `createdAt mergedAt closedAt`. The request count stays at one.
- **Public API:** `mcp_workspace.github_operations.issues` exports the three names, as it already does for `refresh_issue_in_cache` etc. There is no `IssueManager` method and no export from the top-level `github_operations`. Callers use `query_issue_prs(issue_manager, n)`, because `IssueManager` is a `BaseGitHubManager`.
- **Unchanged:**
  - `query_issue_prs` still returns `None` on any failure and never raises.
  - `formatters._issue_pr_lines` reads none of the new fields.
  - `toolset/github_read.py` keeps its lazy deep import.
- **Imports:** `issue_prs` imports only `..trust`, which has no imports, so the export adds no import cycle and no startup cost (the `issues` package already loads PyGithub via `IssueManager`).

## Files modified

| File | Change |
|------|--------|
| `src/mcp_workspace/github_operations/issues/issue_prs.py` | query fields, `IssuePR` fields and docstring, `_parse` reads the times (step 1) |
| `tests/github_operations/issues/test_issue_prs.py` | parametrized time test; query-field assertion in `test_success` (step 1) |
| `vulture_whitelist.py` | only if vulture flags the new fields (step 1) |
| `src/mcp_workspace/github_operations/issues/__init__.py` | import and `__all__` entries, docstring line (step 2) |
| `tests/github_operations/issues/test_issues_exports.py` | export test (step 2) |
| `docs/release-notes.md` | new "Next minor release" section (step 1), import-path line (step 2) |

No files or folders are created apart from these plan files.

## Steps

1. [step_1.md](step_1.md): PR times on `IssuePR` and in the query.
2. [step_2.md](step_2.md): export `IssuePR`, `IssuePRs` and `query_issue_prs` from `github_operations.issues`.
