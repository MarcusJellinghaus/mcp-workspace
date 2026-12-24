# Step 1 — Reset tolerance in the rate-limit budget record

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`)
for issue #520. Tests first: add the test described below and run it. The two drift
rows must fail before the code change. If they already pass, write one line to
`pr_info/.blocked.txt` and stop. Then change `_merge`, run the project's checks, and
produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/rate_limit_status.py`
- `tests/github_operations/test_rate_limit_status.py`
- `docs/release-notes.md`

## WHAT

```python
from datetime import UTC, datetime, timedelta

# Resets this far apart still belong to one window: GitHub's X-RateLimit-Reset
# can drift by a second between responses. Same value as RESET_TOLERANCE in
# tools/traffic_log_report.py; not shared, the report tool runs without the
# package installed.
RESET_TOLERANCE = timedelta(seconds=5)

def _merge(old: RateLimitStatus | None, new: RateLimitStatus) -> RateLimitStatus: ...
```

Signature unchanged. `record_rate_limit` and the lock are not touched.

## HOW

- `timedelta` joins the existing `datetime` import.
- Rewrite the `_merge` docstring. It should say: resets at most `RESET_TOLERANCE`
  apart are one window. A reset beyond it later is a new window and wins; one beyond
  it earlier is stale and ignored. Within one window the response with the lower
  `remaining` is kept whole (`reset_at` included), a tie goes to the new one, and when
  the old record is kept only `observed_at` moves forward.
- `docs/release-notes.md`: add a section at the top,
  `## Next minor release — rate-limit record: reset drift, no traceback (#520)`,
  with one line, e.g.: "`get_rate_limit_status()`: resets at most 5 s apart count
  as one window, so a drifting `X-RateLimit-Reset` no longer keeps an old, too high
  budget; within a window the response with the lower `remaining` is kept whole."

## ALGORITHM

```
if old is None or new.reset_at - old.reset_at > RESET_TOLERANCE: return new
if old.reset_at - new.reset_at > RESET_TOLERANCE: return old
if new.remaining <= old.remaining: return new
return old._replace(observed_at=new.observed_at)
```

## DATA

Returns a `RateLimitStatus(limit, remaining, used, reset_at, observed_at)`: either
`new`, `old`, or `old` with `observed_at` taken from `new`.

## TESTS

File: `tests/github_operations/test_rate_limit_status.py`.

Add one test with a parameter table, `test_merge_window`. Each row is:
`(id, resource, limit, first (remaining, reset offset s), second (remaining, reset offset s), expected)`,
where `expected` is `"first"`, `"first-moved"` or `"second"`. Each row:
- records two responses with `_headers(...)`, passing the row's `resource` and
  `limit` and `used = limit - remaining`;
- builds the expected `RateLimitStatus` from the same `limit`, with
  `used = limit - remaining`, and reads the stored record with
  `get_rate_limit_status()[resource]`;
- uses the `clock` fixture;
- builds the expected record as a full `RateLimitStatus` and compares the stored
  record to it in **one equality assert**. This covers `limit`, `remaining`, `used`,
  `reset_at` and `observed_at`:
  - `"second"` → the second response, `observed_at = clock[1]`;
  - `"first-moved"` → the first response, `observed_at = clock[1]`;
  - `"first"` → the first response, `observed_at = clock[0]`.

| id | resource | limit | first | second | expected |
| --- | --- | --- | --- | --- | --- |
| drift-earlier | core | 5000 | 3988 @ +1 | 0 @ +0 | second |
| drift-later | core | 5000 | 0 @ +0 | 3988 @ +1 | first-moved |
| next-window | core | 5000 | 0 @ +0 | 4999 @ +3600 | second |
| search-rollover | search | 30 | 0 @ +0 | 30 @ +60 | second |
| same-window-plus-5 | core | 5000 | 100 @ +0 | 200 @ +5 | first-moved |
| same-window-minus-5 | core | 5000 | 100 @ +5 | 200 @ +0 | first-moved |
| new-window-plus-6 | core | 5000 | 100 @ +0 | 200 @ +6 | second |
| stale-minus-6 | core | 5000 | 200 @ +6 | 100 @ +0 | first |
| tie-drift | core | 5000 | 100 @ +0 | 100 @ +1 | second |

`tie-drift` pins the `<=` comparison in the ALGORITHM: on a tie within the
tolerance the new response is stored, with its `reset_at`.

Offsets are added to `RESET`; `reset_at = datetime.fromtimestamp(RESET + offset, UTC)`.
A small `_status(...)` helper may build the expected `RateLimitStatus`.

Keep `test_later_reset_wins_even_with_higher_remaining` and
`test_older_reset_ignored` unchanged; they must still pass.

Slow / integration tests exercising this step: none.
