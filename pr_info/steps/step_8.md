# Step 8 — `refresh_issue_in_cache` and the `issues` package exports

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_8.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache_links.py`
- `src/mcp_workspace/github_operations/issues/__init__.py`
- `docs/release-notes.md` (the #450 section from step 6)
- New `tests/github_operations/issues/test_cache_refresh_issue.py`
- An exports test: extend the existing test that checks `mcp_workspace.github_operations.issues.__all__`, if there is one (search `tests/` for `__all__`), else create `tests/github_operations/issues/test_issues_exports.py`.

## WHAT

```python
def refresh_issue_in_cache(
    repo_identifier: RepoIdentifier, issue_manager: "IssueManager", number: int
) -> IssueData | None:
    """Re-read one issue and write only its cache entry (and its old and new parent's sub-issue refs)."""
```

`issues/__init__.py`: import and add `refresh_issue_in_cache` and `IssueRefData` to `__all__`. Not `github_operations/__init__.py`, which deliberately exports no issue symbols.

`docs/release-notes.md`: add one bullet to the #450 section: new `refresh_issue_in_cache(repo_identifier, issue_manager, number)` (exported from `github_operations.issues`, with `IssueRefData`) re-reads one issue and writes only its entry and the sub-issue refs of its old and new parent. Until MW2's lock lands, a poll running at the same time can overwrite it.

## HOW

- Lives in `cache_links.py`, reusing `carry_over_links`, `link_action` and `apply_link`. It never imports `cache.py`.
- Path via `_cache_io._get_cache_file_path(repo_identifier)`; write via `merge_into_cache_file`; stamp via `format_for_cache(now_utc())`.
- Never touches `last_checked`, `updates_covered_through`, `last_full_refresh` or `version` (`merge_into_cache_file` guarantees it).
- Own links listed with `force=True` (any non-zero count lists). A closed issue lists nothing (`link_action` rule 1).
- Parent re-list: same repo, cached, not the issue itself; `link_action(parent, "sub_issues", force=True, triggered=True)`, so a closed parent is skipped. Written without a stamp, so the parent's `cached_at` is unchanged.
- Re-parenting / unlinking: compare the cached `parent` (`cached.get(key, {}).get("parent")`) with the new entry's `parent`. When they differ, the old parent is re-listed too, under the same rules (same repo, cached, not the issue itself, open via `link_action`). Without this, the new `parent` written here would hide the change from the next poll's `prev_parents`, and the old parent would keep a stale child ref until the next full refresh.
- Retry marker: a parent whose triggered listing fails (non-rate-limit error; `apply_link` returns `cached[pkey]` itself) or is never reached (a `GitHubRateLimitError` before or during the parent loop) is written as `{**cached[pkey], "sub_issues_relist_pending": True}`: a new dict, old list and `sub_issues_listed` kept, no stamp. The next poll lists it (step 7, `link_action` rule 2). Without the marker, the old parent of a re-parented child would never be retried, because this write hides the change from the next poll's `prev_parents`. A closed parent (`link_action` → `keep`) gets no marker.
- Order of `except` clauses matters: `IssueIdentityMismatchError` (a `ValueError`) before anything that could treat a `ValueError` as "PR". The PR `ValueError` from `_get_issue_no_error_handling` propagates unchanged.
- Docstring notes: until MW2's lock lands, a poll running at the same time can overwrite this write.

## ALGORITHM

```
path = _get_cache_file_path(repo_identifier); cached = _load_cache_file(path)["issues"]; key = str(number)
try: issue = issue_manager._get_issue_no_error_handling(number)
except IssueIdentityMismatchError: merge(path, {key: None}, {}); return None
except GithubException as e (status 404/410, not a rate limit): merge(path, {key: None}, {}); return None
except Exception as e: if rl := to_rate_limit_error(e): raise rl from e; raise      # entry kept
entry = carry_over_links(issue, cached.get(key)); updates = {key: entry}; rate_limited = None
new_p, old_p = entry.get("parent"), cached.get(key, {}).get("parent")
pkeys = distinct str(p["number"]) for p in (new_p, old_p if old_p != new_p else None)
        if p and same repo and str(p["number"]) in cached and str(p["number"]) != key   # parent dicts aren't hashable: dedupe keys
