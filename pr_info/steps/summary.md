# Summary — #511: GitHub tools in threads, fewer requests, stop after a connection failure

## Goal

1. A slow GitHub call must no longer block the other tools (e.g. `search_files`).
2. The GitHub read tools send fewer requests and stop after the first connection
   failure, so a weak connection costs one timeout (~30 s), not minutes.

## Architectural / design changes

### 1. GitHub tools run in threads — server only (`server.py`)

- `FastMCPSink.add` wraps every spec with `group == "workspace.github"` and
  `get_base_branch` (all sync) in an `async def` that runs the tool through
  `asyncio.to_thread`. `functools.wraps` keeps name, docstring and signature, so
  FastMCP builds the same schema. `ToolSpec.fn` stays unchanged: library users
  and `tests/toolset/test_toolset.py` (which pins the async tools) see no change.
- GitHub writes (`read_only=False`) share one `asyncio.Lock` per sink: they run
  one at a time, in the order sent, and hold no pool thread while waiting.
  Reads run freely.
- Before the first GitHub tool body runs, the worker thread imports the GitHub
  modules under a `threading.Lock` (`preload_github_modules()` in
  `toolset/_github_common.py`). The modules import each other in a circle;
  two first calls in parallel otherwise fail with "partially initialized
  module". Import at server start is not allowed (startup performance test).
  The helper lives in `toolset/` because `tach.toml` does not let `server`
  import `github_operations`.
- Accepted and documented: a cancelled write releases the lock while its thread
  still runs; GitHub, git and `check_branch_status` share the default pool; a
  read sent with a write may show the state before the write.

### 2. Stop after a connection failure (`github_operations/_client.py`)

- `ConnectionStop` — a tiny flag object. `enable_connection_stop(client, stop=None)`
  attaches it to a client (opt-in per call; mcp-coder may reuse clients).
- The existing request wrapper (`_install_traffic_log`) sets `stop.failed` on
  requests' `ConnectionError` / `Timeout` (same classes as `_network.py`);
  once set, every later request raises `ConnectionSkipped` (a
  `requests.ConnectionError` subclass) **without sending**. All existing error
  handlers therefore treat a skip like any network failure; helpers that
  swallow errors (e.g. `fetch_body_editor`) still stop later requests.
- `RetryError`, HTTP errors and permission errors do not set the flag.
- Used by `github_issue_view`, `github_subissue_list` and `get_base_branch`
  (one shared `ConnectionStop` across its two clients).

### 3. One GraphQL module for both reads (`github_operations/issues/graphql_reads.py`)

- `query_issue_links(manager, number)` — one static query: closing PRs + closer
  (parsed by the existing `issue_prs._parse`), linked branches, `blockedBy` and
  `blocking` (both `orderBy: {field: DEPENDENCY_ADDED_AT, direction: ASC}`).
- `query_sub_issue_rows(manager, owner, name, parent_number, first)` — the
  sub-issues with title, state, author, association, repository, open-blocker
  count (`issueDependenciesSummary.blockedBy`) and blockers.
- Shared: sent via `requestJsonAndCheck` (partial answers survive); every part
  is parsed on its own (null part → `None` = "unknown (lookup failed)"); no
  `data` → all parts `None`; `RATE_LIMITED` is detected with the existing
  `caching.errors.graphql_rate_limit_error`; states lower-cased; bot logins get
  `[bot]` back via `trust.bot_login`.
- Unreadable links stay derived from summary totals, so `format_dependency_text`
  and `format_blocked_marker` are unchanged.

### 4. `github_issue_view`: 2 requests, 3 with comments

- `IssueReadsMixin.get_issue_for_view(number, include_comments)` loads the issue
  once (identity check kept), reads "has comments" from the raw payload, and
  fetches comments 100 per page only when there are any. Comment conversion moves
  into one helper `comment_to_data`, shared with `get_comments_or_raise`.
- Orchestration moves to a new module `toolset/_issue_view.py`
  (`github_read.py` is close to 750 lines).
- After a successful load (and no connection failure), the issue's existing
  cache entry is updated by `update_cached_issue` in `issues/cache_links.py`:
  skipped when the entry is missing or newer; parent and link lists kept;
  `cached_at` stamped; poll stamps untouched; never fails the view.

### 5. `github_subissue_list`: 2 requests

