# Step 2 — No traceback for a rate limit in `_get_repository`

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_2.md`)
for issue #520. Tests first: extend the test described below and run it; it must fail
while the decorator is still in place. If it already passes, write one line to
`pr_info/.blocked.txt` and stop. Then remove the decorator and its import, run the
project's checks, and produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/base_manager.py`
- `tests/github_operations/test_base_manager.py`
- `docs/release-notes.md`

## WHAT

```python
def _get_repository(self) -> Repository | None: ...   # no decorator
```

Body, signature and docstring unchanged.

## HOW

- Delete `@log_function_call` above `BaseGitHubManager._get_repository`.
- Delete `from mcp_coder_utils.log_utils import log_function_call`. `_get_repository`
  is its only use in this file. If another use of `log_function_call` exists in
  `base_manager.py`, write one line to `pr_info/.blocked.txt` and stop.
- `docs/release-notes.md`: add one line to the `(#520)` section at the top (create
  the section as in step 1 if it is missing), e.g.: "`_get_repository` logs a rate
  limit as one ERROR line without a traceback; a missing git remote no longer logs
  an ERROR with a traceback (the `ValueError` still reaches the caller), and its
  DEBUG call, result and timing lines are gone."

## ALGORITHM

None — removal only.

## DATA

Unchanged. Returns `Repository | None`. Rate limits (403 rate limit, 429, `RetryError`)
are still raised after one `logger.error(...)` line.

## TESTS

File: `tests/github_operations/test_base_manager.py`.

Extend `TestGetRepositoryRateLimit.test_rate_limit_error_propagates`. It already runs
with every entry of `_RATE_LIMIT_ERRORS` (403, 429, `RetryError`) and checks the raise:
- add the `caplog: pytest.LogCaptureFixture` parameter and run the call inside
  `caplog.at_level(logging.ERROR)`;
- after the `pytest.raises` block:
  ```python
  errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
  assert len(errors) == 1
  assert errors[0].exc_info is None
  ```
- update the docstring: the error is raised and logged once, without a traceback.

`TestGetRepositoryDebugLogging` and `test_rate_limit_error_logged_with_repository`
must keep passing unchanged.

Slow / integration tests exercising this step: none.
