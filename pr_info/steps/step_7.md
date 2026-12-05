# Step 7 — Sub-issue lists, child trigger, re-parenting, re-read keys

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_7.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache_links.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- New `tests/github_operations/issues/test_cache_links_sub_issues.py`

## WHAT

```python
_KINDS: tuple[LinkKind, ...] = ("blocked_by", "sub_issues")

def _parents_to_relist(cache_data: CacheData, repo_full_name: str, reread_keys: set[str],
                       prev_parents: Mapping[str, IssueParentData | None]) -> set[str]: ...

def update_cache_links(manager: "IssueManager", repo_identifier: RepoIdentifier,
                       cache_data: CacheData, reread_keys: set[str],
                       prev_parents: Mapping[str, IssueParentData | None], *, force: bool) -> int: ...
```

`cache._put_back_session_issues(...) -> set[str]`: the keys it re-fetched and stored. It previously returned `None`.

## HOW

- `apply_link` gains the `"sub_issues"` branch: `manager.list_sub_issue_refs(repo_full_name, entry["number"])`.
- `update_cache_links` computes `triggered = _parents_to_relist(...)` and passes `triggered=(kind == "sub_issues" and key in triggered)` to `link_action`. `link_action` already lets a trigger override both count gates, and skips closed entries first.
- `get_all_cached_issues`:
  - right after `_load_cache_file`, take `prev_parents = {k: v.get("parent") for k, v in cache_data["issues"].items()}` (comment: taken before step 2 overwrites fetched entries; `issues_snapshot` is too late for them);
  - capture `put_back_keys` from `_put_back_session_issues` (empty set when not called);
  - capture `blocked_keys` and `newly_blocked_keys` from `reread_blocked_issues` and `reread_newly_blocked_issues` (empty sets on full refresh);
  - pass `reread_keys = set(fresh_dict) | fetched_keys | put_back_keys | blocked_keys | newly_blocked_keys`.
- Re-lists never touch `cached_at` (`apply_link` never stamps).

## ALGORITHM

```
_parents_to_relist(cache_data, repo_full_name, reread_keys, prev_parents):
    marked = set()
    for key in reread_keys & cache_data["issues"].keys():
        for p in (cache_data["issues"][key].get("parent"), prev_parents.get(key)):
            if p and p["repo"].lower() == repo_full_name.lower() and str(p["number"]) in cache_data["issues"]:
                marked.add(str(p["number"]))
    return marked                                   # closed parents are skipped by link_action
```

## DATA

- `sub_issues`: `list[IssueRefData]`.
- `sub_issues_listed`: `{"total", "completed"}`, the payload counts at listing time, kept only as the re-list trigger.
- Epic progress for the hub = refs counted by `state`.

## Tests (write first) — `test_cache_links_sub_issues.py`

Same helpers as `test_cache_links.py`. The `Mock` manager's `list_sub_issue_refs` returns `DependencyRef`s.
- A parent with `sub_issues_total > 0` and counts ≠ stored → listed (one cross-repo child ref kept); `sub_issues_listed` equals its payload counts.
- A parent whose counts equal its stored counts and no child re-read → no call.
- **Progress:** child #2 (parent #1) closed and returned by the incremental list, parent #1 not in the list and with unchanged payload counts → #1 re-listed; its refs show #2 `closed` (count `completed` from the refs). The parent's `cached_at` is unchanged.
- **Gate override:** a parent with payload `sub_issues_total == 0` (lag), child re-read with `parent` = that parent → listed and the first sub-issue found. Then run a second incremental poll, with `now` past the duplicate-protection window, in which neither the parent nor the child is re-read. Neither is in the incremental list and neither is blocked, and the parent's cached payload still says 0. Assert that the found `sub_issues` refs and `sub_issues_listed` are kept and that `list_sub_issue_refs` is not called again.
- **Re-parenting:** a child cached with parent #1, re-read with parent #3 → both #1 and #3 re-listed. **Unlinking:** re-read with `parent=None` → #1 re-listed.
- **Skips:**
  - a parent in another repo;
  - a parent not cached;
  - a closed parent → no call.
- **Re-read keys:** a child re-read by `reread_blocked_issues`, and one re-read by `reread_newly_blocked_issues`, each trigger their parent. On a full refresh with `additional_issues`, a child put back by `_put_back_session_issues` triggers its parent.
- **Re-parenting of an additional issue:** an `additional_issues` child refetched in step 2 with a new parent → the old parent is re-listed too (proves `prev_parents` is taken before step 2).
- **Independence:** blocked-by listing fails and sub-issue listing succeeds on the same issue → `sub_issues_listed` updated and `blocked_by_listed` unchanged. Also the reverse.
- **No mutation:** call `update_cache_links` directly with `snapshot = dict(cache_data["issues"])` and `before = copy.deepcopy(snapshot)` taken first (entries to list, clear and trigger). Afterwards `snapshot == before`, and the re-listed keys hold new dict objects (`is not`).

Known cost (summary): a blocked child is re-read on every incremental poll, so its parent is re-listed on every poll. The "no cost" tests use non-child issues.

If `cache.py` exceeds 750 lines after this step, write one line to `pr_info/.blocked.txt` and stop.

Suggested commit message: `feat(issues): cache sub-issue refs with child-triggered parent re-lists`
