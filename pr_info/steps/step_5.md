# Step 5 — `carry_over_links` wired into every existing writer

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_5.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- New `src/mcp_workspace/github_operations/issues/cache_links.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- `src/mcp_workspace/github_operations/issues/cache_dependencies.py`
- New `tests/github_operations/issues/test_cache_carry_over.py`

## WHAT

```python
LINK_FIELDS: tuple[str, ...] = ("blocked_by", "sub_issues", "blocked_by_listed", "sub_issues_listed")

def carry_over_links(new: IssueData, previous: IssueData | None) -> IssueData:
    """Return new with the previous entry's link fields; never mutates either."""
```

## HOW

- `cache_links.py` module docstring: the link fields of cached issues (carry-over now; listing in steps 6–7). Imports: `types` only for now. It must never import `cache` or `cache_dependencies`.
- Writers that replace an entry, each through `carry_over_links`:

| Writer | `previous` |
|---|---|
| `get_all_cached_issues` step 5 (replaces `cache_data["issues"].update(fresh_dict)` with a loop) | `issues_snapshot.get(key)` — on full refresh the entries were cleared, the snapshot holds them |
| `_fetch_additional_issues` | `cache_data["issues"].get(issue_key)` |
| `_put_back_session_issues` (re-fetched branch) | `issues_snapshot[issue_key]` |
| `cache_dependencies._reread_keys` | `issues.get(key)` |

- `fresh_dict` itself stays as is (its keys feed the skip set and stamps).
- `issues_snapshot` is a shallow copy, so `carry_over_links` builds a new dict and never writes into `new` or `previous`.

## ALGORITHM

```
if not previous: return new
carried = {f: previous[f] for f in LINK_FIELDS if f in previous and f not in new}
if not carried: return new
return cast(IssueData, {**new, **carried})
```

## DATA

A new `IssueData` dict, or `new` itself when there is nothing to carry.

## Tests (write first) — `test_cache_carry_over.py`

Helpers modelled on `test_cache_newly_blocked.py` (`_issue`, `_seed`, `_run` patching `cache._get_cache_file_path` and `cache.now_utc`).
- `carry_over_links` unit tests:
  - copies all four fields;
  - `previous=None` returns `new`;
  - `new` already holding a field keeps its own value;
  - neither input dict is mutated (compare against deep copies).
- Through `get_all_cached_issues`, with seeded entries holding `blocked_by` / `sub_issues` / `*_listed`:
  - incremental refresh: an issue in the incremental list keeps its link fields;
  - incremental refresh: an issue re-read by `reread_blocked_issues` (open, `blocked_by_open > 0`) keeps its link fields;
  - full refresh: an open issue in the open list keeps its link fields from the snapshot;
  - full refresh with `additional_issues`: a closed session issue re-fetched by `_put_back_session_issues` keeps its link fields;
  - `additional_issues` with a stale `cached_at`: the issue re-fetched by `_fetch_additional_issues` keeps its link fields, including on the duplicate-protection path (saved via `merge_into_cache_file`);
  - full refresh hitting a rate limit (raise from `_list_issues_no_error_handling`): `GitHubRateLimitError` propagates and the cache file still holds the old lists.

Suggested commit message: `feat(issues): carry cached link fields over on every entry write`
