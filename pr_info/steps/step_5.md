# Step 5 — Cache: re-read issues that became blocked

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_5.md` with TDD: add the conftest
> patch and write `tests/github_operations/issues/test_cache_newly_blocked.py` first, then the code.
> Run pylint, pytest (`-n auto`) and mypy; all must pass. Produce one commit.

## WHERE

- `src/mcp_workspace/github_operations/search.py`: `per_page` parameter.
- `src/mcp_workspace/github_operations/issues/cache_dependencies.py`: helper extraction plus the two new functions;
  update the module docstring.
- `src/mcp_workspace/github_operations/issues/cache.py`: step 5b2 call site; update the header docstring
  sentence about `cache_dependencies`.
- `tests/github_operations/issues/conftest.py`: autouse patch.
- `tests/github_operations/issues/test_cache_dependencies.py`: assert the new return value where useful.
- New `tests/github_operations/issues/test_cache_newly_blocked.py`.

## WHAT

```python
# search.py
def search_issues_advanced(client, query, sort, order, per_page: int | None = None
                           ) -> PaginatedList[IssueSearchResult]   # adds params["per_page"] = str(per_page) when set

# cache_dependencies.py
def _reread_keys(issue_manager, cache_data: CacheData, keys: list[str], now: datetime) -> set[str]
def reread_blocked_issues(issue_manager, cache_data, skip_keys, now) -> set[str]       # now returns the re-read keys
def blocked_search_query(repo_identifier: RepoIdentifier) -> str          # the one place the query is built
def search_blocked_numbers(issue_manager, repo_identifier: RepoIdentifier) -> list[int]
def reread_newly_blocked_issues(issue_manager, repo_identifier: RepoIdentifier,
                                cache_data: CacheData, skip_keys: set[str], now: datetime) -> set[str]
```

## HOW

- `_reread_keys` is the existing per-key loop of `reread_blocked_issues`, moved unchanged:
  - `IssueIdentityMismatchError` → drop the key;
  - any other error keeps the cached entry (a rate limit is re-raised as `GitHubRateLimitError`);
  - `number == 0` → keep;
  - otherwise store and stamp `cached_at`.
  - It returns the keys that were stored. `updates_covered_through` is never touched.
- `reread_blocked_issues` keeps its key selection and calls `_reread_keys`.
- `search_blocked_numbers` is the test seam. `reread_newly_blocked_issues` must call it through the
  module global so the conftest patch applies.
- Query: `blocked_search_query(repo_identifier)` returns
  `SearchSpec.from_arguments("is:blocked", state="open").to_query(repo_identifier.full_name)`,
  which gives `repo:o/r is:issue (is:blocked) is:open`. `search_blocked_numbers` and step 6's
  integration test both call it; nothing else builds this query.
- Client: `issue_manager._github_client` (`# pylint: disable=protected-access`, as `toolset/github_read.py` does).
- `cache.py` step 5b2:

```python
if not was_full_refresh:
    skip = set(fresh_dict) | fetched_keys
    skip |= reread_blocked_issues(issue_manager, cache_data, skip, now)
    reread_newly_blocked_issues(issue_manager, repo_identifier, cache_data, skip, now)
```

  Use the `repo_identifier` parameter of `get_all_cached_issues`, not `issue_manager.repo_identifier`.

## ALGORITHM — `search_blocked_numbers`

```
query = blocked_search_query(repo_identifier)
try: results = search_issues_advanced(client, query, None, None, per_page=100)
     items = list(islice(results, 100)); total = results.totalCount   # totalCount only AFTER iterating
except Exception as e: warn ("search rate limit" if to_rate_limit_error(e) else "search failed") + skip; return []
if total > 100: logger.warning(... only the first 100 checked)
return [i.number for i in items if repo_full_name_from_api_url(i.repository_url).lower() == full_name.lower()
        and not i._rawData.get("pull_request")]
```

- Read `pull_request` from `_rawData`: the attribute is lazily completed and could send a GET.
- `reread_newly_blocked_issues`:
  `keys = [str(n) for n in numbers if str(n) in issues and str(n) not in skip_keys and not (issues[str(n)].get("blocked_by_open") or 0) > 0]`
  → `return _reread_keys(...)` (deduplicate the keys, keeping their order).
- A search rate limit only logs a warning: raising it would stop mcp_coder's coordinator for all repos.
  Rate limits from the `get_issue` re-reads propagate (`_reread_keys`).

## Conftest seam

```python
@pytest.fixture(autouse=True)
def _no_blocked_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep get_all_cached_issues tests off the is:blocked search."""
    monkeypatch.setattr(
        "mcp_workspace.github_operations.issues.cache_dependencies.search_blocked_numbers",
        lambda *_args, **_kwargs: [],
    )
```

`test_cache_newly_blocked.py` tests the real function through a module-level alias taken at import
time (`from ...cache_dependencies import search_blocked_numbers as real_search`, collected before the
patch is applied), and patches `cache_dependencies.search_issues_advanced` for it.

## DATA

- `search_blocked_numbers` → issue numbers in this repo, no PRs; `[]` on any failure.
- `_reread_keys` / `reread_blocked_issues` / `reread_newly_blocked_issues` → `set[str]` of keys stored.

## Tests (write first) — `test_cache_newly_blocked.py`

- `search_issues_advanced` gets `per_page="100"` in its params (unit test in the existing search tests,
  or here via a mocked `PaginatedList`).
- `real_search`:
  - `blocked_search_query(RepoIdentifier("owner", "repo"))` is exactly
    `repo:owner/repo is:issue (is:blocked) is:open`, and `real_search` passes that string to
    `search_issues_advanced`;
  - results from another repo and PR results (`_rawData` with `pull_request`) are dropped;
  - total 150 → warning logged;
  - `GithubException` 500 → `[]` with a warning;
  - a rate-limit `GithubException` / `RetryError` from the search → `[]` with a warning, no raise.
- Via `get_all_cached_issues` (incremental seed, like `test_cache_dependencies.py`), with
  `search_blocked_numbers` patched to return `[7]`:
  - #7 cached with `blocked_by_open` 0 → re-read via `get_issue(7)` and stamped;
  - #7 cached with `blocked_by_open` missing → re-read;
  - #7 not cached → no `get_issue`;
  - #7 already in the incremental list → not read twice;
  - #7 cached as blocked (`blocked_by_open` 1), and the mocked `get_issue(7)` called by
    `reread_blocked_issues` returns `blocked_by_open` 0 (now unblocked), while the search still
    returns `[7]` → `get_issue(7)` is called exactly once. The newly-blocked filter would accept the
    re-read entry, so only `skip |= reread_blocked_issues(...)` prevents the second read;
  - `get_issue` raising a core rate limit → `GitHubRateLimitError` propagates.
- Full refresh → the search isn't called.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`.
`check_file_size(max_lines=750)` for `cache.py`. Then `run_format_code` and commit.
