# Step 1 — keep one record per window, report the lowest open one

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`) for issue #523. Work test-first: change and add the tests in `tests/github_operations/test_rate_limit_status.py` as described below, see them fail, then change `src/mcp_workspace/github_operations/rate_limit_status.py` until they pass. Update the docstrings and the two docs files. Run the project's checks as its rules require. Commit once: tests, implementation and docs together.

Precondition: `_merge` in `rate_limit_status.py` still takes `(old, new)` and `_records` still maps a key to one `RateLimitStatus`. If not, write one line to `pr_info/.blocked.txt` and stop.

## WHERE

- `src/mcp_workspace/github_operations/rate_limit_status.py`
- `tests/github_operations/test_rate_limit_status.py`
- `docs/github-traffic.md` ("Budget window" paragraph)
- `docs/release-notes.md` (new section at the top)

## WHAT

```python
_records: dict[tuple[str, str], list[RateLimitStatus]] = {}

def _live(windows: list[RateLimitStatus], now: datetime) -> list[RateLimitStatus]: ...
def _rank(status: RateLimitStatus) -> tuple[float, float]: ...
def _merge(
    windows: list[RateLimitStatus], new: RateLimitStatus, now: datetime
) -> list[RateLimitStatus]: ...
```

`record_rate_limit`, `get_rate_limit_status`, `clear_rate_limit_status`, `RateLimitStatus`, `RESET_TOLERANCE` and `_now` keep their signatures.

## HOW

- `record_rate_limit`, inside the lock: `now = _now()`, build `new` with `observed_at=now`, then `_records[key] = _merge(_records.get(key, []), new, now)`. The outer `try/except` stays, so it still never raises.
- `get_rate_limit_status`, inside the lock: `now = _now()`, then for each matching key `min(_live(windows, now), key=_rank)`. Nothing is written back.
- Add `import math` for `math.inf`. No other imports change, and `__init__.py` is untouched.

## ALGORITHM

```
_live(windows, now):
    open_ = [w for w in windows if w.reset_at > now]
    return open_ or [max(windows, key=reset_at)]      # windows is never empty

_rank(s):
    ratio = s.remaining / s.limit if s.limit > 0 else math.inf
    return (ratio, -s.reset_at.timestamp())            # min(): lowest ratio, then later reset

_merge(windows, new, now):
    rest = list(windows)
    near = [i for i, w in enumerate(windows) if abs(w.reset_at - new.reset_at) <= RESET_TOLERANCE]
    if near:
        old = rest.pop(min(near, key=lambda i: abs(windows[i].reset_at - new.reset_at)))
        expired_over_open = old.reset_at > now >= new.reset_at
        if new.remaining > old.remaining or expired_over_open:
            new = old._replace(observed_at=new.observed_at)
    return _live([*rest, new], now)
```

Within a window, the rule from #520 stays: the lower `remaining` is kept whole, a tie goes to the new response, and keeping the old record moves only `observed_at`.

Expiry guard: when the stored window is still open and the new response has already expired (`old.reset_at > now >= new.reset_at`), the old window is kept and only `observed_at` moves. Without it, an expired response with a lower `remaining` that lands within 5 s of an open window would replace that window: `_live` then drops it while another window is open (the low counter is lost), or keeps it as the only window (callers see "budget reset" too early).

## DATA

- `_records[(host, resource)]`: a non-empty list of windows. Either all are open, or a single expired one is kept.
- `get_rate_limit_status()`: a new `dict[str, RateLimitStatus]`, one entry per resource, as before.

## Docstrings and docs

- **Module docstring:** records are kept per `(api host, resource)` and window. One token can have two open windows of one resource, and the status reports the one with the least budget left.
- **`_merge`:** describe joining the closest window within `RESET_TOLERANCE`, the same-window rule, the expiry guard and pruning. Remove the "later wins / earlier is stale" wording.
- **`get_rate_limit_status`:** per resource, the open window with the lowest `remaining / limit`; on a tie, the later reset; the latest window if all have expired. Expiry uses the local clock.
- **`docs/github-traffic.md`, "Budget window" paragraph:** add that one token can have two open windows of one resource (`core` and `graphql`, resets minutes apart; the endpoint decides which one a request counts against). The report lists them as separate windows. `get_rate_limit_status()` keeps them apart and reports the open one with the least budget left.
- **`docs/release-notes.md`:** add a new section above #520, `## Next minor release — rate-limit record: two counters per token (#523)`, with one bullet:
  - The record keeps every open window.
  - It returns the one with the lowest `remaining / limit`.
  - Expired windows are dropped; if all have expired, the latest is kept.
  - Trade-off: callers slow down or pause when one counter is low, even if the other has room.

