# Summary — #478: PullRequestCache bypass for chosen PRs; PR-only fingerprints

## Goal

Two additions to `PullRequestCache`
(`src/mcp_workspace/github_operations/caching/pull_requests.py`), both opt-in so every
existing caller (`PullRequestCache.load(manager)`, slot methods called with `(pr, issue)`)
behaves exactly as today:

1. **PR-only fingerprints** — `mergeable_state`, `ci_status`, `alerts`, `feedback` accept
   `issue: IssueData | None = None`. Without an issue, fingerprint position 0 is the PR's
   own `updated_at` instead of the issue's. `label_events` keeps a required issue.
2. **Bypass for chosen PRs** — `PullRequestCache.load(pr_manager, *, bypass_prs=frozenset({N}))`:
   for one run, PR N ignores its disk entries, `save()` replaces N's stored slots with this
   run's final results, and a non-empty set forces a fresh open-PR snapshot (and base tips).

## Architectural / design changes

The bypass is decided **once, in `__init__`**, so the lookup and fetch paths stay unchanged:

| Where | Change | Effect |
|---|---|---|
| `__init__` | `self._bypass = frozenset(str(n) for n in bypass_prs)` | result keys are strings |
| `__init__` | `_loaded_results` drops keys in `self._bypass` | `_cached()` (unchanged) never sees disk entries of a bypassed PR, but still hits `_fetched_results` → `_alerts`' CI-finality check works, CI fetched once per run |
| `__init__` | `_loaded_snapshot = None` when `bypass_prs` is non-empty | `_snapshot_or_fetch()` (unchanged) fetches a new snapshot with empty `base_tips`; empty set → today's behaviour |
| `save()` early return | also proceeds when `self._bypass` is non-empty | a bypass run that stored nothing (e.g. CI `in_progress`) still removes the old entries |
| `save()` disk loop | `continue` for keys in `self._bypass` | the existing `setdefault().update()` then leaves exactly this run's final slots → "replace"; no final slot → PR entry absent |

PR-only fingerprints: one module helper `_fp_root(pr, issue) -> str | None` (issue's
`updated_at`, else the PR's), used as fingerprint position 0 in the four slot methods.
`_alerts` passes `issue` on to `_ci_status`, as today. The `feedback` fingerprint without an
issue is `[pr.updated_at, pr.updated_at]` — kept, one code path.

Unchanged: rate-limit handling (`_rate_limited` → `save()` no-op), `_cached`, `_store`,
`_snapshot_or_fetch`, `_merged_snapshot`, the lock (`run_locked`), file format and version.

Known, accepted consequences (documented, not coded around):
- One stored entry per PR slot: assessing a PR alternately with and without its issue evicts
  the other's entry on each save.
- Issue-less entries lose the issue-relabel invalidation (covered by `MAX_AGE` / bypass).
- A bypassed PR's slots are replaced even if the run never queried it; a concurrent normal run's
  slot for that PR can be lost — both only cost a later re-fetch.

## Files

Modified:
- `src/mcp_workspace/github_operations/caching/pull_requests.py` — `_fp_root`, `issue=None`,
  `bypass_prs`, `save()`, module and method docstrings
- `tests/github_operations/caching/_pr_cache_test_helpers.py` — `_one_run` accepts
  `issue: IssueData | None`; `_Env.load(bypass_prs=...)`
- `README.md` — section "GitHub caches" (tables "What is cached", bypass line, "Concurrency")
- `docs/release-notes.md` — new top section with the new signatures

Created:
- `tests/github_operations/caching/test_pull_requests_bypass_and_pr_only.py` — tests for
  both features (existing PR-cache test files are near the 750-line cap)

## Steps

1. PR-only fingerprints (tests + implementation) — one commit
2. Bypass for chosen PRs (tests + implementation) — one commit
3. Docs: README "GitHub caches" and release notes — one commit
