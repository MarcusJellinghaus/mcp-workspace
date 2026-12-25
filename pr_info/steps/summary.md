# Summary — #523: rate-limit budget ignores the second GitHub counter of the same token

## Problem

GitHub reports two counters for one token: two `core` counters and two `graphql` counters, with resets minutes apart. `_merge` in `rate_limit_status.py` keeps one record per `(host, resource)`. A reset more than 5 s later replaces it, and one more than 5 s earlier is ignored. So the record follows the counter that resets later, even when the other one is nearly empty. The hub then shows, and paces polls by, a budget that is far too high.

## Design change

| Before | After |
|---|---|
| `_records: dict[(host, resource), RateLimitStatus]`, one record | `_records: dict[(host, resource), list[RateLimitStatus]]`, one record per window |
| A later reset (> 5 s) replaces the record; an earlier one is ignored | A response joins the closest stored window within 5 s (the same-window rule from #520 is unchanged), or else becomes a new window |
| No expiry | A window has expired when `reset_at <= now`. One helper, `_live`, drops expired windows and keeps the latest one if all have expired. It runs on write (pruning) and on read (filtering, stored data unchanged) |
| `get_rate_limit_status()` returns the stored record | It returns, per resource, the open window with the lowest `remaining / limit`. On a tie the later reset wins; `limit <= 0` ranks last |

Effects:
- The public API is unchanged: same function, same return type `Mapping[str, RateLimitStatus]`. Callers (the mcp-coder hub, `watch`) need no change.
- "An expired response never displaces an open window": a separate expired response is removed by `_live` as soon as any other window is open. One expired response that lands within 5 s of an open window needs a guard in `_merge`: when `old.reset_at > now >= new.reset_at`, the open window is kept and only `observed_at` moves.
- `_now()` is now also read in `get_rate_limit_status()`, inside the lock. Tests that patch `_now` use up one extra clock value per read.
- Intended trade-off: callers slow down or pause when one counter is low, even if the other has room.

Not in scope: there is no cap on the number of windows (expiry alone bounds it), and tokens are not part of the key (two accounts in one process: the lower budget wins). The coordinator's saved budget in mcp_coder is also out of scope.

## Why one step

The code change is about 40 lines in one module. Its tests, its docstrings and the two doc paragraphs all describe the same behaviour, so they are not independent parts. One commit keeps code, tests and docs consistent.

## Files

Modified, none created:

| File | Change |
|---|---|
| `src/mcp_workspace/github_operations/rate_limit_status.py` | Window list per key, `_merge` over a list, new `_live` and `_rank` helpers, read-time expiry; module, `_merge` and `get_rate_limit_status` docstrings |
| `tests/github_operations/test_rate_limit_status.py` | Clock helper with a start time, the `test_merge_window` table gains a `start` column and new rows, two adapted tests, three new tests |
| `docs/github-traffic.md` | "Budget window" paragraph: two open windows per resource and token |
| `docs/release-notes.md` | New section for #523 |

## Steps

1. [step_1.md](./step_1.md) — window list, expiry and lowest-ratio read, with tests and docs.