## TESTS

File: `tests/github_operations/test_rate_limit_status.py`.

**Clock helper**
- Add `RESET_AT = datetime.fromtimestamp(RESET, UTC)`.
- Add `_set_clock(monkeypatch, start) -> list[datetime]`: 20 values, 1 s apart from `start`, with `_now` patched to return them in order.
- The `clock` fixture returns `_set_clock(monkeypatch, T0)`. T0 is before every test reset.

**`test_merge_window`**
- Add a `start` column: the clock start as seconds relative to `RESET_AT`.
- Replace the `clock` parameter with `monkeypatch`, and set `clock = _set_clock(monkeypatch, RESET_AT + timedelta(seconds=start))`.
- `BEFORE = -3600`.
- Expected values: `second` is the second response with `clock[1]`, `first-moved` is the first response with `clock[1]`, and `first` is the first response with `clock[0]`.

| id | resource, limit | first (remaining, offset) | second | start | expected |
|---|---|---|---|---|---|
| drift-earlier | core 5000 | (3988, 1) | (0, 0) | BEFORE | second |
| drift-later | core 5000 | (0, 0) | (3988, 1) | BEFORE | first-moved |
| next-window | core 5000 | (0, 0) | (4999, 3600) | BEFORE | first |
| next-window-after-reset | core 5000 | (0, 0) | (4999, 3600) | 0 | second |
| search-rollover | search 30 | (0, 0) | (30, 60) | 0 | second |
| same-window-plus-5 | core 5000 | (100, 0) | (200, 5) | BEFORE | first-moved |
| same-window-minus-5 | core 5000 | (100, 5) | (200, 0) | BEFORE | first-moved |
| new-window-plus-6 | core 5000 | (100, 0) | (200, 6) | BEFORE | first |
| stale-minus-6 | core 5000 | (200, 6) | (100, 0) | BEFORE | second |
| stale-minus-6-expired | core 5000 | (200, 6) | (100, 0) | 1 | first |
| expired-joins-open | core 5000 | (100, 3) | (50, 0) | -1 | first-moved |
| tie-drift | core 5000 | (100, 0) | (100, 1) | BEFORE | second |
| two-counters | core 5000 | (942, 0) | (4221, 600) | BEFORE | first |
| two-counters-reversed | core 5000 | (4221, 600) | (942, 0) | BEFORE | second |
| two-counters-after-reset | core 5000 | (942, 0) | (4221, 600) | -1 | second |
| same-ratio | core 5000 | (100, 0) | (100, 600) | BEFORE | second |
| same-ratio-reversed | core 5000 | (100, 600) | (100, 0) | BEFORE | first |
| all-expired | core 5000 | (100, 0) | (200, 600) | 601 | second |
| all-expired-reversed | core 5000 | (200, 600) | (100, 0) | 601 | first |

**Adapted tests** (with the `clock` fixture)
- `test_later_reset_wins_even_with_higher_remaining` → rename to `test_lower_open_window_wins_over_later_reset`.
  - Send 10 left with reset `RESET`, then 4999 left with reset `RESET + 3600`.
  - Expect `remaining == 10`, `reset_at == RESET_AT` and `observed_at == clock[0]`.
- `test_older_reset_ignored` → rename to `test_earlier_reset_wins_while_open`.
  - Send 4999 left with reset `+3600`, then 10 left with reset `RESET`.
  - Expect `remaining == 10`, `reset_at == RESET_AT` and `observed_at == clock[1]`.

**New tests**
- `test_expiry_on_read_keeps_record_pruned_on_write`
  1. Set the clock start to `RESET_AT - 2 s`.
  2. Write windows with resets +0 and +600.
  3. Read at `RESET_AT`: the status shows the +600 window, and `_records[(HOST, "core")]` still has 2 entries.
  4. Write to the +600 window again: 1 entry is left.
- `test_zero_limit_ranked_last`
  - Use the `clock` fixture. Send a window with `limit` 0 and `remaining` 0 (reset +0), then one with 5000/4999 (reset +600).
  - The status shows the 5000 window, and nothing raises.
- `test_response_joins_closest_window`
  - Use the `clock` fixture. Send 100 left at reset +0 and 200 left at +6, then 50 left at +2.
  - The stored windows as `(remaining, reset offset)` are `{(50, 2), (200, 6)}`.

The other tests stay unchanged. Each one reads the status at most once and stays within the 20 clock values. Tests without a patched clock record one window each, so they pass before and after `RESET`.

**Slow or integration tests for this step:** none. The callers' unit tests (`test_client_rate_limit.py`, `test_ci_results_manager_logs.py`) must still pass unchanged.
