# Step 2 — Recording hooks in `_client.py` (wrapper + `increment`)

## LLM prompt
> Read `pr_info/steps/summary.md`, then implement **step 2** as described in `pr_info/steps/step_2.md`.
> Step 1 (`rate_limit_status.py`) is already merged on this branch. TDD: tests first, then the code.
> Use only the MCP tools listed in `.claude/CLAUDE.md`. Run pylint, pytest (`extra_args: ["-n", "auto"]`)
> and mypy; all must pass. Run `run_format_code`, then make exactly one commit with `git_commit`
> (explicit `paths`).

## Precondition
`src/mcp_workspace/github_operations/rate_limit_status.py` exists and exports `record_rate_limit`.
If not, write one line to `pr_info/.blocked.txt` and stop.

## WHERE
- Modify: `src/mcp_workspace/github_operations/_client.py`
- New: `tests/github_operations/test_client_rate_limit.py`
- Modify: `tests/github_operations/test_client_traffic_log.py` (two tests only)

## WHAT
```python
def build_github_client(token: str, base_url: str) -> Github: ...        # always installs the wrapper
def _install_traffic_log(client: Github, api_host: str | None) -> None: ...  # name kept, new parameter
class _LoggingGithubRetry(GithubRetry):
    def increment(self, method=None, url=None, response=None, error=None, _pool=None, _stacktrace=None) -> Retry: ...
```

## HOW
- `from .rate_limit_status import record_rate_limit` in `_client.py`.
- `build_github_client`: compute `api_host = urlsplit(base_url).hostname` once; pass it to `_LoggingGithubRetry(api_host=...)` and to `_install_traffic_log(client, api_host)`. Drop the `if config.get_traffic_log_dir() is not None` guard. Update the docstring: every client records the rate-limit budget; the traffic line is still written only when the log is on.
- `_install_traffic_log`: warning text becomes `"rate-limit budget and traffic log disabled: PyGithub internals changed"` (still contains "traffic log"; still once per process via `_warned_missing`). Docstring: always installed; records the budget; writes traffic lines only when the log is on.
- `traffic_log.py` is not changed: `log_request` already returns early when the log is off.

## ALGORITHM
Wrapper (inside `_install_traffic_log`):
```
start = monotonic()
try: status, headers, output = original(cnx, verb, url, ...)
except Exception as exc:
    if not exc._traffic_logged:                       # the hop that raised handles it once
        if cnx is None: record_rate_limit(api_host, getattr(exc, "headers", None))
        log_request(...); mark exc._traffic_logged
    raise
if cnx is None: record_rate_limit(api_host, headers)
log_request(...); return status, headers, output
```
`increment` (first lines, before `super().increment`):
```
if self.api_host is not None and (_pool is None or _pool.host == self.api_host):
    record_rate_limit(self.api_host, getattr(response, "headers", None))
new_retry = super().increment(...)   # may raise RateLimitExceededExceedsMaxWait — already recorded
... existing retry-line code unchanged ...
```
Docstring of `increment`: recording happens before `super()` because `super()` can raise for waits over `max_rate_limit_wait`.

## DATA
No new return values. Records land in `rate_limit_status` under `(api_host, resource)`.

## Tests
`test_client_traffic_log.py`:
- Replace `test_not_installed_when_off` with `test_installed_when_off_records_without_log_file`: with the log off, `RAW in vars(client.requester)`, a faked 200 response with rate-limit headers is recorded, and `tmp_path` stays empty.
- `test_missing_private_name_warns_once`: keep the "traffic log" filter; assert the warning also mentions "rate-limit budget".
- All other tests in this file and in `test_traffic_log.py` stay unchanged (traffic lines unchanged).

`test_client_rate_limit.py` (fake `Requester.__requestRaw` the same way `test_client_traffic_log.py` does; log off by default):
- Success: a REST call records `core` for `api.github.com` with all fields.
- GraphQL and search go through the same wrapper and record their own resource; `core` is unchanged. Drive both through the client, not by calling the faked `__requestRaw` directly, so the test shows PyGithub's own call path reaches the wrapper:
  - GraphQL: `client.requester.graphql_query(query, variables)` (or `client.requester.requestJsonAndCheck("POST", client.requester.graphql_url, input=...)`, as `fetch_review_data` does); the fake answers `POST …/graphql` with `x-ratelimit-resource: graphql` and a valid JSON body (`'{"data": {}}'`).
  - Search: iterate `client.search_issues("is:issue")` (e.g. `list(...)`); the fake answers `GET /search/issues…` with `x-ratelimit-resource: search` and a valid JSON body (`'{"total_count": 0, "incomplete_results": false, "items": []}'`).
- A response without `x-ratelimit-resource` records nothing.
- Failure: the fake raises `GithubException(403, ..., headers)` → recorded; it raises `RateLimitExceededExceedsMaxWait(403, ..., headers)` → recorded; the exception still propagates.
- Blob hop: a 302 follow with `cnx is not None` carrying rate-limit headers for a different resource name records nothing for that hop.
- GHE: `build_github_client("tok", "https://ghe.example.com/api/v3")` (use the `allow_test_ghes_hosts` fixture) records under `ghe.example.com`; `get_rate_limit_status()` for `api.github.com` stays empty.
- Malformed headers (`x-ratelimit-remaining: "abc"`) → the request still returns normally, nothing recorded.
- `increment`: `_LoggingGithubRetry(total=2, api_host="api.github.com").increment("GET", "/x", response=<403 stub with rate headers + Retry-After: 1>)` records; with `_pool` whose `host` is another host → nothing; with `api_host=None` → nothing.
- `increment` with an exhausted primary limit whose reset is far in the future and `max_rate_limit_wait=60` raises `RateLimitExceededExceedsMaxWait` **and** the record exists (reuse the stub pattern of `test_increment_rate_limit_over_cap_writes_nothing`).

## Checks
pylint, pytest (`-n auto`), mypy.
