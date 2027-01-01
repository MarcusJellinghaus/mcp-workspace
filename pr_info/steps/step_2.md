# Step 2: Run markers

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_2.md`. Step 1 is done.
> Implement this step only, test first. Finish with the project's checks passing
> and one commit's worth of changes.

## WHERE

- `caching/_pr_fetch.py`
- `caching/pull_requests.py`
- `tests/github_operations/caching/test_pull_requests_etag.py`

## WHAT

```python
def _fetch_run_markers(
    repo: Repository, conditional: Callable[..., Any] | None = None
) -> dict[str, dict[str, str]]: ...

def _convert_runs(headers: dict[str, Any], raw: Any) -> tuple[dict[str, dict[str, str]], bool] | None: ...
def _valid_markers(data: Any) -> bool: ...
```

## HOW

- `_run_markers` calls `_fetch_run_markers(self._repository(), self._conditional)`.
- The reduction of one answer's runs moves into one function, used by
  `_convert_runs` and by the plain request.
- The default `conditional=None` keeps existing callers and tests as they are.
- Update the docstring of `_fetch_run_markers` and the module docstring.

## ALGORITHM

```
for extra in ({}, {"status": "in_progress"}):
    part = conditional(url, params, valid=_valid_markers, convert=_convert_runs) if conditional
    if part is None: part = reduce(requestJsonAndCheck("GET", url, parameters=params))
    merge part into markers: newest updated_at per SHA and per branch
```

- `_valid_markers`: `True` only if `data` is a dict whose `by_sha` and
  `by_branch` are both dicts with string values. Anything else is invalid, so a
  bad stored value can't raise in the `updated_at >` merge on every 304.
- `_convert_runs`: `None` unless `raw` is a dict with a list `workflow_runs`;
  always storable (page 1 only, by design).
- The plain request stays as tolerant as today (`(data or {}).get(...) or []`).

## DATA

Per URL the entry data is `{"by_sha": {sha: updated_at}, "by_branch": {name: updated_at}}`,
the reduced markers, neither the raw answer nor the merged result.

## TESTS

- Both URLs send their own ETag; both 304 gives the stored markers.
- One 304 and one 200: merged correctly, both entries current.
- Broken stored markers: plain request, entry removed, next snapshot stores again.
- Rate limit on the second request propagates and nothing is saved.
- Slow or integration tests: none.
