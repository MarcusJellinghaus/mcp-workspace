# Summary — #452 Rate-limit budget readout, label timeline and PR approval state

Part of epic MarcusJellinghaus/mcp_coder#1561 (step MW3: W-4, W-5, W-6). The issue text is the
specification; this file condenses it and records the design decisions taken in planning.

## Goals

| Part | What library callers get |
|---|---|
| W-4 rate-limit budget | `get_rate_limit_status(api_host="api.github.com") -> Mapping[str, RateLimitStatus]`: the last seen `limit` / `remaining` / `used` / `reset_at` / `observed_at` per resource (`core`, `search`, `graphql`, …), from every client in the process. |
| W-5 label timeline | `get_issue_events(n, event_types=[LABELED, UNLABELED, CLOSED, REOPENED])`: several event types in one call, `per_page` 100, oldest first. |
| W-6 PR approval state | `PRFeedback["approvals"]`: list of `ApprovalData` from the GraphQL response that is already fetched. Absent = unknown. |

## Architectural / design changes

### W-4: process-wide rate-limit record
- **New module `github_operations/rate_limit_status.py`**, stdlib only. Holds:
  - `RateLimitStatus` (NamedTuple: `limit`, `remaining`, `used` `int`; `reset_at`, `observed_at` UTC-aware `datetime`);
  - a module-level dict `{(api_host, resource): RateLimitStatus}` guarded by a `threading.Lock`;
  - `record_rate_limit(host, headers)` — the only writer. It parses `x-ratelimit-*` headers (case-insensitive, `int(float(v))`), skips anything without `x-ratelimit-resource`, derives `used = limit - remaining` when missing, applies the out-of-order rule, and **never raises**. It accepts `None` host or headers, so call sites need no checks;
  - `get_rate_limit_status(api_host)` — the in-memory read (a copy);
  - `clear_rate_limit_status()` — for tests.
- **Out-of-order rule:** a later `reset` wins; an older `reset` is ignored; the same `reset` keeps the lower `remaining` (with its `limit` / `used`) but `observed_at` moves to the newer observation.
- **Dependency direction:** `_client.py` and `ci_results_manager.py` import `rate_limit_status`, never the reverse. `traffic_log.py` is unchanged and stays stdlib-only.
- **Recording points** (three, all required by the issue):
  1. `_client._install_traffic_log`'s `__requestRaw` wrapper is now **always installed** (it used to be installed only when the traffic log was on). It records on success and from `exc.headers` in its `except` branch, and writes the traffic line only when the log is on (`log_request` already returns early when it is off). Hops with `cnx is not None` (blob hosts) are not recorded. The host is `urlsplit(base_url).hostname`, captured by the wrapper.
  2. `_LoggingGithubRetry.increment` records `response.headers` **before** `super().increment` (which raises `RateLimitExceededExceedsMaxWait` for long waits). It records only when `api_host` is set and `_pool is None or _pool.host == api_host`.
  3. `CIResultsManager._download_and_extract_zip` (plain `requests.get`) records `first.headers` under `urlsplit(url).hostname`, before `raise_for_status`.
- The function name `_install_traffic_log` is kept (fewer test changes); its docstring and the "PyGithub internals changed" warning text now mention the rate-limit budget too (the warning still contains "traffic log").
- Exports: `get_rate_limit_status`, `RateLimitStatus` from `github_operations/__init__.py`.

### W-5: `get_issue_events(..., event_types=...)`
- New module-level helper `_list_issue_events(manager, issue)` in `issues/events_mixin.py`: `PaginatedList(IssueEvent, manager._github_client.requester, f"{issue.url}/events", {"per_page": 100}, headers={"Accept": Consts.mediaTypeLockReasonPreview})` — the `issue_reads_mixin._issue_refs` pattern. It replaces `issue.get_events()` on **both** paths, so `PullRequestCache._label_events` (unbound call) also gets `per_page` 100. It is the single patch point for tests.
- `event_type` and `event_types` merge into one `wanted` set of event names; one filter loop. `event_type` keeps its position and behaviour.
- Validation: both given → `ValueError`; `event_types` empty → `ValueError`.
- Unavailable repository: the `event_types` path raises `RuntimeError(self._last_repository_error or "Repository not accessible")`; the single-type path keeps returning `[]`.
- Not cached.

