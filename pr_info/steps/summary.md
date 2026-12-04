# Summary — #448: git push retry covers transient rejections and 502/503/504, `attempts` keyword (default 2)

## Problem

#421 retries a push only for GitHub HTTP 500, with a fixed schedule of 3 attempts (waits 5 s, 15 s). Two gaps:

- Other transient failures fail after one attempt: `! [remote rejected] b -> b (failed)`, `RPC failed; HTTP 500 …`, and HTTP 502/503/504.
- Every caller gets the same schedule. Interactive MCP pushes hold `git_write_lock` and should give up quickly. Unattended mcp_coder workflow pushes (MarcusJellinghaus/mcp_coder#1548) should wait longer.

## Design changes

| Aspect | Before (#421) | After (#448) |
|---|---|---|
| Helper | `retry_500(fn, *args)` | `retry_push(fn, *args, attempts=2)`, `attempts` keyword-only and never forwarded to `fn` |
| Matcher | `_HTTP_500`, `_match_500` | `_TRANSIENT`, `_match_transient` (one regex, per line, unanchored) |
| Transient shapes | `(Internal Server Error)`, `returned error: 500` | plus `(failed)` as the whole reason, `returned error: 50[0234]`, `RPC failed; HTTP 50[0234]` |
| Waits | `(5.0, 15.0)`, attempts = len + 1 = 3 | `(5.0, 15.0, 30.0, 60.0)`; the wait before retry *i* is `_RETRY_WAITS[min(i, len - 1)]` |
| Attempt count | fixed 3 | keyword-only `attempts: int = 2` on `git_push`, `push_branch`, `push_current_branch` |
| Validation | none | `check_attempts(attempts)` raises `ValueError` below 1. It is the first statement of each push function and of `retry_push`. |
| WARNING | `git push got GitHub HTTP 500 (attempt %d of %d) …` | `transient push failure (attempt %d of %d), retrying in %g s: %s` (matched line passed through `scrub_credentials`) |

Unchanged:
- Return values and the `error` text format. The last attempt's exception or result reaches the existing handlers, and mcp_coder's `_REJECTED_STATUS_LINE` still parses it.
- Final-failure behaviour per function.
- Never-retried failures: hook declines, `(stale info)`, non-fast-forward, `fetch first`, `(failed to lock)`, `(failed to update ref)`, auth, timeout, `OSError`, and other non-`GitCommandError` exceptions.
- The MCP tools and their docstrings. They pass no `attempts`, so they get the default of 2.

Side effect: `delete_branch` keeps the helper's default, so its remote delete drops from 3 attempts to 2.

Why `check_attempts` runs first in each push function: inside their `try`, `git_push` and `push_branch` would swallow a `ValueError` into an ordinary failure result. Running the check first makes the error propagate the same way from all three functions, and before any git call.

## Files

Modified (no files created):

- `src/mcp_workspace/git_operations/_push_retry.py`: regex, rename, wait table, `attempts`, `check_attempts`, WARNING text, module docstring
- `src/mcp_workspace/git_operations/remotes.py`: `attempts` keyword and `check_attempts` call on the three push functions, renamed helper, docstrings, and push-argument collapsing to stay within 750 lines
- `src/mcp_workspace/git_operations/branches.py`: helper rename, `delete_branch` docstring note
- `tests/git_operations/test_push_retry.py`: renames, 3 → 2 attempt expectations, new parametrized tests

## Steps

- [Step 1](./step_1.md): transient retry with the `attempts` keyword (helper, call sites, tests). One commit.
