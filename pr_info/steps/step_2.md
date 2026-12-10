# Step 2 — Bypass cached results for chosen PRs

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_2.md`) only.
> Step 1 is done. TDD: write the tests first, run them (they must fail), then implement. Follow
> `.claude/CLAUDE.md` (MCP tools only). Run format, mypy, ruff and the pytest commands listed
> below; all must pass. Commit once with the message given below, passing explicit `paths`.

## Precondition

If `tests/github_operations/caching/test_pull_requests_bypass_and_pr_only.py` does not exist or
`pull_requests.py` has no `_fp_root`, write one line to `pr_info/.blocked.txt` and stop.

## WHERE

- `src/mcp_workspace/github_operations/caching/pull_requests.py` — `__init__`, `load`, `save`
- `tests/github_operations/caching/_pr_cache_test_helpers.py` — `_Env.load`
- `tests/github_operations/caching/test_pull_requests_bypass_and_pr_only.py` — new class

## WHAT

```python
def __init__(self, pr_manager: PullRequestManager, data: dict[str, Any],
             *, bypass_prs: frozenset[int] = frozenset()) -> None

@classmethod
def load(cls, pr_manager: PullRequestManager,
         *, bypass_prs: frozenset[int] = frozenset()) -> PullRequestCache

def save(self) -> None   # signature unchanged

# test helper
def load(self, bypass_prs: frozenset[int] = frozenset()) -> PullRequestCache:   # _Env
    return PullRequestCache.load(self.manager, bypass_prs=bypass_prs)
```

No change to `_cached`, `_store`, `_snapshot_or_fetch`, `_merged_snapshot`, slot methods.

## HOW

- `load` passes `bypass_prs=bypass_prs` to `cls(...)`.
- `load` docstring, Args: `bypass_prs: PRs whose stored results are ignored and, on save,
  replaced by this run's final results; non-empty also forces a new open-PR snapshot.`
- `save` docstring: reword "No-op after a rate limit or when nothing was fetched" to "No-op
  after a rate limit, or when nothing was fetched and ``bypass_prs`` is empty", and add "A PR
  in ``bypass_prs`` keeps only this run's final slots (a slot a concurrent run stored for it
  in between is lost; it is fetched again later)."
- Module docstring: one sentence — "``load(..., bypass_prs=...)`` ignores the stored results of
  the given PRs for one run, replaces them on save, and fetches a new snapshot."

## ALGORITHM

```
__init__:
    self._bypass = frozenset(str(n) for n in bypass_prs)
    self._loaded_snapshot = None if self._bypass else _valid_snapshot(data.get("snapshot"))
    self._loaded_results = {k: v for k, v in _valid_results(data.get("results", {})).items()
                            if k not in self._bypass}
save:
    if self._rate_limited or not (self._snapshot_dirty or self._fetched_results or self._bypass): return
    in the disk loop:  if key in self._bypass: continue      # then existing setdefault().update()
```

## DATA

File format unchanged. After a bypass save, `results[str(N)]` holds only the slots this run
stored (final results); absent when none were final; pruned as today if N left the snapshot.

## Tests (class `TestBypass` in `test_pull_requests_bypass_and_pr_only.py`)

Fixtures: `fetch` (step 1) and a `list_events` fixture patching
`events_mixin._list_issue_events` with `Mock(return_value=[_event()])` (as in
`test_pull_requests_results.py`). Helper `_all_slots(cache, n)`: calls `mergeable_state`,
`ci_status`, `alerts`, `feedback`, `label_events` with `_open_pr(n)`, `_issue(n)`.

1. `test_bypassed_pr_refetched_others_cached` — `_Env([5, 6])`; normal run of all slots for 5
   and 6 + save; reset mocks; bypass `{5}` run of all slots for 5 and 6 → each fetch made once,
   for PR 5 only (`get_pull` called with 5, `get_workflow_runs` with `head_sha="sha5"`, `fetch`
   with `(manager, 5)`, `_collect_pr_feedback` with 5, `list_events` once).
2. `test_fresh_results_served_by_later_normal_run` — `env.runs = [_run("completed", "failure")]`,
   normal `ci_status` run; `env.runs = [_run()]`; bypass run → `success`; normal run → `success`,
   no further `get_workflow_runs` call.
3. `test_not_final_ci_drops_old_entry` — stored `failure`; `env.runs = [_run("in_progress", None)]`;
   bypass run calling only `ci_status` + save → `"5"` not in `_read()["results"]`; next normal
   `ci_status` run fetches again.
4. `test_alerts_fetched_ci_fetched_once` — normal alerts run; bypass run: `ci_status` then
   `alerts` → `get_workflow_runs` +1, `fetch` +1, `alerts["final"] is True`.
5. `test_snapshot_forced_within_window` — normal run `find_pr("5-x")`, `base_tip("main")`, save;
   bypass `{5}` run doing the same → `get_pulls.call_count == 2`, `get_branch.call_count == 2`.
6. `test_empty_bypass_does_not_force_snapshot` — same with `bypass_prs=frozenset()` →
   `get_pulls.call_count == 1`.
7. `test_rate_limit_save_is_noop` — normal `ci_status` run stored; bypass run with
   `get_workflow_runs.side_effect = _rate_limit()` → `GitHubRateLimitError`; save; file content
   unchanged (`_read()` equal before and after).

## Checks

```
mcp__mcp-tools-py__run_format_code
mcp__mcp-tools-py__run_mypy_check
mcp__mcp-tools-py__run_ruff_check
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/github_operations/caching"])
```

## Commit

`feat(caching): bypass cached PullRequestCache results for chosen PRs`
