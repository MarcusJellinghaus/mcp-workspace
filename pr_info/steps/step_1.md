# Step 1 — `_fetch_ci_status`: `islice` instead of slicing the paged run list

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`).
> TDD: write the three tests first and run them. They must fail with
> `IndexError` before the fix. Then apply the fix and make all checks pass.
> Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/caching/_pr_fetch.py`: function `_fetch_ci_status`
- `tests/github_operations/caching/test_pull_requests_mcp_coder_compat.py`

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
requester = MagicMock(per_page=30, is_not_lazy=False)
request(verb, url, parameters=None, headers=None, **kw):
    if "page=2" in url: return {}, {"total_count": 1, "workflow_runs": []}
    return {"link": f'<{url}?page=2>; rel="next"'}, {"total_count": 1, "workflow_runs": [_run_payload(1)]}
repo = MagicMock(); repo.get_workflow_runs.side_effect = lambda **kw: PaginatedList(WorkflowRun, requester, url, dict(kw), list_item="workflow_runs")
status, final = _fetch_ci_status(repo, head_sha, "1-x")
assert status["run"]["run_ids"] == [1] and final is True
```

PyGithub parses the `link` header as `<url>; rel="next"` (`PaginatedList.__parseLinkHeader`).
The `final is True` assertion confirms that iteration reached and consumed the empty page 2.

## WHAT / HOW — fix

`_fetch_ci_status(repo: Repository, head_sha: str | None, branch: str) -> tuple[CIStatusData, bool]`.
The signature does not change.

- Add `from itertools import islice` to the stdlib imports.
- Branch path: `runs = filter_runs_by_head_sha(list(islice(paged, 25)))`
- Head-SHA path: `runs = list(islice(repo.get_workflow_runs(head_sha=head_sha), 25))`

Change nothing else in the function. The `# type: ignore[arg-type]` on the
branch call stays.

## DATA

- Empty run list (either path) → `(CIStatusData(run={}, jobs=[]), False)`. This return value already exists.
- Otherwise the return value is unchanged: `RunData` with `run_ids` and the other fields, and `final = all(status == "completed")`.

## Checks

- `run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/github_operations/caching/"])`
- `run_mypy_check`, `run_ruff_check`
- Unit suite: `run_pytest_check(markers=["not git_integration and not github_integration"])`
- `run_format_code`, then commit with `git_commit` (pass `paths`). Suggested message:
  `fix(caching): islice workflow runs in _fetch_ci_status (#485)`

If a new test does not fail before the fix (no `IndexError`), write one line
to `pr_info/.blocked.txt` and stop.
