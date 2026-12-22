# Step 2 — Stop after a connection failure: flag on the GitHub client

Read `pr_info/steps/summary.md` first (section "2. Stop after a connection failure").

## LLM prompt

> Implement step 2 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_2.md`. Tests first, then code. Only `_client.py` changes in
> `src/`; no tool uses the flag yet. One commit.

## WHERE

- `src/mcp_workspace/github_operations/_client.py`
- `tests/github_operations/test_client_connection_stop.py` (new)

## WHAT

```python
class ConnectionSkipped(requests.exceptions.ConnectionError):
    """Raised instead of sending a request after an earlier connection failure."""

@dataclass
class ConnectionStop:
    """Opt-in per call: once ``failed``, the clients it is attached to send nothing."""
    failed: bool = False

def enable_connection_stop(client: Github, stop: ConnectionStop | None = None) -> ConnectionStop:
    """Attach ``stop`` (a new one when None) to ``client``; return it.

    Passing the same object to several clients makes them stop together.
    """
```

## HOW

- The stop is stored on the requester (already typed `Any` in
  `_install_traffic_log`): `client.requester._mcp_connection_stop = stop`.
- The existing `wrapper` in `_install_traffic_log` reads it at call time with
  `getattr(requester, "_mcp_connection_stop", None)`. Clients without it behave
  exactly as today (mcp-coder reuses clients across calls).
- Connection failure = `requests.exceptions.ConnectionError` or `Timeout`, the
  same classes `_network.py` uses. `RetryError`, `GithubException` and any
  other exception do not set the flag.
- A skipped request writes no traffic-log line (nothing was sent); log it at
  DEBUG on the module logger.
- Do not change `build_github_client`'s timeout/retry limits.

## ALGORITHM

```
def wrapper(cnx, verb, url, ...):
    stop = getattr(requester, "_mcp_connection_stop", None)
    if stop is not None and stop.failed:
        logger.debug(...); raise ConnectionSkipped(f"skipped {verb} after a connection failure")
    try: ... original(...) ...
    except Exception as exc:
        if stop is not None and isinstance(exc, (ConnectionError, Timeout)): stop.failed = True
        ...existing logging...; raise
```

## DATA

`ConnectionStop(failed: bool)`. `ConnectionSkipped` is a
`requests.ConnectionError`, so `_format_error_message` renders it as
"network error: ConnectionSkipped" and every existing handler treats it as a
network failure.

## TESTS (write first)

`tests/github_operations/test_client_connection_stop.py`, using the raw-requester
patch pattern of `test_client_traffic_log.py` (or `tests/_fake_github_api.py`):
- `test_without_stop_every_request_is_sent` — after a `ConnectionError`, a second
  request is still sent (default behaviour unchanged).
- `test_connection_error_stops_later_requests` — with a stop enabled, the first
  request raises `ConnectionError`; the second raises `ConnectionSkipped`, and
  the fake saw exactly one request; `stop.failed` is True.
- `test_timeout_stops_later_requests` — same with `requests.Timeout`.
- `test_retry_error_and_http_error_do_not_stop` — `RetryError` and a
  `GithubException(403)` leave `stop.failed` False; the next request is sent.
- `test_shared_stop_across_clients` — two clients built by `build_github_client`
  with the same stop: a failure on the first makes the second skip.
- `test_skip_writes_no_traffic_line` — traffic log on (`log_dir` fixture pattern):
  the skipped request adds no line.
- `test_skipped_is_a_connection_error` — `isinstance(ConnectionSkipped(), requests.ConnectionError)`.

Slow / integration tests exercising this step: none.
