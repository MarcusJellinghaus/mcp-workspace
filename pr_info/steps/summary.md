# Summary — #440 github_issue_view: show the issue's PRs and how it was closed

## Goal

`github_issue_view` always shows the issue's PRs and, for a closed issue, how it
was closed — from one extra GraphQL request. Callers no longer need
`github_search` + `github_pr_view` to get from an issue to its PR (open issue
whose linked branch GitHub removed, or closed issue whose head branch was
deleted).

## Output

After the existing header lines (`State:`, optional
`Contains text from untrusted authors:`, optional `Linked branches:`), PR lines
first, then the `Closed` line:

```
PR: #12 open → main
PR: #13 open (draft) → main
PR: #14 merged → main
PR: #15 closed → main
PR: other/repo#3 merged → main
PR: [untrusted @mallory] #16 open → main
Closed: completed by PR #14
```

- PR order: this repo's PRs by number, then other repos' PRs by `owner/repo#N`.
- `Closed:` forms: `completed by PR #N` / `completed by commit <sha7>` /
  `completed by PR owner/repo#N` / `completed by commit owner/repo@<sha7>` /
  `completed` (no or unknown closer) / `not planned` / `duplicate`; bare `Closed`
  when `stateReason` is missing (old issues).
- Open issue without PRs → no line. Lookup failed (incl. rate limit, older GHES
  schema) → `PR: unknown (lookup failed)` and no `Closed` line. A PR number
  passed as the issue number (GraphQL `issue` null, no error) → no line.
- No PR titles or other free text → nothing to fence.

## Trust

- This repo's PR: trusted via author association OWNER / MEMBER / COLLABORATOR
  or `[github] trusted_commenters`.
- Another repo's PR: its association is relative to that repo, so the parser
  drops it (`association=None`); only `trusted_commenters` logins are trusted,
  and the allowlist is read.
- Bot authors are mapped with `bot_login` (`dependabot[bot]` form).
- Untrusted: `PR: [untrusted @login] …` (the line still starts with `PR:`).

## Architectural / design changes

- **New module `github_operations/issues/issue_prs.py`** — self-contained:
  - Two `NamedTuple`s: `IssuePR(ref, state, is_draft, base, author, association)`
    and `IssuePRs(prs=(), closed=False, state_reason=None, closer=None)`.
    `IssuePRs()` means "no data, no line"; `None` means "lookup failed".
  - `query_issue_prs(manager, issue_number) -> IssuePRs | None`: one GraphQL
    POST via `requester.requestJsonAndCheck` (not `graphql_query`, which raises
    on any `errors` key), so partial data survives an unreadable closing PR or
    closer. No retries. Any failure → `None`.
  - Pure `_parse(issue_node, this_repo) -> IssuePRs`: builds the reference
    strings (`#N` / `owner/repo#N`, closer `PR …` / `commit …`), sorts the PRs,
    clears other repos' associations, maps bots. Only the parser knows this
    repo's `full_name`, so the formatter needs no repo logic.
- **`formatters.format_issue_view`** gets `issue_prs: IssuePRs | None = IssuePRs()`.
  The default renders nothing, so whole-output tests stay green.
- **`toolset/github_read.github_issue_view`** calls `query_issue_prs` on the
  `IssueManager` it already builds (no new `IssueBranchManager`), after the
  not-found check and before `save_body`, inside a broad `try/except → None`.
  PR associations join the `allowlist_for` input.
- **Unchanged:** `IssueData`; `get_linked_branch_and_closing_prs_or_none` and its
  open-only query (#316) used by `checks/branch_status.py` and mcp_coder.
- **`issue_update` skill** reads the body via `body_file` and writes it back via
  `github_issue_edit(body_file=…)`, so header lines never leak into a body.

## Files

Created:
- `src/mcp_workspace/github_operations/issues/issue_prs.py`
- `tests/github_operations/issues/test_issue_prs.py`
- `tests/github_operations/test_formatters_issue_prs.py` (`test_formatters.py`
  is at 690 of 750 lines)

Modified:
- `src/mcp_workspace/github_operations/formatters.py`
- `src/mcp_workspace/toolset/github_read.py`
- `tests/github_operations/test_github_read_tools_issues.py`
- `tests/toolset/test_github_issue_view_body_file.py`
- `README.md`, `SECURITY.md`, `docs/release-notes.md`
- `.claude/skills/issue_update/SKILL.md`

## Steps

1. `issue_prs.py`: types, parser, query + tests.
2. Formatter: `issue_prs` parameter + tests.
3. Tool wiring in `github_issue_view` + test stubs + tool tests.
4. Docs and the `issue_update` skill.

## Out of scope

- PRs with neither `Closes #N` nor a manual link (callers fall back to
  `github_search`); PRs into a non-default branch unless linked by hand.
- `issue_update` skill copies in other repos.
