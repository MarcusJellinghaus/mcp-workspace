# check_branch_status: accept a pull request number (#537)

## Goal

`check_branch_status(issue=N)` also works when `N` is a pull request number. It checks the
PR's head branch and reports exactly that PR. Issue numbers behave as today, with one
lookup request.

## Rules

Which issue supplies the status label, Base Branch section and last failure comment:

| The PR closes (issues in this repository) | Issue used | Linked-branch line |
|---|---|---|
| exactly one | that issue | `OK via PR` |
| none or several | number in the head branch name | not shown (`NOT_CHECKED`) |
| none or several, no number in the name | none: label `unknown` | not shown (`NOT_CHECKED`) |

- An unreadable closing reference, or an unreadable list, means "not exactly one".
- A closing reference to another repository does not count (compare repository node ids).
- Base branch: the issue's Base Branch section, else the PR's base.
- Errors (state checked first):
  - `could not resolve #N: no issue or pull request #N`
  - `PR #N is closed` / `PR #N is merged`
  - `PR #N '<head>' cannot be checked (other repository | deleted fork | branch deleted)`
- The `Target:` line stays `owner/repo#N → <branch>`, remote targets only.
- A PR closed or merged during the wait is reported as `PR=NOT_FOUND`.
- A failed PR lookup (`get_pull_request` returns `{}`) gives review gate `UNKNOWN`.
- `NOT_CHECKED` never blocks.

## Architectural / design changes

- **One lookup for both cases.** The candidates query asks for `issueOrPullRequest(number:)`
  with `__typename`. It returns `IssueBranchCandidates` or the new `PullRequestCandidate`.
- **The target carries the PR.** `BranchStatusTarget.pull_request` holds the parsed
  `PullRequestCandidate` (`None`: not a PR target). Collectors take the PR number and base
  from it and never look the PR up by head branch, which could return another PR.
- **`issue_number` is optional.** Collectors skip the issue read when it is `None`.
- **Unchanged:** `git_operations`, the polling code, rendering logic, `pr_timeout`.

Deliberately not done: a PR manager wrapper that hides the asked-for PR, and one shared
result type for issues and PRs.

## Behaviour notes

- The lookup-failure prefix changes from `could not resolve issue #N:` to
  `could not resolve #N:`, also for issue numbers.
- A PR whose number, state, head or base is unreadable gives
  `could not resolve #N: could not read PR #N`.
- The response shape for open and fork PRs was not checked live; tests use mocks.

## Files

No folders or modules are added to `src/` or `tests/`.

Modified source:

- `src/mcp_workspace/github_operations/issues/issue_branch_candidates.py`
- `src/mcp_workspace/github_operations/issues/branch_manager.py`
- `src/mcp_workspace/checks/branch_status_target.py`
- `src/mcp_workspace/checks/branch_status.py`
- `src/mcp_workspace/checks/branch_status_remote.py`
- `src/mcp_workspace/checks/branch_status_rendering.py` (comment only)
- `src/mcp_workspace/toolset/checks.py` (texts only)
- `README.md`, `docs/release-notes.md`

Modified tests:

- `tests/checks/test_branch_status_target.py`
- `tests/checks/test_branch_status_local_target.py`
- `tests/checks/test_branch_status_remote.py`
- `tests/github_operations/issues/test_issue_branch_candidates.py` (existing mocks and messages)

Created: only these plan files in `pr_info/steps/`.

## Line limits

Files are limited to 750 lines. `README.md` is at 750: edit lines in place.
`branch_manager.py` is at 734: PR types, parsing and dispatch go in
`issue_branch_candidates.py`.

## Steps

The order keeps every commit working: PR numbers are accepted only in step 4, after the
collectors can handle them.

1. [Parse a PR node](step_1.md)
2. [Target carries the PR; local collector](step_2.md)
3. [Remote collector](step_3.md)
4. [Query, resolution, texts and docs](step_4.md)
