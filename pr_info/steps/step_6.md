# Step 6 — Rewire `github_issue_view`: 2–3 requests, stop early, cache update

Read `pr_info/steps/summary.md` first (sections 2–4). Steps 2–5 provide
`enable_connection_stop`, `query_issue_links`, `get_issue_for_view` and
`update_cached_issue`. If any of them is missing, write one line to
`pr_info/.blocked.txt` and stop.

## LLM prompt

> Implement step 6 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_6.md`. Tests first, then code. Move the body of
> `github_issue_view` into `toolset/_issue_view.py`; the tool signature and output
> format stay the same. One commit.

## WHERE

- `src/mcp_workspace/toolset/_issue_view.py` (new)
- `src/mcp_workspace/toolset/github_read.py` — `github_issue_view` delegates; description
- `src/mcp_workspace/toolset/_github_common.py` — remove `dependency_lines`
  and `linked_branches` (only the view used them). Keep `dependency_refs`:
  `blocker_lookups` still calls it until step 7 removes both
- `docs/ARCHITECTURE.md` — section 10 gets the view's request flow
- `tests/github_operations/test_github_issue_view_requests.py` (new)
- update: `tests/github_operations/test_github_read_tools_issues.py`,
  `test_github_read_tools_dependencies.py`, `test_github_read_tools_reference.py`,
  `test_github_read_tools_errors.py`, `tests/toolset/test_github_issue_view_body_file.py`,
  `tests/toolset/tool_schemas/*` (description)
- `tests/toolset/test_github_issue_view_body_file.py` lies outside
  `tests/github_operations/`, so the `cache_dir` fixture does not reach it.
  Add an autouse fixture there that redirects
  `mcp_workspace.github_operations.caching._store.get_user_app_data_dir` to
  `tmp_path` (as `tests/github_operations/conftest.py` does), so the view's
  `_cache_baseline` / `update_cached_issue` never read or write the real
  `~/.mcp_coder` cache.

## WHAT

```python
# toolset/_issue_view.py
def view_issue(  # pylint: disable=too-many-arguments
    ctx: WorkspaceContext, number: int, *, include_comments: bool, max_lines: int,
    reference_name: str | None, include_linked_branches: bool, body_file: str | None,
) -> str:
    """Body of github_issue_view."""

def _dependency_texts(issue: IssueData, links: IssueLinks, repo: str) -> tuple[str | None, str | None]:
    """Values of the Blocked by / Blocking lines; None omits a line."""

def _cache_baseline(manager: IssueManager) -> dict[str, IssueData] | None:
    """read_cached_issues for the manager's repository; None on any failure."""
```

## HOW

- `github_read.github_issue_view` keeps its `Annotated` parameters and docstring;
  its body becomes `return view_issue(ctx, number, ...)`. `_issue_view` imports
  GitHub modules only inside functions (startup rule).
- `include_linked_branches` description: replace "Costs two extra GitHub
  requests" with "Comes from the same request as the PR line, no extra request".
- `stop = enable_connection_stop(manager._github_client)` and the baseline read
  run inside the same `try` as the load, so errors render through
  `github_read_error` as today.
- After a connection failure (`stop.failed`): skip `query_issue_links`
  (use `IssueLinks()`), and skip the cache update (a swallowed failure in the
  base-branch trust lookup must not cache an empty base branch).
- `_dependency_texts`: per kind, `None` when the payload total is not positive;
  else `format_dependency_text(refs, total, repo, skipped=links.rate_limited)`.
  `repo = repo_full_name(manager) or manager.repo_identifier.full_name` (repo is
  cached on the manager, no request).
- Linked branches: `links.linked_branches` when `include_linked_branches`, else None.
- Body file is still written after every fetch; the cache update runs last and
  never fails the view.

## ALGORITHM

```
target = check_body_target(ctx, body_file) if body_file else None
manager = issue_manager(ctx, reference_name)
try: stop = enable_connection_stop(manager._github_client); baseline = _cache_baseline(manager)
     issue, comments = manager.get_issue_for_view(number, include_comments)
except Exception as e: return github_read_error(e, manager, number)
links = IssueLinks() if stop.failed else query_issue_links(manager, number)
text = format_issue_view(... issue_prs=links.issue_prs, linked_branches=..., blocked_by/blocking ...)
if not stop.failed and baseline is not None: update_cached_issue(manager.repo_identifier, issue, baseline)
return text
```

## DATA

Output text unchanged in format. After a rate limit in the GraphQL query: PR and
linked branches "unknown (lookup failed)", blocker lines "N total". After a
failed query: all optional parts "unknown (lookup failed)", issue text shown.

## TESTS (write first)

`tests/github_operations/test_github_issue_view_requests.py` — real
`IssueManager(repo_url="https://github.com/owner/repo", github_token="t")`
returned by patching `mcp_workspace.toolset._issue_view.issue_manager`, HTTP
answered by `tests/_fake_github_api.py`; assertions on `fake.calls`:
- no comments → 3 requests on first use (repo, issue, GraphQL); a second view in
  the same process → 2.
- 2 comments, one page → +1 (comments, `per_page=100`).
- body with a Base Branch section by an untrusted author, last edited by a
  login not on the allowlist (the autouse fixture empties it) → +2: the editor
  GraphQL lookup, then `GET /user` from `_cached_login` (the login cache is
  cleared for every test). An editor on the allowlist would be +1.
- `include_linked_branches=True` → same count; branch names shown.
- GraphQL `ConnectionError` → no later request; PR / linked / blockers
  "unknown (lookup failed)"; issue text shown.
- editor lookup `ConnectionError` (swallowed) → GraphQL not sent; cache entry
  unchanged.
- comments request `ConnectionError` → error result, GraphQL not sent.
- GraphQL `RATE_LIMITED` with `blocked_by_total=2` → "Blocked by: 2 total".
- partial GraphQL answer (`blockedBy` null) → "Blocked by: unknown (lookup failed)",
  "Blocking:" filled.
- unreadable blockers: payload `total_blocked_by=3`, GraphQL lists 1 →
  "(+2 not readable)"; lists 0 → "none readable (3 total)".
- cache: seeded older entry for `owner/repo#5` (via `cache_dir`) → updated after
  the view; no entry → none created.
- traffic log on (`log_dir` pattern of `test_client_traffic_log.py`): every line
  for this call names `github_issue_view` in its call chain.

Update existing tests to the new calls: mock `get_issue_for_view` instead of
`get_issue_or_raise` + `get_comments_or_raise`, and patch
`mcp_workspace.github_operations.issues.graphql_reads.query_issue_links`
instead of `issue_prs.query_issue_prs` / `IssueBranchManager` /
`list_dependencies`. Keep the rendered-output assertions; request assertions
change to "`query_issue_links` called once, `list_dependencies` not called".

In `tests/github_operations/test_github_read_tools_dependencies.py` (the
autouse `issue_prs_lookup` fixture patches `query_issue_links` instead):
- `test_view_without_links_makes_no_request` — rewrite (rename
  `test_view_without_totals_renders_no_lines`): totals 0 / None and a GraphQL
  answer that lists blockers → no "Blocked by:" / "Blocking:" lines;
  `query_issue_links` called once; `list_dependencies` not called.
- `test_view_with_keys_missing_makes_no_request` — rewrite (rename
  `test_view_with_keys_missing_renders_no_lines`): same assertions for an
  `IssueData` without the dependency keys.
- `test_view_rate_limit_skips_further_lookups` — rewrite (rename
  `test_view_rate_limit_renders_totals`): `IssueLinks(rate_limited=True)`
  with totals 2 / 3 → "Blocked by: 2 total" and "Blocking: 3 total"; issue
  text shown; `query_issue_links` called once.
- `test_view_only_blocking_runs_one_lookup` — rewrite (rename
  `test_view_only_blocking_renders_one_line`): totals 0 / 1, links with
  `blocking=[#9 open]` → "Blocking: #9 (open)", no "Blocked by:" line;
  `query_issue_links` called once.

Slow / integration tests exercising this step: `github_integration` tests that
call `github_issue_view` (e.g. `tests/github_operations/test_github_dependencies_integration.py`,
`test_github_issue_links_integration.py`) — run only if the GitHub API path
changes them; they need credentials.
