# Step 6 — Link step for blocked-by lists, force flag, rate limits, metrics, schema v3

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_6.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache_links.py`
- `src/mcp_workspace/github_operations/issues/_cache_io.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- New `tests/github_operations/issues/test_cache_links.py`
- `tests/github_operations/issues/test_cache_full_refresh.py` (schema pin)
- `tests/github_operations/issues/test_cache_refresh.py` / `test_cache_io.py` (v2 → v3)
- `docs/release-notes.md`

## WHAT

```python
LinkKind = Literal["blocked_by", "sub_issues"]
LinkAction = Literal["list", "clear", "keep"]
_KINDS: tuple[LinkKind, ...] = ("blocked_by",)          # step 7 adds "sub_issues"

def ref_data(ref: DependencyRef) -> IssueRefData: ...
def _payload_counts(entry: IssueData, kind: LinkKind) -> dict[str, int | None]: ...
def link_action(entry: IssueData, kind: LinkKind, *, force: bool, triggered: bool = False) -> LinkAction: ...
def apply_link(manager: "IssueManager", repo_full_name: str, entry: IssueData,
               kind: LinkKind, action: LinkAction) -> IssueData: ...
def update_cache_links(manager: "IssueManager", repo_identifier: RepoIdentifier,
                       cache_data: CacheData, *, force: bool) -> int: ...
```

`_cache_io._log_cache_metrics`: new branch `action == "links"`, which logs `Cache links for {repo}: calls={calls}` at debug level. Update the docstring's action list.

`cache.py`: `CACHE_SCHEMA_VERSION: int = 3`. Update the comment above it: v2 installs writing the same file force a full refresh, with link calls, on every poll, so hub and agents update together.

`docs/release-notes.md`: add a `## Next minor release — issue cache links (#450)` section at the top (same style as the existing entries):
- `get_all_cached_issues` entries carry `blocked_by` refs, `sub_issues` refs, `parent`, and the payload counts `sub_issues_total` / `sub_issues_completed`. Epic progress is counted from the states of the `sub_issues` refs.
- Cache schema v3: the first poll after the update does a full refresh, with link calls. An install still writing v2 to the same cache file forces a full refresh on every poll, so update mcp-workspace on the hub machine (mcp-coder tool env) and on the Jenkins agents together.

Step 8 adds the `refresh_issue_in_cache` bullet to this section.

## HOW

- `_payload_counts`:
  - `blocked_by` → `{"open": blocked_by_open, "total": blocked_by_total}`;
  - `sub_issues` → `{"total": sub_issues_total, "completed": sub_issues_completed}` (used in step 7);
  - values read with `.get()`.
- Field names: the list is `kind`, the stored counts `f"{kind}_listed"`. Work on `dict[str, Any]` copies and `cast(IssueData, ...)` the result, since TypedDicts can't be indexed with a computed key.
- `apply_link`:
  - `"blocked_by"` calls `manager.list_dependencies(repo_full_name, entry["number"], "blocked_by")`. The `"sub_issues"` branch comes in step 7; until then it raises `ValueError` for any other kind.
  - Returns a new dict, except on a non-rate-limit failure, where it returns its input entry itself (step 7 detects a failed listing by `result is entry`).
  - Rate limits: re-raise `GitHubRateLimitError`; convert a raw one via `to_rate_limit_error` (`raise rl from e`).
  - Any other exception: `logger.warning(...)` and return `entry` unchanged (old list and stored counts kept, so the next poll retries).
- `update_cache_links`:
  - loops over all cached keys, then `_KINDS`;
  - counts the `"list"` actions;
  - catches `GitHubRateLimitError`, logs a warning and stops (lists done so far stay in `cache_data`);
  - logs `_log_cache_metrics("links", repo_name, calls=calls)` and returns `calls`.
  - It must never raise a rate limit: the outer handler in `get_all_cached_issues` would re-raise it and discard the refresh.
- Wiring in `get_all_cached_issues`:
  - right after step 5b2, outside its `if not was_full_refresh` branch, before step 5c (stamps);
  - call `update_cache_links(issue_manager, repo_identifier, cache_data, force=was_full_refresh)`;
  - comment: the step runs on full and incremental refresh, never changes `cached_at`, and on full refresh re-lists every open issue with a non-zero count (catches a link swapped for another).
