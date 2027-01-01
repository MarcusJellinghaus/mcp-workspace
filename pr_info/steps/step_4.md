# Step 4: Issue list

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_4.md`. Steps 1-3 are
> done. Implement this step only, test first. Finish with the project's checks
> passing and one commit's worth of changes.

## WHERE

- `issues/_cache_io.py`, `issues/manager.py`, `issues/cache.py`
- `caching/etag.py`
- new `tests/github_operations/issues/test_cache_list_etag.py`

## WHAT

```python
# _cache_io.py
class CacheData(TypedDict):
    list_etag: NotRequired[dict[str, Any]]      # {url: EtagEntry}

# manager.py
def _to_issue_data(self, repo: Repository, issue: Issue, allowlist: Callable[[], frozenset[str]]) -> IssueData: ...
def _list_issues_with_etag(
    self, since: datetime, stored: Mapping[str, Any],
    updates: MutableMapping[str, EtagEntry | None],
) -> list[IssueData] | None: ...

# etag.py
def list_issues_since(issue_manager: "IssueManager", cache_data: "CacheData", since: datetime) -> list[IssueData]: ...
```

## HOW

- `_cache_io.py`: `_load_cache_file` returns `list_etag` only when the file has a
  dict there (existing tests compare the empty structure exactly).
  `merge_into_cache_file`, when `metadata` is given: set `on_disk["list_etag"]`
  from it, or pop it. Without `metadata` it stays as on disk.
- `_to_issue_data` is `issue_to_data` plus `_parse_base_branch_fields`, used by
  both list methods.
- `_list_issues_with_etag`: `conditional_get` on `f"{repo.url}/issues"` with
  `state="all"`, `since` as `%Y-%m-%dT%H:%M:%SZ` (PyGithub's format, not
  rounded), `per_page=100`; `convert` wraps `page_converter(..., Issue, ...)`.
  Items with `"pull_request"` in `_rawData` are skipped.
- `etag.py` imports `IssueManager` and `CacheData` under `TYPE_CHECKING` only.
- `cache.py`: the incremental call becomes
  `list_issues_since(issue_manager, cache_data, since)`; the full-refresh branch
  does `cache_data.pop("list_etag", None)`. Nothing else, apart from the docstring.
- Update the docstrings of `CacheData`, `merge_into_cache_file` and
  `_fetch_and_merge_issues`. `cache.py` must stay within 750 lines; if it does
  not fit, move `_log_stale_cache_entries` to `_cache_io.py`.

## ALGORITHM

```
# list_issues_since
updates = {}; issues = None
if github_token is a str (getattr): issues = manager._list_issues_with_etag(since, stored, updates)
cache_data["list_etag"] = the non-None updates, or pop it if there are none
if issues is None: issues = manager._list_issues_no_error_handling(state="all", include_pull_requests=False, since=since)
return issues
```

```
# trust lookups, inside _list_issues_with_etag
allowlist wrapper sets consulted=True, then returns the cached get_trusted_commenters()
convert: data, storable = pages(...); return data, storable and not consulted
```

Every trust lookup (allowlist or last editor) calls the allowlist first.

## Existing test that takes the new path

`test_missing_or_failed_fetch_keeps_cached_copy`
(`tests/github_operations/issues/test_cache_additional_fetch.py:226`) runs an
incremental refresh on a real `IssueManager` with the string token
`"test-token"` over a mock repository, and patches only
`_list_issues_no_error_handling`. It must stay green unchanged, both the 404 and
the 500 case.

It does so through the `None` return: the mock `requestJsonAndCheck` answers
with a `Mock`, not a `(headers, data)` pair, so `conditional_get` returns `None`
without raising or logging above DEBUG (step 1). `_list_issues_with_etag`
returns that `None`, `list_issues_since` calls the patched
`_list_issues_no_error_handling`, which returns `[]`, and the refresh runs as
today. No "API fetch failed" warning appears, so the 404 case still logs no
WARNING.

## DATA

Entry data: the converted `list[IssueData]`, taken before `carry_over_links`, no
`expires_at`. Valid data: a list of dicts with an `int` `number` and an
`updated_at` that `parse_iso_timestamp` reads.

## TESTS

Use a real `IssueManager(repo_url=..., github_token="t")` with a mock repository
and requester, and complete issue payloads.

- 200 stores ETag, list and cursor in one save; next poll with the same cursor
  sends the header, and a 304 replays the list and keeps the cursor.
- Moved cursor: new URL, no header, old entry replaced.
- 200 with a new ETag; empty list stored and replayed.
- Stored list holds no link fields; replay keeps newer `sub_issues` / `blocked_by`.
- No entry when: the allowlist was consulted, the first page is full (PRs count),
  there is a next page, a full or forced refresh.
- Broken entry and non-list answer use `_list_issues_no_error_handling`.
- A rate limit raises `GitHubRateLimitError`; another error returns the stale
  cache and leaves the stored entry.
- Old cache file loads; a save without `metadata` keeps `list_etag`.
- Slow or integration tests: none.
