# GitHub caches

`mcp_workspace.github_operations` keeps disk caches so repeated short-lived commands (e.g. mcp_coder's `vscodeclaude status` / `launch`) don't re-query GitHub every run.

Files, one set per repository, in `<app-data>/mcp_coder/coordinator_cache/`:

| File | Contents |
|---|---|
| `<owner_repo>.issues.json` | Issue cache |
| `<owner_repo>.prs.json` | Open-PR snapshot and per-PR results |
| `<owner_repo>.branches.json` | Issue → branch lookups |
| `<owner_repo>.labels.json` | Repository labels, used by `github_label_list` and `github_issue_set_status` |

All four are safe to delete; they are rebuilt on the next run. A corrupt or version-mismatched `.prs.json` / `.branches.json` is treated as empty.

## Validity

- An entry is valid while its **fingerprint** (the data it depends on) is unchanged.
- A maximum age per entry — 6 h, 10 min for problem results (open alerts, unresolved threads or changes requested, `blocked`, `unstable`, `draft`) — is only a safety net; expiry is spread out so entries are rechecked a few at a time.
- Not-final results are returned but never stored. Errors are never stored, except a 403/404 on code-scanning alerts (alerts could not be checked), which is stored as a skip.
- On a rate limit, `GitHubRateLimitError` is raised (`message`, `reset_at`) and nothing is saved for that run.
- The label cache has no fingerprint: it is kept for up to 24 h and reloaded only when missing, invalid or expired, or on `refresh_labels=True`. A rate-limited reload falls back to the existing entry and marks the footer stale.

## What is cached

| Entry | Fingerprint | Not final (re-fetched next run) |
|---|---|---|
| Open-PR snapshot + base-branch tip SHAs + run markers (newest workflow-run `updated_at` per head SHA and per branch) | — (re-fetched after 60 s duplicate protection, or when its PRs lack the list fields) | — |
| `mergeable_state` | issue `updated_at` (PR `updated_at` without an issue), PR `head_sha`, base tip SHA | `unknown` / `None` |
| CI status | issue `updated_at` (PR `updated_at` without an issue), PR `head_sha`, run marker of `head_sha` | any run not `completed`, no runs |
| Code-scanning alerts | issue `updated_at` (PR `updated_at` without an issue), PR `head_sha`, run marker of `head_sha` | any CI run not `completed`, no runs (no alerts request is made) |
| Branch CI (`branch_ci_status`) | run marker of the branch | any run not `completed` |
| PR feedback | issue `updated_at` (PR `updated_at` without an issue), PR `updated_at` | any section `unavailable` |
| Label events | issue `updated_at` | — |
| Branch lookup (found / not found / ambiguous) | issue `updated_at` | — |

`OpenPullRequest` carries `title`, `html_url`, `assignees` and `requested_reviewers` (user logins, pending requests only); the keys are optional, so read them with `.get()` defaults. `PullRequestCache.open_prs()` returns all open PRs of the repo from the snapshot, with no per-PR request.

Run markers come from one repo-wide listing of the newest 100 workflow runs (2 [conditional requests](#conditional-requests) per snapshot, only when CI, alerts or branch CI is asked for). A re-run on the same commit is seen once the snapshot is re-fetched (≤ 60 s protection); a head whose runs are not among those listed falls back to the max age.

A relabel bumps the issue's `updated_at` and so invalidates every entry for that issue. Creating a branch with `create_remote_branch_for_issue` deletes its branch-lookup entry. The cached `mergeable_state` is reliable for conflict detection (`dirty`) only. `mergeable_state`, `ci_status`, `alerts` and `feedback` accept `issue=None` for a PR without an issue; such entries are not invalidated by a relabel. One entry per PR slot: calls with and without the issue replace each other's entry. `PullRequestCache.load(manager, bypass_prs=frozenset({N}))` re-fetches every slot of PR N for that run and replaces its stored entries with the new final results; a non-empty `bypass_prs` also re-fetches the open-PR snapshot within the 60 s protection.

## Conditional requests

Five poll requests send the ETag of the last answer (`If-None-Match`):

| Request | Stored data | ETags kept in |
|---|---|---|
| Incremental issue list | parsed issues | issue cache, `list_etag` (the last URL only) |
| Open-PR list | parsed PRs | `.prs.json`, `etags` |
| Newest workflow runs | run markers | `.prs.json`, `etags` |
| In-progress workflow runs | run markers | `.prs.json`, `etags` |
| Base-branch tip | SHA | `.prs.json`, `etags` |

If nothing changed, GitHub answers 304, which costs no rate limit. The stored data is used again and counts as freshly checked.

An entry is keyed by the exact URL, query string included, and used only with the token that made it. The issue list URL contains `since`, so the first poll after the cursor moves is unconditional.

Expiry: a `.prs.json` entry gets the 6 h maximum age on a 200 and keeps it on a 304, so the answer is fetched in full again. `list_etag` has none; a full refresh drops it.

When no ETag is sent or stored:

| Case | Sent | Stored |
|---|---|---|
| Full refresh of the issue cache | no | no |
| `bypass_prs` (`.prs.json` requests) | no | yes, replaces the old entry |
| PR or issue list with a full first page (100 items) or more pages | no (nothing stored) | no |
| Issue list that needed the trusted-commenters allowlist (a `### Base Branch` section by an author without a trusted role), since a replay would miss a changed allowlist | no (nothing stored) | no |
| No string token | no | no |

A replayed issue counts as read for the blocked state, so a dependency change is not re-read for it in that poll. The full refresh corrects it at the latest.

## What stays live

`set_status` and label transitions; `create_plan` prerequisites; `fix_conflict` mergeability polling; CI wait loops in `check_branch_status` / `create_pr`; all MCP server tools, except the label lists of `github_label_list` and `github_issue_set_status`.

## Concurrency

`save()` runs reload → merge → write under a lock on a `<cache file>.lock` sidecar (`run_locked`). Entries fetched this run overwrite those on disk; everything else on disk is kept; a PR in `bypass_prs` keeps only this run's entries. `etags` is merged per URL. Deleted entries are not resurrected. A lock not free within 5 s skips the save with a warning.