### W-6: `PRFeedback.approvals`
- New `ApprovalData` TypedDict (`author`, `submitted_at`, `author_association`) in `pr_types.py`; `PRFeedback.approvals: NotRequired[list[ApprovalData]]`.
- New sibling parser `_parse_approvals(pr_data)` in `_pr_feedback_sources.py` (`APPROVED` nodes of `latestOpinionatedReviews`, page 1 only); returns `None` (unknown) when `latestOpinionatedReviews` is null or missing, e.g. a partial page-1 reply.
- `fetch_review_data` returns a 5-tuple `(threads, resolved_count, changes_requested, approvals, error)`; `approvals` is `None` at the early return (`pr_data is None`), which is how "unknown" reaches the caller.
- `_collect_pr_feedback` adds the `approvals` key only when it is not `None`; the `except` fallback and `_empty_pr_feedback` leave it out.
- PR cache: no code change and no `PRS_CACHE_VERSION` bump; an entry stored before this change has no `approvals` key, and callers read it with `.get("approvals")` → `None` (unknown).

## Planning decisions (not spelled out in the issue)
1. `observed_at` is local `datetime.now(UTC)` at recording time (through a module-level `_now()` so tests can control it).
2. Same `reset` with a higher new `remaining`: keep the old record whole and only replace `observed_at` (`old._replace(observed_at=new.observed_at)`), so `limit` / `remaining` / `used` always come from one response.
3. The single-type `event_type` path also uses `_list_issue_events` (fewer requests for `define_labels` and `_label_events`, same results).
4. `fetch_review_data` returns `None`, not `[]`, for approvals when `pr_data` is missing.
5. New hook tests for W-4 go in a new `tests/github_operations/test_client_rate_limit.py`, so `test_client.py` and `test_client_traffic_log.py` stay small; `test_client_traffic_log.py` gets only the two changes the issue names.

## Files

### Created
- `src/mcp_workspace/github_operations/rate_limit_status.py`
- `tests/github_operations/test_rate_limit_status.py`
- `tests/github_operations/test_client_rate_limit.py`
- `tests/github_operations/issues/test_events_integration.py`
- `tests/github_operations/test_pr_feedback_approvals.py`

### Modified
- `src/mcp_workspace/github_operations/__init__.py` — exports
- `src/mcp_workspace/github_operations/_client.py` — wrapper always installed, recording in wrapper and `increment`
- `src/mcp_workspace/github_operations/ci_results_manager.py` — recording in `_download_and_extract_zip`
- `src/mcp_workspace/github_operations/issues/events_mixin.py` — `_list_issue_events`, `event_types`
- `src/mcp_workspace/github_operations/pr_types.py` — `ApprovalData`, `PRFeedback.approvals`
- `src/mcp_workspace/github_operations/_pr_feedback_sources.py` — `_parse_approvals`, 5-tuple
- `src/mcp_workspace/github_operations/pr_feedback_mixin.py` — unpack sites, optional key
- `tests/github_operations/conftest.py` — autouse `clear_rate_limit_status()` fixture
- `tests/github_operations/test_package_exports.py`
- `tests/github_operations/test_client_traffic_log.py` — replace `test_not_installed_when_off`, update the warning test
- `tests/github_operations/test_ci_results_manager_logs.py`
- `tests/github_operations/issues/test_events_mixin.py`
- `tests/github_operations/caching/_pr_cache_test_helpers.py`
- `tests/github_operations/caching/test_pull_requests_results.py`
- `vulture_whitelist.py` — only if `run_vulture_check` flags the new public names

### Unchanged on purpose
- `src/mcp_workspace/traffic_log.py` (stays stdlib-only, no rate-limit code)
- `src/mcp_workspace/github_operations/caching/pull_requests.py` (`_label_events` call and `PRS_CACHE_VERSION` unchanged)

## Steps
1. `rate_limit_status.py`: record, parser, read API, exports — [step_1.md](./step_1.md)
2. Recording hooks in `_client.py` (wrapper + `increment`) — [step_2.md](./step_2.md)
3. Recording in `_download_and_extract_zip` — [step_3.md](./step_3.md)
4. `get_issue_events(event_types=...)` with `per_page` 100 — [step_4.md](./step_4.md)
5. `PRFeedback.approvals` — [step_5.md](./step_5.md)

Each step is one commit: tests first, then the implementation, then pylint, pytest (`-n auto`), mypy all green.
