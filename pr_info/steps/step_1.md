# Step 1 — `islice` instead of slicing the paged run list (`_fetch_ci_status`, `get_latest_ci_status`)

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`).
> TDD: write the four tests first and run them. They must fail before the fix:
> the three compat-file tests with `IndexError`, the `get_latest_ci_status` test
> with `lookup_failed` in the result. Then apply both fixes and make all checks pass.
> Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/caching/_pr_fetch.py`: function `_fetch_ci_status`
- `src/mcp_workspace/github_operations/ci_results_manager.py`: method `CIResultsManager.get_latest_ci_status`
- `tests/github_operations/caching/test_pull_requests_mcp_coder_compat.py`
- `tests/github_operations/test_ci_results_manager_status.py`

## Tests first (compat file)

Reuse `_fake_repo()`, `_branch_listings()` and `_run_payload()` from the file.
Extend the helper import with `_open_pr` and `_read` (both exist in
`_pr_cache_test_helpers`). Import `_fetch_ci_status` from
`mcp_workspace.github_operations.caching._pr_fetch`.

The fake's `_RUNS` holds runs only for `sha1..sha4` / `1-x..4-x`. PR 6
(`_open_pr(6)`: `head_sha="sha6"`, `head_branch="6-x"`) therefore receives
the empty page `{"total_count": 0, "workflow_runs": []}`.

### `test_pr_head_without_runs() -> None`

```
repo = _fake_repo(); pr_manager = MagicMock(repo_identifier=_REPO, _get_repository→repo)
cache = PullRequestCache.load(pr_manager)
pr, issue = _open_pr(6), _issue(6)
assert cache.ci_status(pr, issue) == {"run": {}, "jobs": []}
assert cache.alerts(pr, issue) == {"alerts": [], "skipped": None, "final": False}
cache.save()
slots = _read().get("results", {}).get("6", {}); assert "ci" not in slots and "alerts" not in slots
```

No monkeypatch of `fetch_code_scanning_alerts` is needed: the CI gate returns
before the fetcher is called.

### `test_branch_without_runs_stored_and_reused() -> None`

Same shape as `test_branch_ci_warm_second_call_makes_no_branch_listing`, with branch `"6-x"`:

```
branch_pass(): cache = load; assert cache.branch_ci_status("6-x") == {"run": {}, "jobs": []}; cache.save()
branch_pass(); assert _branch_listings(repo) == 1
_age_snapshot(); repo.reset_mock()
branch_pass(); assert _branch_listings(repo) == 0
```

### `test_later_empty_page_does_not_raise(head_sha: str | None) -> None`

Parametrize with `head_sha` in `["sha1", None]` (ids `head-sha`, `branch`).
It calls `_fetch_ci_status` directly with its own small requester. The shared
`_fake_requester` stays unchanged.

```
url = "https://api.github.com/repos/o/r/actions/runs"
requester = MagicMock(per_page=30, is_not_lazy=False)
def request(verb, url, parameters=None, headers=None, **kw):
    if "page=2" in url: return {}, {"total_count": 1, "workflow_runs": []}
    return {"link": f'<{url}?page=2>; rel="next"'}, {"total_count": 1, "workflow_runs": [_run_payload(1)]}
requester.requestJsonAndCheck.side_effect = request
repo = MagicMock(); repo.get_workflow_runs.side_effect = lambda **kw: PaginatedList(WorkflowRun, requester, url, dict(kw), list_item="workflow_runs")
status, final = _fetch_ci_status(repo, head_sha, "1-x")
assert status["run"]["run_ids"] == [1] and final is True
urls = [c.args[1] for c in requester.requestJsonAndCheck.call_args_list]
assert len(urls) == 2 and "page=2" in urls[1]
```

PyGithub parses the `link` header as `<url>; rel="next"` (`PaginatedList.__parseLinkHeader`).
The `urls` assertions show that iteration fetched the empty page 2; `final is True`
only confirms the run on page 1 was kept.

## Test first (`test_ci_results_manager_status.py`)

### `test_later_empty_page_returns_status(mock_repo: Mock, ci_manager: CIResultsManager) -> None`

