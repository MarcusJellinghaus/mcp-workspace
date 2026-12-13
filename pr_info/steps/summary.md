# Summary — #491: treat mergeable_state `unstable` and `draft` as problem states

## Goal

A cached `unstable` or `draft` merge state is re-read from GitHub within
`PROBLEM_MAX_AGE` (10 min, jittered to 7.5–10 min) instead of `MAX_AGE` (6 h).

## Why

The `mergeable_state` fingerprint `[_fp_root(pr, issue), head_sha, base_tip]`
does not move when CI finishes or when an issue-linked PR is marked ready for
review. A cached `unstable` (often reported while checks still run) or `draft`
therefore stays stale for hours. Only `blocked` currently gets the short expiry.

## Architectural / design changes

- No new modules, classes or public API. No change to the fingerprint,
  `PROBLEM_MAX_AGE`, `MAX_AGE` or `PRS_CACHE_VERSION`.
- The set of `mergeable_state` problem states moves from a single equality
  check (`state == "blocked"`) to a module-level constant in `_pr_fetch.py`:
  `_MERGEABLE_PROBLEM_STATES = frozenset({"blocked", "unstable", "draft"})`.
  `_mergeable_problem(state)` becomes a membership test against it.
- `_mergeable_state` (the only caller) is unchanged: it already passes
  `problem=_mergeable_problem(state)` to `_store`, which picks
  `PROBLEM_MAX_AGE`.
- No cache version bump: entries stored before the change keep their old
  expiry until they expire or the fingerprint moves (one-time lag, as in #479).

## Files modified

| File | Change |
|------|--------|
| `src/mcp_workspace/github_operations/caching/_pr_fetch.py` | Add `_MERGEABLE_PROBLEM_STATES`; `_mergeable_problem` uses it; docstring |
| `src/mcp_workspace/github_operations/caching/pull_requests.py` | Module docstring: list `unstable`, `draft` beside `blocked` |
| `src/mcp_workspace/github_operations/caching/_store.py` | `PROBLEM_MAX_AGE` comment: list `unstable`, `draft` |
| `README.md` | Cache section: "10 min for problem results (…)" lists `unstable`, `draft` |
| `docs/release-notes.md` | New top "Next minor release" entry for #491 |
| `tests/github_operations/caching/test_pull_requests_expiry.py` | Predicate cases; parametrise short-expiry and refetch tests |

No files or folders are created (besides these plan files).

## Steps

1. `step_1.md` — problem-state set, tests and docs (one commit).
