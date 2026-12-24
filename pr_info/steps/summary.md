# Summary — Issue #520

fix(github_operations): rate-limit budget sticks when GitHub's reset time drifts; no traceback for a rate limit in `_get_repository`

## Goal

1. The process-wide rate-limit record (`rate_limit_status.py`) must not stick at an
   old, too high budget when GitHub's `X-RateLimit-Reset` drifts by a second or
   two between responses of one window.
2. A rate limit hit in `BaseGitHubManager._get_repository()` must log one ERROR
   line, without a traceback, and still raise.

## Architectural / design changes

### Budget record: window matching with a tolerance

`_merge(old, new)` used to compare `reset_at` exactly: a later reset won, an earlier
one was ignored. A reset 1 s later therefore made the record ignore every following
response carrying the earlier value, including the 403 with `remaining = 0`.

New rule, with a module constant `RESET_TOLERANCE = timedelta(seconds=5)`:

| `new.reset_at - old.reset_at` | Meaning | Result |
| --- | --- | --- |
| `> +5 s` | next window | `new` |
| `< -5 s` | stale (previous window) | `old`, unchanged |
| within ±5 s (inclusive) | same window | lower `remaining` kept whole; tie → `new`; if `old` is kept, only `observed_at` moves forward |

- The kept record always comes from one response, `reset_at` included. Consumers
  may see a reset up to 5 s early or late — accepted.
- The constant is not shared with `RESET_TOLERANCE` in `tools/traffic_log_report.py`
  (the report tool runs without the package installed; production code doesn't
  import from `tools/`). A comment links the two.
- Ignored stale responses are not logged.
- Unchanged: `_merge` runs inside the existing lock; `record_rate_limit` never raises;
  the public API (`RateLimitStatus`, `record_rate_limit`, `get_rate_limit_status`,
  `clear_rate_limit_status`) is the same.

### `_get_repository`: no decorator

`_get_repository` already logs a rate limit as one ERROR line and re-raises it.
Its `@log_function_call` decorator then logged the same exception again with a full
traceback. The decorator is removed, and so is its import, its only use in
`base_manager.py`. Side effects, accepted by the issue:
- The `ValueError` for a missing git remote also loses the decorator's ERROR line and
  traceback; the exception still reaches the caller.
- The decorator's DEBUG call, result and timing lines are gone. The method's own
  DEBUG diagnostics line stays.

## Files modified

| File | Change |
| --- | --- |
| `src/mcp_workspace/github_operations/rate_limit_status.py` | add `RESET_TOLERANCE`; tolerance in `_merge`; docstring |
| `tests/github_operations/test_rate_limit_status.py` | one test with a parameter table for the merge cases |
| `src/mcp_workspace/github_operations/base_manager.py` | remove `@log_function_call` from `_get_repository` and its import |
| `tests/github_operations/test_base_manager.py` | extend `TestGetRepositoryRateLimit.test_rate_limit_error_propagates` with log assertions |
| `docs/release-notes.md` | new `## Next minor release — … (#520)` section at the top; one line per step |

No files are created; no folders or modules are added. Release notes: step 1 adds
the section with a line for the reset-window tolerance; step 2 adds a line for the
dropped traceback and DEBUG lines in `_get_repository`. `docs/github-traffic.md`
needs no change: it already describes the 5 s tolerance (for the report tool).

## Steps

1. [step_1.md](./step_1.md) — reset tolerance in `_merge` (one commit)
2. [step_2.md](./step_2.md) — remove `@log_function_call` from `_get_repository` (one commit)

The steps are independent; either order works.