done = set()                                        # parents listed, or skipped as closed
try:
    for kind in _KINDS: action = link_action(entry, kind, force=True); if action != "keep": entry = updates[key] = apply_link(...)
    for pkey in pkeys:
        action = link_action(cached[pkey], "sub_issues", force=True, triggered=True)
        if action == "keep": done.add(pkey); continue                       # closed parent
        result = apply_link(manager, repo, cached[pkey], "sub_issues", action)
        if result is not cached[pkey]: updates[pkey] = result; done.add(pkey)  # same object = failed listing
except GitHubRateLimitError as e: rate_limited = e
for pkey in pkeys - done:                           # failed or never reached
    updates[pkey] = {**cached[pkey], "sub_issues_relist_pending": True}   # next poll lists it (step 7 rule 2)
merge_into_cache_file(path, updates, {key: format_for_cache(now_utc())})
if rate_limited: raise rate_limited
return entry
```

## DATA

- Returns the written `IssueData` (with the link fields), or `None` when the entry was dropped.
- Raises:
  - `GitHubRateLimitError` on a rate limit (read: nothing written; listing: written first);
  - `ValueError` for a PR number or an invalid number;
  - `RuntimeError` for a `None` repository;
  - other `GithubException` / network errors unchanged.

## Tests (write first) — `test_cache_refresh_issue.py`

Seed the file via `_save_cache_file`. Patch `_get_cache_file_path` and `now_utc` in `cache_links`. Use a `Mock` manager whose `_get_issue_no_error_handling`, `list_dependencies` and `list_sub_issue_refs` are configured.
- Updates one cached entry and its stamp. Other entries, their stamps, and `last_checked` / `updates_covered_through` / `last_full_refresh` / `version` are unchanged.
- An issue not yet cached is inserted with a stamp.
- `blocked_by` listed when the count is non-zero even though the stored counts match (force). Count 0 → cleared, no call. A closed issue → no listing calls.
- `sub_issues` listed when `sub_issues_total > 0`.
- Child with an open, cached, same-repo parent:
  - the parent is re-listed even with payload `sub_issues_total == 0`;
  - the parent's stamp is unchanged.
- Child whose parent is closed / not cached / in another repo → no parent call.
- **Changed parent:** a child cached with parent #1, refreshed with parent #3 (both open, cached, same repo) → `list_sub_issue_refs` is called for both #1 and #3, both entries are updated, and neither parent's stamp changes. **Unlinked:** a child cached with parent #1, refreshed with `parent=None` → #1 re-listed. An unchanged parent is listed once.
- `GithubException(404)`, `GithubException(410)` and `IssueIdentityMismatchError` each drop the entry and its stamp, and return `None`.
- `GithubException(500)`, `ConnectionError` and `RuntimeError` each re-raise; the entry and the file are unchanged.
- A rate limit on the read (`GitHubRateLimitError` and a raw `make_retry_error(429)`) → `GitHubRateLimitError`; the file is unchanged.
- A PR number (`ValueError("... pull request ...")`) → `ValueError` re-raised, entry kept. Assert that the `IssueIdentityMismatchError` case returned `None` rather than raising, i.e. it is not reported as a PR.
- A listing failure (`GithubException(500)`) after the read: the issue is written with its old lists and stored counts kept.
- A listing rate limit after the read: the issue is saved first (file holds the new issue fields, old lists), then `GitHubRateLimitError` is raised. An open, cached, same-repo parent not reached is saved with `sub_issues_relist_pending is True`.
- **Retry of a failed parent re-list:** a child cached with parent #1 is refreshed with parent #3 (both open, cached, same repo). `list_sub_issue_refs` raises `GithubException(500)` for #1 and succeeds for #3. The saved #1 keeps its old `sub_issues` and `sub_issues_listed`, has `sub_issues_relist_pending is True` and an unchanged stamp; #3 has no marker. Then run an incremental poll (`get_all_cached_issues`, past the duplicate-protection window) in which neither #1 nor the child is re-read: #1 is listed, its refs no longer hold the child, and the marker is gone.
- Exports: `from mcp_workspace.github_operations.issues import refresh_issue_in_cache, IssueRefData` works and both are in `__all__`.

Suggested commit message: `feat(issues): add refresh_issue_in_cache for one cached issue`
