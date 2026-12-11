# review-implementation review log 1

## Round 1 — 2026-12-11

**Findings**:

`src/mcp_workspace/github_operations/caching/pull_requests.py:506` — medium — A re-run's in-progress phase is detected but the stale stored `ci` entry is left in place. This affects heads whose runs are off page 1 of the listing, so their stored fingerprint ends in `None`. When a failed run is re-run, it appears in the `status=in_progress` listing, the marker changes and the cache fetches live. That non-final result is not stored, so the old entry with marker `None` stays on disk. Once the re-run completes, it drops out of the listing (a re-run keeps `created_at`), the marker returns to `None` and the old `failure` is served again for up to `MAX_AGE`. The hub then shows failure → in progress → failure, although the re-run succeeded. `alerts` shares the fingerprint and has the same problem. Suggested fix: when a live fetch returns a non-final result after a fingerprint mismatch, drop that PR's stored `ci`/`alerts` entry in `save()`.

`src/mcp_workspace/github_operations/caching/pull_requests.py:518` — medium — `branch_ci_status` has the same flaw for a branch whose runs are off page 1. A final result stored with fingerprint `[None]` survives the re-run's in-progress window, because the non-final fetch stores nothing and leaves the old entry. After the re-run completes off page 1, the marker returns to `None` and the old result is served for up to 6 h. Suggested fix: on a non-final fetch, drop the stored branch entry instead of leaving it.

**Decisions**:

tasks

- In src/mcp_workspace/github_operations/caching/pull_requests.py (around line 506): when the stored fingerprint for a PR does not match, the live fetch runs, and that fetch returns a non-final CI result, remove that PR's stored `ci` and `alerts` entries in `save()` instead of keeping the old entry. Otherwise, after a re-run that sits off page 1 finishes, its marker goes back to `None` and the old `failure` is served again. Add a unit test for this: a stored final failure with a fingerprint ending in `None`, then an in-progress re-run (non-final live fetch, so the entry is dropped), then the re-run completes and the marker returns to `None`. The test must assert that the old failure is not served and a live fetch happens.
- In src/mcp_workspace/github_operations/caching/pull_requests.py (around line 518): in `branch_ci_status`, when a fetch returns a non-final result, remove the stored branch CI entry instead of keeping it. Then a final result stored with fingerprint `[None]` cannot be served again for up to 6 h after a re-run that sits off page 1 completes. Add a unit test that covers this sequence for branch CI status.

**Changes**:

applied
applied
applied

## Round 2 — 2026-12-11

**Findings**:

src/mcp_workspace/github_operations/caching/pull_requests.py:304 — low — `save()` removes the dropped `ci`/`alerts` slots (and, at line 321, the dropped branch-CI entries) from disk without looking at what the disk entry holds. If another process stored a newer final result between this run's non-final fetch and its `save()`, that result is deleted. The cost is one extra refetch on the next run; the cache stays correct.

**Decisions**:

dismiss

**Changes**:

dismiss
