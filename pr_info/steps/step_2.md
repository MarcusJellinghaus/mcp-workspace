# Step 2 — Public `PullRequestCache.open_prs()`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` exactly: tests first, then the implementation, then the docs. Step 1 is already committed. Use the MCP tools only (see `.claude/CLAUDE.md`). Run `run_format_code`, `run_mypy_check`, `run_ruff_check`, and pytest on `tests/github_operations/caching/` with `markers=["not git_integration and not github_integration"]`, then the full unit suite. All must pass. This step is one commit. Do not edit `pr_info/TASK_TRACKER.md`.

**Precondition:** `OpenPullRequest` in `src/mcp_workspace/github_operations/caching/pull_requests.py` has the key `title` (step 1). If not, write one line to `pr_info/.blocked.txt` and stop.

## WHERE

- `src/mcp_workspace/github_operations/caching/pull_requests.py`
- `tests/github_operations/caching/test_pull_requests_snapshot.py`
- `README.md` (section "GitHub caches")
- `docs/release-notes.md`

## Tests first

New class `TestOpenPrs` in `test_pull_requests_snapshot.py`:

1. `test_returns_list_fields_without_per_pr_request` — the repo is `_repo([_mock_pr(1, "1-a"), _mock_pr(2, "2-b")])`.
   - `cache.open_prs()` returns `[_open_pr(1, "1-a"), _open_pr(2, "2-b")]`, in that order.
   - `[c[0] for c in repo.method_calls] == ["get_pulls"]`, so no `get_pull` or other per-PR call.
   - `cache.open_prs() is not cache.open_prs()`, so each call returns a new list.
2. `test_recent_snapshot_reused` — `_write(_snapshot(timedelta(seconds=10)))`, load with `_repo()`. `open_prs()` returns `[_open_pr(1, "1-a")]` and `get_pulls` is not called.
3. `test_rate_limit_raises_and_save_is_noop` — `repo.get_pulls.side_effect = _rate_limit()`. `open_prs()` raises `GitHubRateLimitError`; after `cache.save()`, `_path()` does not exist.
4. `test_bypass_forces_fetch` — `_write(_snapshot(timedelta(seconds=10)))` (recent and complete), `repo = _repo([_mock_pr(1, "1-a")])`, `cache = PullRequestCache.load(_manager(repo), bypass_prs=frozenset({1}))`. Call `cache.open_prs()`; `repo.get_pulls.assert_called_once()`.

## WHAT / HOW — implementation

In `PullRequestCache`, next to `find_pr`:

```python
def open_prs(self) -> list[OpenPullRequest]:
    """Return the repo's open PRs from this run's snapshot.

    Fetched under the same rules as ``find_pr`` (60 s duplicate protection;
    a non-empty ``bypass_prs`` forces a fetch). A new list of the snapshot's
    dicts, in API order: treat the dicts as read-only.

    Raises:
        GitHubRateLimitError: If fetching hit a rate limit; ``save()``
            then becomes a no-op.
    """  # noqa: DOC502  # other fetch errors propagate unchanged
    return self._guarded(self._open_prs)
```

Private implementation, next to `_find_pr`:

```python
def _open_prs(self) -> list[OpenPullRequest]:
    prs: list[OpenPullRequest] = list(self._snapshot_or_fetch()["prs"].values())
    return prs
```

There is no new repository access path: `_snapshot_or_fetch` already goes through `_repository()` when it fetches, as for `find_pr`.

## ALGORITHM

```
snapshot = reuse recent complete loaded snapshot, else fetch (existing _snapshot_or_fetch)
return list(snapshot["prs"].values())
```

## DATA

`list[OpenPullRequest]` holds every open PR of the repo, including fork PRs, with the four list fields from step 1. An old-shaped snapshot never reaches it through reuse, because of the step 1 guard.

## Docs

- **Module docstring:** in the first paragraph's list of query methods, mention `open_prs()`, which returns the snapshot's PR list.
- **README "GitHub caches":** extend step 1's sentence on the `OpenPullRequest` fields. `PullRequestCache.open_prs()` returns all open PRs of the repo from the snapshot, with no per-PR request.
- **`docs/release-notes.md`:** in the #481 section, add a bullet for `PullRequestCache.open_prs() -> list[OpenPullRequest]`. It has the same snapshot rules and rate-limit handling as `find_pr`, the returned dicts are read-only, and there is no order guarantee.