- `cache_links` imports `IssueManager` only under `TYPE_CHECKING`.

## ALGORITHM

```
link_action(entry, kind, force, triggered):
    if entry.get("state") != "open": return "keep"
    if triggered: return "list"
    counts = _payload_counts(entry, kind)
    if counts["total"] is None: return "keep"
    if not force and counts == entry.get(f"{kind}_listed"): return "keep"   # before the zero clear
    if counts["total"] == 0: return "clear" if (kind in entry or f"{kind}_listed" in entry) else "keep"
    return "list"                                   # force, or counts differ from stored

apply_link(..., "clear"): return new dict without kind and f"{kind}_listed"   # no call
apply_link(..., "list"):  refs = lister(...); return {**entry, kind: [ref_data(r) for r in refs], f"{kind}_listed": _payload_counts(entry, kind)}
```

## DATA

- `blocked_by`: `list[IssueRefData]`.
- `blocked_by_listed`: `{"open": int | None, "total": int | None}` (a plain dict; JSON round-trips equal).
- `update_cache_links` returns the number of listing calls.

## Tests (write first) — `test_cache_links.py`

Model on `test_cache_dependencies.py` / `test_cache_newly_blocked.py` (`_issue`, `_seed`, `_run`). The `Mock` manager's `list_dependencies` returns `DependencyRef`s.
- `link_action` table test covering every rule: closed; `None` total; zero with and without stored fields; counts equal / different; force; `triggered`. Include the state a triggered re-list leaves behind: `sub_issues` refs present, `sub_issues_listed == {"total": 0, "completed": 0}`, payload counts still 0/0, not forced, not triggered → `keep` (not `clear`). The equal-counts check runs before the zero-count clear, so a list found by a triggered re-list survives later untriggered polls. The two-poll test through `get_all_cached_issues` is in step 7, where the child trigger is wired.
- Incremental: a blocked issue in the incremental list with counts ≠ stored → listed. The entry carries `IssueRefData` dicts (one cross-repo ref) and `blocked_by_listed` equal to its counts. `cached_at` is the step-5c stamp only.
- **Freshness:**
  - (a) an issue cached unblocked that the `is:blocked` search reports (patch `search_blocked_numbers` as the existing tests do), re-read with counts 1/1 → listed after this refresh;
  - (b) an already-blocked issue re-read with counts 2/2 while stored 1/1 → re-listed.
- **No cost:** an open blocked issue re-read with counts equal to its stored counts → `list_dependencies` not called; an issue not re-read at all → not called.
- **Count 0:** an issue with a list and stored counts, re-read with counts 0 → list and `blocked_by_listed` removed, no call.
- `blocked_by_total` `None` → no call, list kept.
- **Closed** issue with counts > 0 → no call.
- **Full refresh** (`force_refresh=True`): an open issue whose counts equal its stored counts (carried from the snapshot) is re-listed.
- **Failure:** `list_dependencies` raises `GithubException(500)` → warning; old list and stored counts kept; the refresh is saved; the next run retries (called again).
- **Rate limit:** two issues to list, the second raises (parametrise: `GitHubRateLimitError`, `make_retry_error(429)` from `tests/github_operations/conftest.py`):
  - `get_all_cached_issues` returns normally;
  - the saved file has the first issue's new list and the second's old list;
  - `last_checked` advanced;
  - a warning is logged.
  - The same on full refresh: the old lists remain.
- **Metrics:** debug log `Cache links for repo: calls=N` (caplog).
- **Schema:**
  - update `test_cache_full_refresh.py`'s pin to `CACHE_SCHEMA_VERSION == 3`;
  - add a test (in `test_cache_refresh.py`) that a version-2 file whose entries lack the new fields loads, gets one full refresh and is saved with version 3.

Existing cache tests whose `Mock` manager doesn't configure `list_dependencies` get a `Mock` back. The step then logs a warning and keeps the entry. Where such a test asserts on warnings or exact entries and now fails, set `list_dependencies.return_value = []` in that test; don't weaken the assertion.

If `cache.py` exceeds 750 lines after this step, write one line to `pr_info/.blocked.txt` and stop.

Suggested commit message: `feat(issues): cache blocked-by refs per issue (schema v3)`
