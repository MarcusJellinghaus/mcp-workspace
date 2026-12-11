# Step 5 — Docs

## LLM prompt
Read `pr_info/steps/summary.md` and this file. Update the `pull_requests.py` module docstring, the
README section "GitHub caches" and `docs/release-notes.md` to describe the run-marker change
detection, the cached branch CI and the two expiries. Follow the Writing style in `.claude/CLAUDE.md`.
Run format, mypy, ruff, the unit suite; commit as one commit.

## WHERE
- `src/mcp_workspace/github_operations/caching/pull_requests.py` (module docstring only)
- `README.md` — "GitHub caches" (Validity, What is cached, What stays live)
- `docs/release-notes.md` — new top entry

## WHAT
Module docstring (add, keep short):
- Layer 1 also holds run markers (max run `updated_at` per head SHA / branch), listed once per
  snapshot on the first CI / alerts / branch-CI call (2 requests).
- `ci` / `alerts` fingerprints include the head SHA's marker; `branch_ci_status` entries live in
  their own top-level `branch_ci` section keyed by branch, fingerprint = branch marker, merged on
  save separately from `results` and pruned by expiry only.
- Problem results (open alerts, unresolved threads / changes requested, `blocked`) expire after
  `PROBLEM_MAX_AGE`; others after `MAX_AGE`.

README:
- Validity: the 6 h safety net becomes "6 h, 10 min for problem results (open alerts, unresolved
  threads or changes requested, `blocked`)".
- "What is cached" table: snapshot row mentions run markers; CI status and alerts rows add
  "run marker of `head_sha`"; new row "Branch CI (`branch_ci_status`)" | run marker of the branch |
  "any run not `completed`".
- One sentence: a re-run on the same commit is seen once the snapshot is re-fetched (≤ 60 s
  protection); a head whose runs are not among the newest 100 listed falls back to the max age.
- "What stays live": drop "CI status for a branch without an open PR".

Release notes (new section at the top, `## Next minor release — PullRequestCache CI change
detection (#479)`):
- `PullRequestCache.branch_ci_status(branch) -> CIStatusData` (no jobs; raises
  `GitHubRateLimitError`; `CIResultsManager.get_latest_ci_status` unchanged and live).
- `ci_status` / `alerts` see re-runs on the same commit after the next snapshot; +2 requests per
  repo per snapshot, only for CI / alerts / branch-CI callers.
- Problem results expire after 7.5–10 min (`PROBLEM_MAX_AGE`).
- No cache version bump; entries written by older installs are fetched again once.

## TDD
Docs only; no tests.

## Checks
`run_format_code`; `run_mypy_check`; `run_ruff_check`; unit suite. Commit:
`docs(caching): describe CI change detection and branch CI cache`.
