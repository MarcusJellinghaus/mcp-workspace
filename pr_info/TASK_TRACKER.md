# Task Status Tracker

## Instructions for LLM

This tracks **Feature Implementation** consisting of multiple **Tasks**.

**Summary:** See [summary.md](./steps/summary.md) for implementation overview.

**How to update tasks:**

1. Change [ ] to [x] when implementation step is fully complete (code + checks pass)
2. Change [x] to [ ] if task needs to be reopened
3. Add brief notes in the linked detail files if needed
4. Keep it simple - just GitHub-style checkboxes

**Task format:**

- [x] = Task complete (code + all checks pass)
- [ ] = Task not complete
- Each task links to a detail file in steps/ folder

---

## Tasks

### Step 1: PR-only fingerprints for PullRequestCache slot methods

See [step_1.md](./steps/step_1.md)

- [x] Implementation: tests in `test_pull_requests_bypass_and_pr_only.py` (`TestPrOnlyFingerprint` + single tests), `_one_run` accepts `issue: IssueData | None`; `_fp_root` helper and `issue=None` on `mergeable_state`, `ci_status`, `alerts`, `feedback` (+ docstrings)
- [x] Quality checks (format, mypy, ruff, pytest `tests/github_operations/caching`) — fix all issues
- [x] Commit message prepared: `feat(caching): PR-only fingerprints for PullRequestCache slot methods`

### Step 2: Bypass cached results for chosen PRs

See [step_2.md](./steps/step_2.md)

- [x] Implementation: `TestBypass` tests, `_Env.load(bypass_prs=...)`; `bypass_prs` in `__init__` / `load`, `save()` early return and disk-loop skip (+ docstrings)
- [x] Quality checks (format, mypy, ruff, pytest `tests/github_operations/caching`) — fix all issues
- [x] Commit message prepared: `feat(caching): bypass cached PullRequestCache results for chosen PRs`

### Step 3: Docs — README "GitHub caches" and release notes

See [step_3.md](./steps/step_3.md)

- [ ] Implementation: README table "What is cached", issue-less / bypass paragraphs, "Concurrency" paragraph; new top section in `docs/release-notes.md`
- [ ] Quality checks (unit suite) — fix all issues
- [ ] Commit message prepared: `docs(caching): PullRequestCache bypass, PR-only fingerprints, cache lock`

## Pull Request

- [ ] PR review: review the full branch diff against `main`, address findings
- [ ] PR summary prepared
