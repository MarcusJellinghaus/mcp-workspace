# Step 1 — `rate_limit_status.py`: record, parser, read API, exports

## LLM prompt
> Read `pr_info/steps/summary.md`, then implement **step 1** as described in `pr_info/steps/step_1.md`.
> TDD: write the tests first, then the module. Use only the MCP tools listed in `.claude/CLAUDE.md`.
> Run pylint, pytest (`extra_args: ["-n", "auto"]`) and mypy; all must pass. Run `run_format_code`,
> then make exactly one commit with `git_commit` (explicit `paths`). Do not touch other steps' files.

## WHERE
- New: `src/mcp_workspace/github_operations/rate_limit_status.py`
- New: `tests/github_operations/test_rate_limit_status.py`
- Modify: `src/mcp_workspace/github_operations/__init__.py` (import + `__all__`)
- Modify: `tests/github_operations/conftest.py` (autouse fixture)
- Modify: `tests/github_operations/test_package_exports.py`

## WHAT
```python
class RateLimitStatus(NamedTuple):
    limit: int
    remaining: int
    used: int
    reset_at: datetime      # UTC-aware
    observed_at: datetime   # UTC-aware

def record_rate_limit(host: str | None, headers: Mapping[str, Any] | None) -> None: ...
def get_rate_limit_status(api_host: str = "api.github.com") -> Mapping[str, RateLimitStatus]: ...
def clear_rate_limit_status() -> None: ...
def _now() -> datetime: ...   # datetime.now(UTC); tests monkeypatch it
def _merge(old: RateLimitStatus | None, new: RateLimitStatus) -> RateLimitStatus: ...
```
Module state: `_lock = threading.Lock()`, `_records: dict[tuple[str, str], RateLimitStatus] = {}`.

## HOW
- Stdlib only (`logging`, `threading`, `datetime`, `collections.abc`, `typing`). No import of `_client`, PyGithub or `traffic_log`.
- `__init__.py`: `from .rate_limit_status import RateLimitStatus, get_rate_limit_status`; add both to `__all__`.
- `tests/github_operations/conftest.py`: autouse fixture that calls `clear_rate_limit_status()` before and after each test (same shape as `reset_login_cache`).
- Module docstring states: records are per `(api host, resource)`, the token is not part of the key, a record is correct as of `observed_at` (the budget is shared across processes using the token), and recording never raises.

## ALGORITHM
```
record_rate_limit(host, headers):
  try:
    if not host or not headers: return
    h = {str(k).lower(): v for k, v in headers.items()}
    resource = h.get("x-ratelimit-resource"); if not resource: return
    limit, remaining, reset = int(float(h[...])) for limit/remaining/reset   # KeyError/ValueError -> caught
    used = int(float(h["x-ratelimit-used"])) if present else limit - remaining
    reset_at = datetime.fromtimestamp(reset, UTC)
    with _lock:   # _now() inside the lock: observed_at never goes backwards across threads
      new = RateLimitStatus(limit, remaining, used, reset_at, _now())
      _records[(host, str(resource))] = _merge(_records.get(key), new)
  except Exception: logger.debug("Ignoring malformed rate-limit headers", exc_info=True)

_merge(old, new):
  if old is None or new.reset_at > old.reset_at: return new
  if new.reset_at < old.reset_at: return old
  if new.remaining <= old.remaining: return new
  return old._replace(observed_at=new.observed_at)
```
`get_rate_limit_status`: under the lock, return `{res: s for (h, res), s in _records.items() if h == api_host}` (a new dict).

## DATA
- `get_rate_limit_status()` → `{}` before any record; otherwise e.g. `{"core": RateLimitStatus(5000, 4990, 10, reset_at, observed_at), "search": ...}`.

## Tests (`test_rate_limit_status.py`)
- Empty mapping before any record.
- Records all five fields; `reset_at` and `observed_at` are UTC-aware; `reset_at` equals the epoch in the header.
- Header names matched case-insensitively (`X-RateLimit-Remaining`); `"5000.0"` parses to `5000`.
- `used` derived as `limit - remaining` when `x-ratelimit-used` is missing.
- No record: missing `x-ratelimit-resource`; `headers=None`; `host=None`; missing `limit`/`remaining`/`reset`.
- Malformed values (`"abc"`, `"nan"`) and a non-mapping `headers` (e.g. `Mock()`) do not raise and do not record.
- Per resource: recording `search` leaves `core` unchanged.
- Per host: a record for `ghe.example.com` is only visible through `get_rate_limit_status("ghe.example.com")`.
- Out-of-order (monkeypatch `_now`): same `reset`, higher `remaining` later → keeps the lower `remaining`, `observed_at` is the newer one; same `reset`, lower `remaining` → replaced; later `reset` wins even with higher `remaining`; older `reset` is ignored.
- Mutating the returned mapping does not change the record.
- `clear_rate_limit_status()` empties the record.
- `test_package_exports.py`: `get_rate_limit_status` and `RateLimitStatus` importable and in `__all__`.

## Checks
pylint, pytest (`-n auto`), mypy. If `run_vulture_check` flags `get_rate_limit_status` / `RateLimitStatus` / `clear_rate_limit_status`, add them to `vulture_whitelist.py` in the existing style.
