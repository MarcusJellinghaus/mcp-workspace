# Step 7 — Sub-issue lists, child trigger, re-parenting, re-read keys

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_7.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache_links.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- `src/mcp_workspace/github_operations/issues/types.py` (pending re-list marker)
- New `tests/github_operations/issues/test_cache_links_sub_issues.py`
- New `tests/github_operations/issues/test_cache_links_sub_issues_relist.py` (re-parenting, pending re-list, direct `update_cache_links`)
- New `tests/github_operations/issues/_sub_issue_cache_helpers.py` (helpers shared by both)

## WHAT

```python
_KINDS: tuple[LinkKind, ...] = ("blocked_by", "sub_issues")

def _parents_to_relist(cache_data: CacheData, repo_full_name: str, reread_keys: set[str],
                       prev_parents: Mapping[str, IssueParentData | None]) -> set[str]: ...

def update_cache_links(manager: "IssueManager", repo_identifier: RepoIdentifier,
                       cache_data: CacheData, reread_keys: set[str],
                       prev_parents: Mapping[str, IssueParentData | None], *, force: bool) -> int: ...

def keep_cached_parents(entries: Mapping[str, IssueData],
                        prev_parents: Mapping[str, IssueParentData | None]) -> dict[str, IssueData]:
    """Return entries with each previously cached key's parent reset to its cached value; never mutates."""
```

`cache._put_back_session_issues(...) -> set[str]`: the keys it re-fetched and stored. It previously returned `None`.

`types.IssueData` gains `sub_issues_relist_pending: NotRequired[bool]` (comment: a child-triggered re-list of this parent failed or was skipped; the next poll lists it). `LINK_FIELDS` gains `"sub_issues_relist_pending"`, so `carry_over_links` keeps the marker when the parent is re-read before the retry.

## HOW

- `apply_link` gains the `"sub_issues"` branch: `manager.list_sub_issue_refs(repo_full_name, entry["number"])`.
- `update_cache_links` computes `triggered = _parents_to_relist(...)` and passes `triggered=(kind == "sub_issues" and key in triggered)` to `link_action`. `link_action` already lets a trigger override both count gates, and skips closed entries first.
- **Pending re-list marker** (the trigger lives only in this poll's re-read keys, and the parent's cached payload counts still equal its `sub_issues_listed`, so without a marker a failed triggered re-list would wait for the full refresh):
  - `link_action` rule 2 becomes `triggered or entry.get("sub_issues_relist_pending")` → `list` (only for `kind == "sub_issues"`); the marker overrides both count gates like a trigger.
  - `apply_link`'s `"list"` result drops `sub_issues_relist_pending` (a successful listing clears it). The `"clear"` result drops it too.
  - Non-rate-limit failure: `apply_link` returns its input entry unchanged (the same object) only on such a failure. When that happens for a `sub_issues` listing that was triggered or pending, `update_cache_links` stores `{**entry, "sub_issues_relist_pending": True}` (a new dict; old list and `sub_issues_listed` kept).
  - Rate-limit stop: before returning, `update_cache_links` sets the marker (new dict) on every open key in `triggered` whose sub-issue listing did not succeed in this poll, so parents not yet reached are retried at the next poll.
  - `refresh_issue_in_cache` (step 8) uses the same marker: its parent re-list goes through `apply_link`, so a successful listing clears the marker, and step 8 sets `sub_issues_relist_pending` on every parent whose re-list fails or is skipped by a rate limit.
- `get_all_cached_issues`:
  - right after `_load_cache_file`, take `prev_parents = {k: v.get("parent") for k, v in cache_data["issues"].items()}` (comment: taken before step 2 overwrites fetched entries; `issues_snapshot` is too late for them);
  - capture `put_back_keys` from `_put_back_session_issues` (empty set when not called);
  - capture `blocked_keys` and `newly_blocked_keys` from `reread_blocked_issues` and `reread_newly_blocked_issues` (empty sets on full refresh);
  - pass `reread_keys = set(fresh_dict) | fetched_keys | put_back_keys | blocked_keys | newly_blocked_keys`.
  - The two save paths that skip the link step, the duplicate-protection return and the stale-cache fallback, write the step-2 entries via `merge_into_cache_file(path, keep_cached_parents({k: cache_data["issues"][k] for k in fetched_keys}, prev_parents), stamps)`. A key in `prev_parents` gets its cached `parent` back (`None` included). A key not cached before keeps the fetched `parent`. The in-memory `cache_data` and the returned list keep the fetched `parent`. Comment: the link step didn't run, so the file keeps the old `parent`. The next poll that re-reads the child then still sees the change against `prev_parents` and re-lists the old and the new parent.
- `keep_cached_parents` lives in `cache_links.py` (keeps `cache.py` small) and builds new dicts (`{**entry, "parent": prev}`). It never writes into an entry.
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
- **Re-parenting on a path that skips the link step:**
  - Seed: child #2 cached with parent #1, both parents #1 and #3 open and cached, #1's `sub_issues` holding #2, and a recent `last_checked`.
  - Poll A, duplicate-protected: pass #2 as an additional issue with a stale `cached_at`, re-fetched with parent #3. `list_sub_issue_refs` is not called, and the saved file still has #2's `parent` == #1.
  - Poll B, an incremental poll past the window: #2 is in the incremental list (parent #3), and `list_sub_issue_refs` returns `[]` for #1 and `[#2]` for #3. Both #1 and #3 are re-listed, #1's `sub_issues` no longer holds #2, #3's holds it, and #2's saved `parent` is #3.
  - Unit tests for `keep_cached_parents`: a cached key gets its old `parent` (also `None`), an uncached key keeps the fetched one, and the input dicts are not mutated.
  - The stale-fallback path: step 4 raises a non-rate-limit error after step 2 re-fetched #2 with a new parent, and the saved file keeps #2's cached `parent`.
- **Retry of a failed triggered re-list** (two polls; parent payload counts equal its `sub_issues_listed` throughout, parent never re-read):
  - Poll A: child #2 (parent #1) closed and in the incremental list; `list_sub_issue_refs` for #1 raises `GithubException(500)`. The saved #1 keeps its old `sub_issues` and `sub_issues_listed` and has `sub_issues_relist_pending is True`.
  - Poll B, past the window, neither #1 nor #2 re-read: #1 is listed, its refs show #2 `closed`, and the marker is gone.
  - Parametrise poll A with a rate limit (`GitHubRateLimitError`) hit on an earlier listing, so #1 is never reached: #1 gets the marker, and poll B lists it.
  - `link_action` table rows: marker set, counts equal stored, not forced, not triggered → `list`; marker set on a closed entry → `keep`.
- **Independence:** blocked-by listing fails and sub-issue listing succeeds on the same issue → `sub_issues_listed` updated and `blocked_by_listed` unchanged. Also the reverse.
- **No mutation:** call `update_cache_links` directly with `snapshot = dict(cache_data["issues"])` and `before = copy.deepcopy(snapshot)` taken first (entries to list, clear and trigger). Afterwards `snapshot == before`, and the re-listed keys hold new dict objects (`is not`).

Known cost (summary): a blocked child is re-read on every incremental poll, so its parent is re-listed on every poll. The "no cost" tests use non-child issues.

If `cache.py` exceeds 750 lines after this step, write one line to `pr_info/.blocked.txt` and stop.

Suggested commit message: `feat(issues): cache sub-issue refs with child-triggered parent re-lists`
