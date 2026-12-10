# Step 3 — Docs: README "GitHub caches" and release notes

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_3.md`) only.
> Steps 1 and 2 are done. Docs only — no code changes. Follow `.claude/CLAUDE.md` (MCP tools
> only, writing style). Run the unit suite listed below; it must pass. Commit once with the
> message given below, passing explicit `paths`.

## Precondition

If `PullRequestCache.load` in `pull_requests.py` has no `bypass_prs` parameter, write one line
to `pr_info/.blocked.txt` and stop.

## WHERE

- `README.md` — section `## GitHub caches`
- `docs/release-notes.md` — new section at the top

## WHAT

README, table "What is cached":
- rows `mergeable_state`, CI status, Code-scanning alerts, PR feedback: first fingerprint
  element becomes "issue `updated_at` (PR `updated_at` without an issue)".
- Label events and Branch lookup rows unchanged.

README, after the paragraph below the table, add:
- "`mergeable_state`, `ci_status`, `alerts` and `feedback` accept `issue=None` for a PR without
  an issue; such entries are not invalidated by a relabel. One entry per PR slot: calls with
  and without the issue replace each other's entry."
- "`PullRequestCache.load(manager, bypass_prs=frozenset({N}))` re-fetches every slot of PR N
  for that run and replaces its stored entries with the new final results; a non-empty
  `bypass_prs` also re-fetches the open-PR snapshot within the 60 s protection."

README, section "Concurrency" — replace the paragraph (removes "There is no file lock"):
- "`save()` runs reload → merge → write under a lock on a `<cache file>.lock` sidecar
  (`run_locked`). Entries fetched this run overwrite those on disk; everything else on disk is
  kept; a PR in `bypass_prs` keeps only this run's entries. Deleted entries are not resurrected.
  A lock not free within 5 s skips the save with a warning."

Release notes, new top section:

```
## Next minor release — PullRequestCache bypass and PR-only fingerprints (#478)

- `PullRequestCache.load(pr_manager, *, bypass_prs=frozenset())`: PRs in `bypass_prs` ignore their stored results for that run; `save()` replaces their entries with the run's final results. A non-empty set re-fetches the open-PR snapshot and base tips.
- `mergeable_state(pr, issue=None)`, `ci_status(pr, issue=None)`, `alerts(pr, issue=None)`, `feedback(pr, issue=None)`: without an issue the fingerprint uses the PR's `updated_at`. `label_events(pr, issue)` unchanged.
- Existing calls are unaffected.
```

## HOW / ALGORITHM / DATA

Text edits only; no code, no data structures.

## Checks

```
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"])
```

## Commit

`docs(caching): PullRequestCache bypass, PR-only fingerprints, cache lock`