Add it to `TestGetLatestCIStatus`. Same two-page requester as above, built in
the test (imports: `MagicMock`, `PaginatedList`, `WorkflowRun`). The run payload
also carries `jobs_url`, so `run.jobs()` pages through the same requester:

```
url = "https://api.github.com/repos/o/r/actions/runs"
run = {"id": 1, "name": "CI", "head_branch": "feature/xyz", "head_sha": "abc", "status": "completed",
       "conclusion": "success", "event": "push", "path": ".github/workflows/ci.yml",
       "created_at": "2026-10-27T09:00:00Z", "url": f"{url}/1", "html_url": "https://github.com/o/r/actions/runs/1",
       "jobs_url": f"{url}/1/jobs"}
def request(verb, url, parameters=None, headers=None, **kw):
    if url.endswith("/jobs"): return {}, {"total_count": 0, "jobs": []}
    if "page=2" in url: return {}, {"total_count": 1, "workflow_runs": []}
    return {"link": f'<{url}?page=2>; rel="next"'}, {"total_count": 1, "workflow_runs": [run]}
requester = MagicMock(per_page=30, is_not_lazy=False); requester.requestJsonAndCheck.side_effect = request
mock_repo.get_workflow_runs.side_effect = lambda **kw: PaginatedList(WorkflowRun, requester, url, dict(kw), list_item="workflow_runs")
result = ci_manager.get_latest_ci_status("feature/xyz")
assert "lookup_failed" not in result
assert result["run"]["run_ids"] == [1] and result["run"]["conclusion"] == "success" and result["jobs"] == []
assert "jobs_fetch_warning" not in result["run"]
assert any("page=2" in c.args[1] for c in requester.requestJsonAndCheck.call_args_list)
```

Before the fix, `runs_paged[:25]` raises `IndexError` on the empty page 2; the
`_handle_github_errors` decorator turns it into
`{"run": {}, "jobs": [], "lookup_failed": True, …}`, so the first assertion fails.

## WHAT / HOW — fix

`_fetch_ci_status(repo: Repository, head_sha: str | None, branch: str) -> tuple[CIStatusData, bool]`.
The signature does not change.

- Add `from itertools import islice` to the stdlib imports.
- Branch path: `runs = filter_runs_by_head_sha(list(islice(paged, 25)))`
- Head-SHA path: `runs = list(islice(repo.get_workflow_runs(head_sha=head_sha), 25))`

Change nothing else in the function. The `# type: ignore[arg-type]` on the
branch call stays.

`CIResultsManager.get_latest_ci_status` (signature unchanged):

- Add `from itertools import islice` to the stdlib imports.
- Replace `all_runs: list[Any] = list(runs_paged[:25])  # cap iteration` with
  `all_runs: list[Any] = list(islice(runs_paged, 25))  # cap iteration`.
- Keep the `runs_paged[0]` / `except IndexError` guard: it still produces the
  "no runs" result for that method.

The existing `get_latest_ci_status` tests set `get_workflow_runs.return_value`
to a plain list, which `islice` iterates the same way.

## DATA

- Empty run list (either `_fetch_ci_status` path) → `(CIStatusData(run={}, jobs=[]), False)`. This return value already exists.
- Otherwise the return value is unchanged: `RunData` with `run_ids` and the other fields, and `final = all(status == "completed")`.
- `get_latest_ci_status`: unchanged `CIStatusData(run=RunData, jobs=list[JobData])`; a later empty page no longer turns into `lookup_failed`.

## Checks

- `run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/github_operations/"])`
- `run_mypy_check`, `run_ruff_check`
- Unit suite: `run_pytest_check(markers=["not git_integration and not github_integration"])`
- `run_format_code`, then commit with `git_commit` (pass `paths`). Suggested message:
  `fix(caching): islice workflow runs instead of slicing the paged list (#485)`

If a new test does not fail before the fix as described in the prompt, or an
existing `ci_results_manager` test fails because it mocks slicing
(`__getitem__`) rather than iteration, write one line to
`pr_info/.blocked.txt` and stop.