- `SubIssuesMixin.list_sub_issue_rows(parent_number, max_results)`: REST parent
  load (rejects PRs, reports transferred issues), then one GraphQL query.
- Markers and work order read the rows directly; the per-child lookups
  (`blocker_lookups`, `BlockerLookup`, `_child_repo`) and the
  "degraded (rate limit)" output are deleted. A rate limit returns the normal
  rate-limit error; a connection failure a normal error message.

### Kept unchanged for mcp-coder

`list_sub_issues`, `query_issue_prs`, `list_dependencies`, `get_comments`,
`get_comments_or_raise`, `build_github_client` limits.

## Request counts (acceptance)

| Tool | Requests | Plus |
|---|---|---|
| `github_issue_view` | 2 (issue, GraphQL); 3 with comments | repo GET first time per process; base-branch trust lookup where it applies |
| `github_subissue_list` | 2 (parent, GraphQL) | repo GET first time per process |

## Files

### Created

| File | Purpose |
|---|---|
| `src/mcp_workspace/github_operations/issues/graphql_reads.py` | Both combined GraphQL queries and their parsing |
| `src/mcp_workspace/toolset/_issue_view.py` | `github_issue_view` orchestration |
| `tests/_fake_github_api.py` | Fake GitHub HTTP layer (patches `Requester.__requestRaw`), counts requests |
| `tests/test_server_github_threads.py` | Threads, write lock, schemas, fresh-process first calls |
| `tests/github_operations/test_client_connection_stop.py` | Stop flag |
| `tests/github_operations/issues/test_graphql_reads.py` | Query parsing |
| `tests/github_operations/issues/test_issue_view_read.py` | Single load, comments |
| `tests/github_operations/issues/test_cache_view_update.py` | Cache update after a view |
| `tests/github_operations/test_github_issue_view_requests.py` | View request counts, stop |
| `tests/github_operations/test_github_subissue_list_requests.py` | Sub-issue request counts, stop |

### Modified

| File | Change |
|---|---|
| `src/mcp_workspace/server.py` | Thread wrapper, write lock |
| `src/mcp_workspace/toolset/_github_common.py` | `preload_github_modules`; stop shared in `resolve_base_branch`; remove `dependency_refs`, `dependency_lines`, `blocker_lookups`, `BlockerLookup`, `blocked_markers`, `linked_branches` |
| `src/mcp_workspace/toolset/github_read.py` | View delegates to `_issue_view`; sub-issue list on rows; descriptions |
| `src/mcp_workspace/toolset/_work_order.py` | Works on rows; no degraded line |
| `src/mcp_workspace/toolset/checks.py` | `get_base_branch` enables the stop |
| `src/mcp_workspace/github_operations/_client.py` | `ConnectionStop`, `ConnectionSkipped`, `enable_connection_stop` |
| `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py` | `get_issue_for_view` |
| `src/mcp_workspace/github_operations/issues/comments_mixin.py` | `comment_to_data` helper |
| `src/mcp_workspace/github_operations/issues/sub_issues_mixin.py` | `list_sub_issue_rows` |
| `src/mcp_workspace/github_operations/issues/cache_links.py` | `read_cached_issues`, `update_cached_issue` |
| `tests/github_operations/_github_read_tools_helpers.py`, `tests/github_operations/test_github_read_tools_*.py`, `tests/github_operations/issues/test_sub_issues_mixin.py`, `tests/test_server_get_base_branch.py`, `tests/toolset/test_github_issue_view_body_file.py`, `tests/toolset/tool_schemas/*` | Follow the new calls / descriptions |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/LIBRARY_USE.md`, `docs/release-notes.md` | Docs |

### Deleted

| File | Reason |
|---|---|
| `tests/github_operations/test_blocker_lookups.py` | Tests `blocker_lookups`, which step 7 removes |

## Steps

One commit each.

1. Threads and write lock in the server sink, one-time GitHub import.
2. Stop flag on the GitHub client.
3. GraphQL query for an issue's links (`query_issue_links`).
4. Single issue load for the view (`get_issue_for_view`, `comment_to_data`).
5. Cache update after a view (`update_cached_issue`).
6. Rewire `github_issue_view`.
7. Rewire `github_subissue_list` (rows query, work order, no degraded line).
8. `get_base_branch` stops after a connection failure.
9. Docs: README, LIBRARY_USE, ARCHITECTURE, release notes.
