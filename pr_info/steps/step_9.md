# Step 9 — Docs: README, LIBRARY_USE, ARCHITECTURE, release notes

Read `pr_info/steps/summary.md` first. Steps 1–8 are done.

## LLM prompt

> Implement step 9 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_9.md`. Docs only; follow the Writing style rules in
> `.claude/CLAUDE.md`. One commit.

## WHERE

- `README.md`
- `docs/LIBRARY_USE.md`
- `docs/ARCHITECTURE.md`
- `docs/release-notes.md`

## WHAT / HOW

- `README.md`
  - Near the GitHub tools: GitHub tools and `get_base_branch` run in threads;
    GitHub writes run one at a time in the order sent; a view sent with a write
    may show the state before it — read results in a later step.
  - GitHub Enterprise note (next to the existing "Older GitHub Enterprise
    Server versions …" line): where the schema lacks `blockedBy` or
    `subIssues`, the combined query fails, so `github_issue_view` shows PR,
    linked branches and blockers as "unknown (lookup failed)", and
    `github_subissue_list` returns an error.
- `docs/LIBRARY_USE.md`
  - `ToolSpec.fn` of the GitHub tools stays synchronous; threads and the
    write lock are added only by the server's `FastMCPSink`. A library caller
    running tools concurrently does the same.
  - `enable_connection_stop(client, stop=None)` / `ConnectionStop` /
    `ConnectionSkipped` in `github_operations._client`: opt-in per call;
    clients without it are unchanged.
- `docs/ARCHITECTURE.md` — section 10 (from steps 1 and 6): add
  `graphql_reads.py` (both combined queries, partial answers, rate limits) and
  the stop flag in the request wrapper; list `_issue_view.py`.
- `docs/release-notes.md` — new top section "Next minor release — GitHub tools
  in threads, fewer requests (#511)":
  - GitHub tools and `get_base_branch` run in threads; writes serialised.
  - `github_issue_view`: 2 requests, 3 with comments (plus repo / trust lookup);
    updates an existing issue-cache entry.
  - `github_subissue_list`: 2 requests; a rate limit returns the rate-limit
    error; "degraded (rate limit)" is gone (breaking for parsers of that line);
    connection failures return an error message instead of a raw tool error.
  - After a connection failure, the call sends no further GitHub request.
  - New library API: `enable_connection_stop`, `ConnectionStop`,
    `ConnectionSkipped`; `IssueManager.get_issue_for_view`,
    `IssueManager.list_sub_issue_rows`, `SubIssueRow`, `IssueLinks`,
    `query_issue_links`, `update_cached_issue`, `read_cached_issues`.
  - GitHub Enterprise: schema without `blockedBy` / `subIssues` → see README.

## ALGORITHM

None.

## DATA

None.

## TESTS

None (docs only). `tests/test_tool_descriptions.py` is unaffected.

Slow / integration tests exercising this step: none.
