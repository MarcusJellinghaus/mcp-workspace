# Step 2 — Short expiry for problem results

## LLM prompt
Read `pr_info/steps/summary.md` (section "Expiry") and this file. Add `PROBLEM_MAX_AGE` and let
`PullRequestCache._store` give problem results (open alerts, unresolved threads / changes
requested, `blocked` mergeable state) the short expiry. Tests first, then implementation. Run
format, mypy, ruff, pytest; commit as one commit.

## WHERE
- modified: `src/mcp_workspace/github_operations/caching/_store.py`
- modified: `src/mcp_workspace/github_operations/caching/_pr_fetch.py` (problem predicates)
- modified: `src/mcp_workspace/github_operations/caching/pull_requests.py`
- modified: `tests/github_operations/caching/test_store.py`
- new: `tests/github_operations/caching/test_pull_requests_expiry.py`

## WHAT
- `_store.py`: `PROBLEM_MAX_AGE = timedelta(minutes=10)` next to `MAX_AGE`, with a one-line comment
  (results the fingerprint can't see change: open alerts, unresolved threads, `blocked`).
- `pull_requests.py`:
  ```python
  def _store(self, pr: OpenPullRequest, slot: str, fp: list[Any], value: Any,
             *, problem: bool = False) -> None
  ```
  `"expires_at": new_expiry(utc_now(), PROBLEM_MAX_AGE if problem else MAX_AGE)`.
- `_pr_fetch.py` — one small pure predicate per slot (one-line docstring each):
  ```python
  def _mergeable_problem(state: str | None) -> bool      # state == "blocked"
  def _alerts_problem(result: AlertsResult) -> bool      # result["final"] and bool(result["alerts"])
  def _feedback_problem(feedback: PRFeedback) -> bool    # bool(unresolved_threads or changes_requested)
  ```
  (A 403/404 skip has `alerts == []`, so it is not a problem; `dirty` / `behind` are not problems.)
- Callers:
  - `_mergeable_state`: `problem=_mergeable_problem(state)`
  - `_alerts` (fetched result): `problem=_alerts_problem(result)`
  - `_feedback`: `problem=_feedback_problem(feedback)`
  - `ci`, `label_events`: unchanged (default `False`).

## HOW
Import `MAX_AGE`, `PROBLEM_MAX_AGE` from `._store` and the three predicates from `._pr_fetch`
(`AlertsResult`, `PRFeedback` from `..pr_types` in `_pr_fetch.py`). Update `_store`'s docstring (one
sentence on the short expiry).

## ALGORITHM
```
max_age = PROBLEM_MAX_AGE if problem else MAX_AGE
entry = {"fp": fp, "value": value, "expires_at": new_expiry(now, max_age)}
```

## TDD — tests first
`test_store.py::TestNewExpiry`: `new_expiry(_NOW, PROBLEM_MAX_AGE)` lies in
`[_NOW + 7.5 min, _NOW + 10 min]` (50 iterations, like the existing tests).

`test_pull_requests_expiry.py::TestProblemPredicates` — parametrized unit tests, one per predicate
(imported from `_pr_fetch`):
- `_mergeable_problem`: `"blocked"` → True; `"clean"`, `"dirty"`, `"behind"`, `"unstable"`, `None` → False.
- `_alerts_problem`: final with one alert → True; final `[]`, final 403/404 skip (`skipped` set,
  `alerts == []`), and not final (`final=False`) → False.
- `_feedback_problem`: one unresolved thread → True; one changes-requested review → True;
  `_feedback()` (conversation comments only) → False.

Rest of `test_pull_requests_expiry.py` (uses `_pr_cache_test_helpers`; read the stored `expires_at` from
`_read()["results"]["5"][slot]` and compare to `utc_now()`):
- problem → `expires_at <= now + 10 min`:
  - `mergeable_state` with `env.mergeable = "blocked"`;
  - `alerts` with the alerts fetcher patched (`_pr_feedback_sources.fetch_code_scanning_alerts`)
    to return one alert;
  - `feedback` with one unresolved thread (`ReviewThreadData`), and separately with one
    changes-requested review (`ChangesRequestedData`).
- clean → `expires_at > now + 4 h`:
  - `mergeable_state` `"clean"`, `"dirty"`, `"behind"` (parametrized);
  - `alerts` returning `[]`, and a 403 skip;
  - `feedback` with only conversation comments (`_feedback()` default);
  - `ci_status` with a final `failure` run.
- refetch: a stored `blocked` entry whose `expires_at` is set past (`_expire_slot`) is fetched again
  (`env.repo.get_pull.call_count == 2`), while a clean one with unchanged fp is served
  (`call_count == 1`).

## DATA
Stored entry shape unchanged: `{"fp", "value", "expires_at"}`.

## Checks
`run_format_code`; `run_mypy_check`; `run_ruff_check`; pytest on
`tests/github_operations/caching`, then the unit suite. Commit:
`feat(caching): short expiry for problem PR results`.
