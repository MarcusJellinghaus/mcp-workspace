# Step 1 — `IssueManager.find_issue`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step
> (`pr_info/steps/step_1.md`) for issue #530. Write the tests first, see them
> fail, then add `find_issue`, the docstring updates and the release-notes
> entry. Keep the shared read code and `get_issue_or_raise` unchanged.
> Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py`
- `tests/github_operations/issues/test_raising_reads.py`
- `docs/release-notes.md`

## WHAT

```python
@log_function_call
def find_issue(self: "IssueManager", issue_number: int) -> IssueData | None:
```

Placed in `IssueReadsMixin` directly after `get_issue_or_raise`.

## HOW

- Decorator: `@log_function_call` (already imported in the module).
- New import: `from github.GithubException import GithubException`.
- Calls `self._read_issue(issue_number)` (undecorated, `reject_pull_request`
  left at `False`). Never calls `get_issue_or_raise` (its decorator would log
  ERROR first) or `get_issue` (it hides 5xx and network errors).
- Mypy: if `self: "IssueManager"` on a decorated method needs it, follow the
  sibling `get_issue_or_raise` exactly (no ignore there today).

## ALGORITHM

```
try:
    return self._read_issue(issue_number)
except GithubException as e:
    if e.status in (404, 410):
        return None
    raise
```

## DATA

- Existing issue or pull request → the same `IssueData` as
  `get_issue_or_raise` (payload fields, `base_branch`, `base_branch_error`).
- 404 / 410 on the issue read → `None`.
- Raises, unchanged: `ValueError` (invalid number),
  `IssueIdentityMismatchError` (transferred issue, a `ValueError`),
  `RuntimeError` (repository not accessible), `GithubException` (403, 429 /
  rate limit, 5xx), network exceptions.

## Docstrings

- `find_issue`: Args, Returns (what `None` means: GitHub answered the issue
  read with 404 or 410), Raises (as `get_issue_or_raise`, minus 404/410),
  and the accepted limit: lost access to an already cached repository also
  answers 404 and returns `None`; no extra request tells these apart. Add the
  `# noqa: DOC502` comment the siblings use for exceptions raised in callees.
- Module docstring and `IssueReadsMixin` docstring: they say the reads raise
  and are not wrapped; add that `find_issue` returns `None` for a 404/410 on
  the issue read and raises everything else.
- `_read_issue` docstring: "shared by both raising issue reads" → name its
  users, including `find_issue`, which turns 404/410 into `None`.
- Comments and docstrings describe behaviour, not the issue number.

## Release notes

New section at the top of `docs/release-notes.md`, same style as the others:

```
## Next minor release — IssueManager.find_issue (#530)

- `IssueManager.find_issue(n)`: returns the issue like `get_issue_or_raise`, or `None` when GitHub answers the issue read with 404 or 410, with nothing logged at WARNING or above. Every other failure (invalid number, inaccessible repository, transferred issue, rate limit, 403, 5xx, network) raises and is logged as in `get_issue_or_raise`. Pull request numbers are accepted.
- Limit: if access to the repository is lost after it was cached, the issue read's 404 also returns `None`.
```

## TESTS

File: `tests/github_operations/issues/test_raising_reads.py` (reuse `_issue`,
`_rate_limit`, `make_mock_issue`, `clear_repository_cache`, the
`mock_issue_manager` fixture; add `import logging` and the
`from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError`).

Log assertions use `caplog` (capture at DEBUG) and check only level and
whether `exc_info` is set — never full message text, which contains the
function name.

New class `TestFindIssue`:

1. `test_returns_same_data_as_get_issue_or_raise` — parametrized: plain issue,
   and `_issue(5, pull_request={...})`. Assert
   `find_issue(5) == get_issue_or_raise(5)` and `["number"] == 5`.
2. `test_missing_issue_returns_none_without_warning` — parametrized 404, 410
   (`GithubException(status, {"message": ...}, None)` as `get_issue`
   side effect). Assert `None` and no record with `levelno >= WARNING`.
3. `test_other_errors_raise_and_log_error` — parametrized 403, 500,
   `_rate_limit()` (429), `RequestsConnectionError`. Assert the same exception
   object is raised and an `ERROR` record with `exc_info` exists.
4. `test_invalid_number_raises` — `find_issue(0)` → `ValueError`.
5. `test_transferred_issue_raises` — `get_issue` returns
   `make_mock_issue(5, "other/repo")` → `IssueIdentityMismatchError`.
6. `test_inaccessible_repository_raises` — same setup as
   `test_repository_404_stays_repository_error` (`manager._repository = None`,
   `clear_repository_cache()`, client whose `get_repo` raises 404) →
   `RuntimeError`, and an `ERROR` record with `exc_info` exists.

Added to `TestGetIssueOrRaise`:

7. `test_404_logs_error_with_traceback` — 404 side effect → raises, and an
   `ERROR` record with `exc_info` exists.

If the `caplog` assertions can't see the decorator's records (e.g. logger
propagation disabled), probe that first in `.scratch/`; if the records stay
invisible, write one line to `pr_info/.blocked.txt` and stop.

Slow / integration tests exercising this step: none.
