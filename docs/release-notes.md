# Release notes

## Next minor release — conditional requests on the poll calls (#543)

- The incremental issue list, the open-PR list, both workflow-run listings and the base-branch tip are requested with the stored ETag. An unchanged answer (304) costs no rate limit. See [GitHub caches](github-caches.md#conditional-requests).
- The PR list and the incremental issue list ask for `per_page=100`.
- New cache keys: `etags` in `.prs.json`, `list_etag` in the issue cache. Cache versions are unchanged; older installs drop the keys when they save.

## Next minor release — traffic log: config warning, response size, 304 answers (#542)

- Traffic lines have a 13th field, the response body size in bytes. Parsers that require exactly 12 fields must change.
- A `|` inside a field is written as `%7C`.
- An unreadable `config.toml` now logs a warning (once per problem, without file content), and the traffic log reads it again on the next request instead of staying off for the process.
- `tools/traffic_log_report.py`:
  - 304 answers no longer count as logged or explained; budget sections and rankings show them in a `304` column.
  - Rankings show total (`bytes`) and average (`avg`) response size; `--sort size` orders by total.
  - Unreadable lines are reported on stderr instead of being dropped silently.
  - The script now needs `tools/traffic_log_data.py` next to it.

## Next minor release — fewer sub-issue listings (#544)

- The issue cache lists a parent's sub-issues only when the cached list can be stale, no longer each time one of its children is read. A poll that returns an unchanged issue again costs no listing call.
- Accepted delay: a changed sibling order, and changes no read child reveals (a child in another repository, a deleted child, a link change that doesn't move `updated_at`), can show up later, at the latest with the full refresh.

## Next minor release — IssueManager.get_issue removed (#536)

- `IssueManager.get_issue` is removed: use `find_issue` (`None` for a missing issue) or `get_issue_or_raise`.
- Issue cache fix: a failed read keeps the cached issue instead of dropping it; a missing issue is now also dropped by the re-read of cached issues.
- `github_issue_edit`: when the edited issue cannot be re-read, the reply says it "could not be read".
- ERROR records per issue read:
  - missing issue: two → none with `find_issue`
  - 5xx or network error: two → one
  - inaccessible repository: three → two with `find_issue`
  - 401, 403, rate limit: three → one with `find_issue`
  - transferred issue: two → one with `find_issue`
  - `transition_issue_label`: stays at two for a missing issue and for a 5xx or network error
- New WARNING for a failed read: base-branch detection, the issue cache's session issue re-read (was INFO) and its additional issues read (was nothing).
- The re-read of cached issues keeps its WARNING for a failed read, with a new text; a missing issue is logged at INFO instead.

## Next minor release — new tool replace_in_files (#534)

- New tool `replace_in_files(pattern, replacement, glob, dry_run=True, expected_count=None)` (group `workspace.write`, `read_only=False`): regex find and replace across the files matching a glob, line by line.
- Preview is the default: match counts per file, sample lines, skipped files and why a real run would be refused.
- A real run writes all files or none on a failed write; a killed process can leave a partial result. It is refused when `expected_count` differs or a file with matches may not be written.

## Next minor release — check_branch_status: pull request numbers (#537)

- `check_branch_status(issue=N)` also accepts a pull request number: it checks the head branch of that open PR and reports exactly that PR. Closed and merged PRs, and PRs whose head is in a fork or was deleted, are errors.
- Issue used for the status label, Base Branch section and last failure comment: the one issue of this repository that the PR closes, else the number in the head branch name, else none.
- A PR that closes no issue or several shows no linked-branch line (`NOT_CHECKED`). `NOT_CHECKED` never blocks for a PR target, even where the call without `issue` would report `NOT_LINKED`, `MISMATCH` or `AMBIGUOUS`.
- The lookup error prefix is now `could not resolve #N:` (was `could not resolve issue #N:`), also for issue numbers.

## Next minor release — IssueManager.find_issue (#530)

- `IssueManager.find_issue(n)`: returns the issue like `get_issue_or_raise`, or `None` when GitHub answers the issue read with 404 or 410, with nothing logged at WARNING or above. Every other failure (invalid number, inaccessible repository, transferred issue, rate limit, 403, 5xx, network) raises and is logged as in `get_issue_or_raise`. Pull request numbers are accepted.
- Limit: if access to the repository is lost after it was cached, the issue read's 404 also returns `None`.

## Next minor release — search: join overlapping context blocks (#526)

- `search_files` / `search_reference_files` with `context_lines > 0`: blocks of one file that overlap or touch are joined into one entry. A joined block adds `lines` with every matching line number (`line` is the first); a single match keeps its shape. `context_lines=0` output is unchanged.
- `max_results` and `total_matches` count matches, a joined block each of its matches; the `max_result_lines` budget counts each shared line once.
- A joined block that does not fit the budget or the 30,000-character result is returned shortened to its first matches instead of being dropped.

## Next minor release — github_issue_view: PRs into epic branches (#526)

- `github_issue_view` also lists PRs from the issue's timeline: PRs of the issue's own repository whose branch belongs to the issue (`<N>-…`, `prefix/<N>_…`), each once. A PR into an epic branch closes nothing, so it was missing before. Still one GraphQL request for the PR, linked-branch and blocker lines.
- PRs that only mention the issue, and timeline PRs from other repositories, are not added; closing PRs from other repositories stay listed as `owner/repo#N`. An unreadable timeline shows the closing PRs only.

## Next minor release — branch lookup: ignore PRs that only mention the issue (#526)

- `resolve_branch_for_issue` / `get_branch_with_pr_fallback`: the open- and closed-PR steps consider only PRs from the issue's own repository whose branch belongs to the issue (`<N>-…`, `prefix/<N>_…`) or, if there are none, PRs that close it. Behaviour change: an epic PR (e.g. `epic/session-restart`) that only mentions a sub-issue is no longer returned as its branch; the lookup falls through to the branch-name search.
- A closing PR the token can't read no longer fails the lookup; any other error in the timeline response still raises.

## Next minor release — issue cache: re-read blocked issues only on change (#522)

- An incremental refresh runs the `is:blocked` search first and re-reads a cached issue only when the search and the cache disagree (blocked ↔ not blocked), or when a blocked issue's `cached_at` is older than 15 min (`BLOCKED_REREAD_MAX_AGE_MINUTES`). Unchanged blocked issues cost no single-issue read and no parent sub-issue re-list.
- A failed, truncated (>100) or incomplete search applies only the age limit to cached blocked issues it doesn't list.
- `blocked_by_open` and the blocker list of an issue that stays blocked (a blocker added or closed among several) can be up to 15 min stale; an unblocked issue is noticed at the latest after 15 min plus one poll interval.
- Library API: `search_blocked_numbers` returns `BlockedSearch(numbers, complete)`; `reread_blocked_issues` takes `repo_identifier` and replaces `reread_newly_blocked_issues`.
- No cache version bump.

## Next minor release — rate-limit record: two counters per token (#523)

- `get_rate_limit_status()`: the record keeps every open window of a resource and returns the one with the lowest `remaining / limit`. Expired windows are dropped; if all have expired, the latest is kept. Trade-off: callers slow down or pause when one counter is low, even if the other has room.

## Next minor release — rate-limit record: reset drift, no traceback (#520)

- `get_rate_limit_status()`: resets at most 5 s apart count as one window, so a drifting `X-RateLimit-Reset` no longer keeps an old, too high budget; within a window the response with the lower `remaining` is kept whole.
- `_get_repository` logs a rate limit as one ERROR line without a traceback; a missing git remote no longer logs an ERROR with a traceback (the `ValueError` still reaches the caller), and its DEBUG call, result and timing lines are gone.

## Next minor release — GitHub tools in threads, fewer requests (#511)

- The GitHub tools and `get_base_branch` run in threads, so a slow GitHub call no longer blocks the other tools. GitHub writes run one at a time, in the order sent; a read sent with a write may show the state before it.
- `github_issue_view`: 2 requests, 3 with comments (plus the repository GET the first time per process and the base-branch trust lookup where it applies). A successful view updates the issue's existing issue-cache entry.
- `github_subissue_list`: 2 requests. A rate limit returns the normal rate-limit error. Breaking: the `degraded (rate limit)` output is gone; parsers of that line must change. A connection failure returns an error message instead of a raw tool error.
- After a connection failure, `github_issue_view`, `github_subissue_list` and `get_base_branch` send no further GitHub request in that call.
- New library API: `enable_connection_stop`, `ConnectionStop`, `ConnectionSkipped` (`github_operations._client`, see [LIBRARY_USE.md](LIBRARY_USE.md#stop-after-a-connection-failure)); `IssueManager.get_issue_for_view`, `IssueManager.list_sub_issue_rows`; `SubIssueRow`, `IssueLinks`, `query_issue_links` (`github_operations.issues.graphql_reads`); `update_cached_issue`, `read_cached_issues` (`github_operations.issues.cache_links`).
- GitHub Enterprise Server versions whose GraphQL schema lacks `blockedBy` or `subIssues`: see the [README](../README.md#available-tools) note below the tool table.

## Next minor release — search_files: size limit and narrowing hints (#515)

Applies to `search_files` and `search_reference_files`.

- No result exceeds 30,000 characters of JSON, whatever the parameters. The `warning` and `freshness` keys are added outside that limit.
- A truncated content search returns the matches that fit plus `total_files` (files with a match), `matched_files`, `folders` (top 10, `{"folder", "count"}`) and `hints` (pasteable parameter changes that narrow the search, e.g. `glob="..."`, `context_lines=0`, `output="files"`).
- Breaking: `matched_files` is now `{"file", "count"}`, top 20 by count, instead of `{"file", "lines"}`. Callers that read `lines` must change (reverses #130).
- New parameter `output="files"`: a content search returns only the paths of matching files in `files`, with `total_files` and `total_matches`; `context_lines` and `max_result_lines` have no effect.
- `skipped_files` lists the first 20 unreadable paths; `total_skipped_files` counts all.
- A truncated glob-only search adds `folders` (file counts per folder).
- The `max_result_lines` description now says what it does: a character budget for match text of `max_result_lines × 120` characters, not a line cap.

## Next minor release — traffic log: host, token ID, budget window (#500)

- Traffic-log lines have 12 fields: `timestamp | host | pid | token | command | METHOD path | status | resource remaining | used | reset | duration | call chain`. `token` is an 8-hex sha256 prefix of the token (`-` without one); `used` / `reset` are `X-RateLimit-Used` / `X-RateLimit-Reset`. Parsers of the old 8-field format must change; `tools/traffic_log_report.py` reads both.
- `traffic_log_dir` expands `~`.
- A skipped line (lock, folder or write failure) logs a warning once per process instead of being skipped silently.
- `log_request` takes a keyword `token_id` (default `-`).

## Next minor release — per-severity counts in repo alerts (#504)

- `RepoAlertKind.severity_counts: dict[str, int]`: alerts per severity over the whole first page (max 100), not only the 5 `items`. Keys are GitHub's severity strings, unnormalised (e.g. `critical`, `high`, `warning`, `none`); alerts with a null, empty or non-string severity are not counted. Secret scanning and unavailable kinds have `{}`.
- `REPO_ALERTS_CACHE_VERSION` is 2; entries written by older installs are fetched again once.

## Next minor release — comment reviews, repo alerts, CI aggregate (#502)

- CI aggregate (`ci_status`, `branch_ci_status`, `get_latest_ci_status`): finished runs no longer read as in progress. `startup_failure`, `action_required`, `stale` and any other non-success conclusion count as failure; `neutral` and `skipped` count as success; `waiting` and `requested` stay in progress.
- `PRFeedback.commented_reviews` (`CommentedReviewData`): non-empty bodies of "Comment" reviews (newest 100). `check_branch_status` shows them as `[review comment]` lines; they don't block the merge. A cached feedback entry without the key is fetched again once.
- New `caching.repo_alerts.get_repo_alerts(manager, force=False) -> RepoAlerts`: open Dependabot, secret-scanning and code-scanning (default branch) alerts of a repository — count, `truncated`, first 5 items, `unavailable` on 403/404 — cached on disk for 7.5–10 min. Import it from `mcp_workspace.github_operations.caching.repo_alerts`; required token permissions in [verify.md](verify.md#github-security).

## Next minor release — verify: [WARN] for failed warning-severity rows (#498)

- GIT, GITHUB and GITHUB SECURITY show `[WARN]`, not `[ERR]`, for a failed warning-severity check (e.g. signing consistency, branch protection, permissions, network / proxy, CodeQL). `[ERR]` now always means a failed error-severity check, which fails the run.
- With the GitHub host unreachable, GITHUB shows only `[WARN]` rows (`Network / proxy`, `Authenticated user`, `Repo accessible`).
- Exit codes are unchanged.

## Next minor release — query_issue_prs: PR times, public API (#494)

- `IssuePR`, `IssuePRs` and `query_issue_prs` are exported from `mcp_workspace.github_operations.issues`. Call `query_issue_prs(issue_manager, n) -> IssuePRs | None` (an issue's closing PRs, open, merged and closed; how it was closed); it returns `None` on any failure and never raises.
- `IssuePR` gains `created_at`, `merged_at` and `closed_at` (`str | None`, default `None`), fetched in the same GraphQL request: raw ISO 8601 strings with `Z` (e.g. `2026-12-01T10:20:30Z`). `merged_at` / `closed_at` are `None` unless the PR is merged / closed. Existing positional constructions keep working.
- `github_issue_view` output is unchanged.

## Next minor release — mergeable_state unstable / draft expire early (#491)

- `PullRequestCache.mergeable_state`: a cached `unstable` or `draft` merge state is re-read after 7.5–10 min (`PROBLEM_MAX_AGE`), like `blocked`, instead of after 6 h.
- No cache version bump; entries stored before the change keep their old expiry until they expire or the fingerprint moves.

## Next minor release — PullRequestManager.update_branch (#490)

- `PullRequestManager.update_branch(pr_number, expected_head_sha=None) -> UpdateBranchResult` merges the base into a PR branch (REST update-branch, merge only); `UpdateBranchResult` (`outcome` `accepted` / `refused` / `error`, `message`, `status`) is exported from `mcp_workspace.github_operations`.
- 409 / 422 → `refused` with GitHub's message; 404, 5xx, network → `error`; 401 / 403 / 429 raise.
- `accepted` means GitHub took the request; the merge runs asynchronously — re-read the PR.

## Next minor release — rebase conflict logged at INFO (#483)

- `rebase_onto_branch` logs a merge conflict at INFO (`Rebase onto origin/<target> stopped on merge conflicts - aborted, branch unchanged`), only after the abort succeeded; a failed abort logs only the `Failed to abort rebase: …` WARNING. Return type (`bool`) and the other WARNINGs are unchanged.

## Next minor release — PullRequestCache CI change detection (#479)

- New `PullRequestCache.branch_ci_status(branch) -> CIStatusData`: cached CI status of a branch without a PR, no jobs. Raises `GitHubRateLimitError` like the other query methods. `CIResultsManager.get_latest_ci_status` is unchanged and stays live.
- `ci_status` / `alerts` see a re-run, new run or finished run on the same commit after the next snapshot, instead of after 6 h. Cost: +2 requests per repo per snapshot, only for callers of CI, alerts or branch CI.
- Problem results (open alerts, unresolved threads or changes requested, `blocked`) expire after 7.5–10 min (`PROBLEM_MAX_AGE`).
- No cache version bump; entries written by older installs are fetched again once.

## Next minor release — PullRequestCache open-PR list fields (#481)

- `OpenPullRequest` gains `title`, `html_url`, `assignees` and `requested_reviewers` (user logins, pending requests only), parsed from the open-PR list without extra requests. The keys are `NotRequired`; read them with `.get()`.
- A cache file without them is fetched again once; there is no version bump and stored results are kept.
- New `PullRequestCache.open_prs() -> list[OpenPullRequest]`: all open PRs of the repo from the snapshot, with the same snapshot rules (60 s duplicate protection, `bypass_prs` forces a fetch) and rate-limit handling as `find_pr`. The returned dicts are read-only; there is no order guarantee.

## Next minor release — PullRequestCache bypass and PR-only fingerprints (#478)

- `PullRequestCache.load(pr_manager, *, bypass_prs=frozenset())`: PRs in `bypass_prs` ignore their stored results for that run; `save()` replaces their entries with the run's final results. A non-empty set re-fetches the open-PR snapshot and base tips.
- `mergeable_state(pr, issue=None)`, `ci_status(pr, issue=None)`, `alerts(pr, issue=None)`, `feedback(pr, issue=None)`: without an issue the fingerprint uses the PR's `updated_at`. `label_events(pr, issue)` unchanged.
- Existing calls are unaffected.

## Next minor release — git describe and reflog (#470)

- `git` tool: new command `describe` (`--tags`, `--all`, `--long`, `--always`, `--abbrev`, `--exact-match`, `--first-parent`, `--contains`, `--candidates`, `--match`, `--exclude`). `--dirty` and `--broken` are not allowed. Failures raise like `rev_parse`.
- `git log` accepts `-g` / `--walk-reflogs`: `log -g --oneline -n 8` replaces `git reflog -8`. There is no `reflog` command.
- URL credentials are removed from `log -g` output.

## Next minor release — branch-status polling returns data (#459)

- New `poll_branch_status(project_dir, max_log_lines=300, ci_timeout=0, pr_timeout=0, *, target=None) -> BranchStatusPollResult` in `mcp_workspace.checks.branch_status_polling`: the same waits and collection as `async_poll_branch_status`, returning `report` (`BranchStatusReport`) and `wait_context` (`WaitContext | None`) instead of text.
- `wait_context` is `None` when no wait ran: no timeout requested, no current branch, branch not on the remote (report carries "Push branch to remote…"), or the remote target's managers could not be built.
- `async_poll_branch_status` and the `check_branch_status` tool output are unchanged.

## Next minor release — copy_reference_files (#462)

- New tool `copy_reference_files(reference_name, files, dry_run=False, overwrite=False, ref=None)` (group `workspace.reference`, `read_only=False`): copies `{source, destination}` items from a reference project into the workspace. Per-item outcomes `created`, `overwritten`, `mode_set`, `identical`, `refused`, `failed`; one item's refusal never stops the others. A differing destination needs `overwrite=True`.
- Checkout semantics: each file gets the bytes `git checkout` of the workspace would write (its `.gitattributes`, `core.autocrlf`, `core.eol`). A `filter=` destination is refused. A reference read as a local folder, or a non-git workspace, is copied as raw bytes.
- Mode and staging: the source's executable bit is applied; under `core.fileMode=false` it is staged with `git add --chmod`, only for the call's own destinations, never `-f`. Destinations follow `.mcp-file-access`; a read-only one is refused.
- `dry_run=True` writes nothing and reports `would_create` / `would_overwrite` / `would_set_mode` with a diff per differing file — a drift check against the reference.
- `ref` reads a branch, tag or SHA in the reference clone instead of `origin/<default>`; an unknown ref gets one forced fetch.

## Next minor release — public linked-branch check (#457)

- New `check_linked_branch(manager, issue_number, branch_name) -> LinkedBranchCheck` in `mcp_workspace.checks.linked_branch`: the linked-branch check of `check_branch_status` (no `issue` argument) for an explicit issue number and a caller-built `IssueBranchManager`. Never raises; a failed lookup → `UNKNOWN`. Never returns `NOT_CHECKED`.
- `LinkedBranchCheck` (frozen): `state` (`LinkedBranchStatus`, unchanged semantics), `linked_branches`, `closing_prs` (all open closing PRs), `matching_closing_pr` (first closing PR headed by `branch_name`), `closing_pr_candidate`.
- Name-only data, as `check_branch_status` without `issue`: closing PRs are matched by head branch name and may include merged and fork PRs. `check_branch_status(issue=N)` uses a repository-aware lookup and can differ.
- `check_branch_status` output unchanged.

## Next minor release — check_branch_status issue target (#456)

- `check_branch_status(issue=N)` checks issue N's branch, taken from GitHub: its single linked branch, else the single open PR that closes it (target repository only). Ambiguous or unresolvable → `Error: …` listing the candidates and why each was ignored.
- Checked-out branch → full local checks with N as the issue. Any other branch, or `reference_name=R` → remote mode from GitHub only: `Target:` first line, `Tasks=NOT_CHECKED`, never `Ready to merge` (`GitHub checks clean — task tracker not checked`); rebase status from GitHub compare.
- `issue` needs a GitHub token. No arguments → unchanged output.
- Python API: `collect_branch_status(..., *, target=None)`, `BranchStatusReport.remote` / `target_label`, `TaskTrackerStatus.NOT_CHECKED`.

## Next minor release — base-branch detection that builds its own managers (#458)

- New `detect_base_branch(project_dir, current_branch=None, issue_data=None) -> str | None` and `detect_base_branch_with_source(...) -> tuple[str, BaseBranchSource] | None`, exported from `github_operations`. They build `PullRequestManager` / `IssueManager` from `project_dir` (a manager that can't be built, e.g. no token, is skipped) and run the `git_operations` detection: issue Base Branch → PR base → merge-base → default branch.
- A malformed Base Branch section is skipped and detection falls back, unlike the `get_base_branch` tool, which errors.
- `git_operations.detect_base_branch*` are unchanged; `BaseBranchSource` stays in `git_operations`.

## Next minor release — cache file lock (#451)

- New public module `mcp_workspace.utils.file_lock` (stdlib only): `file_lock(path, timeout)` context manager, raising `FileLockTimeout` (a `TimeoutError`, so an `OSError`) when the lock is still held after `timeout`; plus the primitive `try_lock_fd` / `unlock_fd`.
- Every read-modify-write of the issue, PR and branch caches runs under `<cache file>.lock`, with a 5 s timeout. A lock failure skips that save with a warning; the call still returns its data.
- `get_all_cached_issues` merges into the cache file instead of overwriting it: label writes and single-issue refreshes made by other processes during a poll survive. For an entry changed on disk since the poll loaded it, the disk labels win.
- The traffic log now locks a high-offset byte (was byte 0), like `file_lock`. An old and a new install appending to the same traffic log at once don't exclude each other, so their lines can interleave.

## Next minor release — issue cache links (#450)

- `get_all_cached_issues` entries carry `blocked_by` refs, `sub_issues` refs, `parent`, and the payload counts `sub_issues_total` / `sub_issues_completed`. Epic progress is counted from the states of the `sub_issues` refs.
- Cache schema v3: the first poll after the update does a full refresh, with link calls. An install still writing v2 to the same cache file forces a full refresh on every poll, so update mcp-workspace on the hub machine (mcp-coder tool env) and on the Jenkins agents together.
- New `refresh_issue_in_cache(repo_identifier, issue_manager, number)` (exported from `github_operations.issues`, with `IssueRefData`) re-reads one issue and writes only its entry and the sub-issue refs of its old and new parent.

## Next minor release — github_issue_view shows the issue's PRs (#440)

- `github_issue_view` always adds lines after the header (`State:`, untrusted summary, `Linked branches:`): one per PR, `PR: #N open|open (draft)|merged|closed → <base>` (`owner/repo#N` for other repositories), then for a closed issue `Closed: completed by PR #N` / `completed by commit <sha7>` (`owner/repo#N`, `owner/repo@<sha7>` for other repositories) / `completed` / `not planned` / `duplicate` (bare `Closed` for old issues without a reason). Costs one extra GraphQL request.
- A failed lookup (incl. rate limit and older GitHub Enterprise Server schemas) shows `PR: unknown (lookup failed)` and no `Closed` line.
- A PR in another repository is trusted only through `trusted_commenters`; untrusted PR lines read `PR: [untrusted @login] …`.
- Tools that parse the rendered view must ignore the new header lines; use `body_file` for the body.

## Next minor release — git_branch update=True (#441)

- `git_branch(name, update=True)`: fetches `origin` with `--prune`, switches, then fast-forwards the branch to `origin/<name>` (never merges, rebases, forces or pushes). One line per outcome; a refused update after a switch is `Error: switched to <name>, but not updated: <reason>`. With `create=True` it only fetches first.
- A branch that exists only on GitHub no longer needs a separate fetch before `git_branch(name, update=True)`.
- New library API: `fast_forward_current_branch(project_dir) -> FastForwardResult` (`git_operations.branches`, non-fetching), `fetch_origin_pruned(path) -> GitOutput` (`git_operations.origin_fetch`).
- `switch_branch`'s not-found message now points to `git_branch(update=True)` instead of "run git fetch first".
- Needs git 2.27+ for `merge --no-autostash`.

## Next minor release — bot review authors reported as `<slug>[bot]` (#439)

- `check_branch_status`, mcp-coder's `check-branch-status` CLI and mcp-coder PR-health report the author of bot review threads and changes-requested reviews as `<slug>[bot]` (e.g. `github-advanced-security[bot]`), as the REST-based tools already did; was the bare slug.
- `trusted_commenters`: list a bot once, as `<slug>[bot]`; that form now matches in every tool. A bare entry such as `github-advanced-security` no longer trusts these bot items (no migration step) and trusts a user account of that name.
- mcp-coder PR-health reads feedback through the PR cache; cached entries keep the bare login until they expire (6 h), longer while a not-yet-upgraded install on the same machine keeps writing the cache file. The cache version is unchanged.

## Next minor release — move_file keeps git history for special names (#433)

- `move_file` now uses `git mv` for tracked files with non-ASCII or leading-dash names, and for leading-dash destinations (was a filesystem move, losing the rename).

## Next minor release — git_commit keeps a staged mode change (#425)

- `git_commit(paths=…)` / `commit_paths` commit a mode change that exists only in the index (`git add --chmod=+x`, `git update-index --chmod=+x`), also for new files and on an unborn HEAD; before, under `core.fileMode=false`, it was dropped or the commit failed with an empty error.
- Such a commit is built in a temporary index; other staged paths stay staged. During a merge or cherry-pick it is refused with git's `cannot do a partial commit during a …` message.
- `nothing_to_commit` is decided by comparing the paths against HEAD: a path whose worktree was reverted to HEAD while a change stays staged is `nothing_to_commit` (was an empty `commit_failed`).
- A failed commit's error text now includes git's stdout after its stderr.

## Next minor release — verify CodeQL row checks default setup (#426)

- `verify` GITHUB SECURITY: the `CodeQL workflow` row is now `CodeQL`; its key in `github_security_rows` is `codeql` (was `codeql_workflow`). Same position, still seven rows.
- `verify_github_security` returns a sixth key, `codeql_default_setup` (`GET /repos/{owner}/{repo}/code-scanning/default-setup`): `ok=True` with the languages, `ok=False` `not configured`, or `ok=None` `not accessible`.
- The workflow scan counts only steps whose `uses:` is `github/codeql-action/init` or `github/codeql-action/analyze`; `upload-sarif` no longer counts. The default-setup check needs Administration: Read (classic token: `repo`, or `public_repo`); without it the row falls back to the workflow scan.
- A repository whose only `codeql-action` step is `upload-sarif` (e.g. a Scorecard workflow) now shows `[ERR]` unless default setup is configured. mcp-workspace itself may be one while its default setup is off (mcp_coder#1163).

## Next minor release — mcp-workspace verify (#409)

- New command `mcp-workspace verify [--project-dir DIR] [--reference-project …]... [--log-level LEVEL]`: prints FILE ACCESS (workspace, accepted and rejected references), GIT, GITHUB and GITHUB SECURITY in the `mcp-coder verify` format. Exit codes: `0` all ok; `1` a FILE ACCESS `[ERR]` row, a failed GIT/GITHUB check, or a setup error (`Error: …` on stderr); `2` usage error. GITHUB SECURITY is exit-neutral. See [verify.md](verify.md).
- `verify` anywhere but first (e.g. `mcp-workspace --project-dir DIR verify`) now stops startup with `verify must be the first argument`, instead of being ignored as an unknown argument.
- New public API: `mcp_workspace.cli.verify_formatting` (`format_git_section`, `format_github_section`, `format_github_security_section`, `format_file_access_section`) and `mcp_workspace.github_operations.github_security_rows(project_dir) -> dict[str, CheckResult]`.
- Reference-project warnings no longer show credentials embedded in the raw `--reference-project` argument.
- PyYAML is now a runtime dependency.

## Next minor release — file tools use mcp-coder-utils fs; LF default (#400)

- New files, files without line breaks, and ties in mixed files get `.gitattributes` `eol=`, else LF (was the platform default, CRLF on Windows); existing files with a dominant ending keep it.
- Requires mcp-coder-utils with `fs.write_text` / `fs.check_path_within` (mcp-coder-utils#88 or later).

## Next minor release — .mcp-file-access surfaced to agents (#404)

- `.git` paths refused by `read_file`, the write tools and `read_reference_file` now give `Security error: Path '<p>' is inside a git directory, which the file tools do not access.` (was the gitignore message).
- Removed `file_tools.directory_utils.check_path_not_gitignored` (no callers; it ignored `.mcp-file-access`).
- New gitignore refusal wording: `Path '<p>' is excluded by .gitignore rules and cannot be accessed. The user can expose it with a rule in .mcp-file-access. Use list_directory() to see available files.` In a reference project: `… with a rule in that project's .mcp-file-access. Use list_reference_directory() to see available files.` While the rules file is invalid: `Path '<p>' is excluded by .gitignore rules and cannot be accessed; .mcp-file-access is invalid (<problems>), so no rule exposes it. Use list_directory() to see available files.` (reference: `that project's …`, `list_reference_directory()`).
- `search_files` / `search_reference_files`: while `.mcp-file-access` is invalid, results carry a `warning` key with the same `WARNING: .mcp-file-access is invalid (…)` text as the listing's first line.
- `list_directory`: a gitignored file exposed `read-only` by a rule is now labelled ` (read-only, not committed)`; a tracked read-only file keeps ` (read-only)`. No line is labelled while `.mcp-file-access` is invalid.
- `list_reference_directory`: a gitignored file exposed by that project's `.mcp-file-access` is now labelled ` (not committed)`; no other label is shown, since every reference file is read-only. `search_files` / `search_reference_files` stay unmarked.
- New public API `verify_file_access(project_dir) -> FileAccessVerification` (keys `rules_file`, a `CheckResult` row, and `overall_ok`) in `mcp_workspace.file_tools`, `file_tools.file_access` and `file_tools.directory_utils`. The server calls it at startup for the workspace and each existing reference project, so an invalid `.mcp-file-access` is logged before the first tool call.

## Next minor release — search_files glob fixes (#405)

- `search_files` / `search_reference_files`: a glob with a reversed character range (e.g. `[b-a]x`) now raises the documented "matches nothing by construction" `ValueError` instead of `re.error`; on Windows, globs match case-insensitively without lower-casing the pattern, so ranges like `[A-z]` keep their meaning.

## Next minor release — file access rules via .mcp-file-access (#83)

- New repo-root rules file `.mcp-file-access`: one `<level> <gitignore pattern>` per line, levels `read-only` / `read-write`, last match wins. Rules override the gitignore default: they make committed paths read-only and expose gitignored paths read-only or read-write. `.mcp-file-access` itself is always read-only; `.git` stays refused. An invalid file refuses every write and exposes nothing. No file → unchanged behaviour. See [file-access.md](file-access.md#access-rules-mcp-file-access).
- `list_directory` lists exposed paths; file lines that differ from the default end in ` (read-only)` or ` (read-write, not committed)`. An invalid rules file adds a `WARNING:` first line. Listing an ignored directory is allowed when the walk scope reaches it. Changed in #404, see above.
- `search_files`, `search_reference_files` and `list_reference_directory` include exposed paths, unmarked. `check_file_size` is unchanged and still excludes every gitignored file. Changed in #404, see above.
- New refusal: `No write access to '<path>' (rule '<pattern>' in .mcp-file-access)`, `(built-in)` for the rules file, `(.mcp-file-access is invalid: …)` for an invalid file. `body_file` targets of `github_issue_view` get the same write check.
- `move_file` and `delete_directory` check every file in the tree: refused when any file is read-only by rule; `move_file` is also refused with `Move refused: …` when a hidden file would become accessible at the destination.
- `move_file` into a gitignored destination is a plain filesystem move, never `git mv`, so a tracked file moved there ends up untracked.
- New public API in `mcp_workspace.file_tools` and `mcp_workspace.file_tools.file_access`: `FileAccess` (`HIDDEN` < `READ_ONLY` < `READ_WRITE`), `get_file_access(path, project_dir) -> FileAccess`, `validate_access_rules(project_dir) -> list[str]`. `is_path_gitignored`, `check_path_not_gitignored` and `list_files` are unchanged. Changed in #404, see above.
- Removed (internal): `toolset._context.check_not_gitignored`, replaced by `check_readable` / `check_writable`.

## Next minor release — gitignore rules follow git (#392)

- Every file tool now applies nested `.gitignore` files and `.git/info/exclude` (worktrees and submodules included) with git's precedence, not only the project-root `.gitignore`. Listing a subdirectory no longer shows names the outer rules ignore. See [file-access.md](file-access.md#path-confinement) for the remaining differences from git.
- `list_directory` refuses an ignored directory, like `read_file` does.
- New refusal wording: `Path '<p>' is excluded by .gitignore rules and cannot be accessed. Use list_directory() to see available files.` (was `File '<p>' is excluded by .gitignore and …`). Changed in #404, see above.
- Removed from `file_tools.directory_utils`: `read_gitignore_rules`, `apply_gitignore_filter`, `filter_with_gitignore`. Signatures of `is_path_gitignored`, `check_path_not_gitignored` and `list_files` are unchanged; `list_files` returns `[]` for an ignored directory. Changed in #404, see above.
- Requires `igittigitt>=2.4.0`.

## Next minor release — workspace tools as `ToolSpec`s (#378)

- New `mcp_workspace.toolset.tool_specs(project_dir, *, reference_projects=None, read_max_lines=DEFAULT_READ_MAX_LINES, file_size_limit=None, fail_on_reviews=False, enforce_base_branch_format=True) -> tuple[ToolSpec, ...]`: every MCP tool as a framework-neutral `ToolSpec` (`mcp_coder_utils.tool_spec`), bound to `project_dir`, with `group` and `read_only`. Does not import `mcp`; each call has its own settings and file locks. See [LIBRARY_USE.md](LIBRARY_USE.md), including the TLS note for library callers.
- New `mcp_workspace.server.create_server(project_dir, **settings) -> FastMCP`: a fresh server per call, built from `tool_specs`. `run_server` uses it. The module-level `mcp` object and the `set_*` setters are removed, as is `server_reference_tools.py`.
- MCP tool list unchanged: same names and input schemas. Parameter descriptions moved into the JSON schema, so tool descriptions no longer contain `Args:` sections.

## Next minor release — line limit for full reads (#380)

- Full reads in `read_file` / `read_reference_file` are capped at 2000 lines by default, with a note giving the next `start_line` / `end_line`; explicit ranges are not capped. Set via `--read-max-lines` or `[mcp_workspace] read_max_lines` in `config.toml`; `0` disables.
- `file_tools.DEFAULT_READ_MAX_LINES` is exported for library callers.

## Next minor release — git_operations: line-ending-only dirt helpers (#373)

Adds helpers to `mcp_workspace.git_operations` for clearing a working tree whose only changes are line endings (MarcusJellinghaus/mcp_coder#1266).

### New functions

- `renormalize_paths(paths: list[Path], project_dir) -> GitResult` — `git add --renormalize`; deleted or missing path → `success=False` (exit 128).
- `is_staged_diff_cr_only(paths: list[Path], project_dir) -> bool` — staged diff of `paths` is CR-at-EOL only; any error → `False`.

## Next minor release — github_operations: fingerprint-based PR and branch-lookup caches (#361)

### Summary

Adds the `mcp_workspace.github_operations.caching` subpackage: disk caches for open PRs,
per-PR results and issue → branch lookups, valid while a fingerprint is unchanged, so
mcp_coder's per-minute `vscodeclaude` runs stop re-querying GitHub
(MarcusJellinghaus/mcp_coder#1300). Rate limits now raise a dedicated exception instead of
being swallowed. See the README section "GitHub caches" for files, validity rules and what
stays live.

### New API

- `GitHubRateLimitError` — exported from `mcp_workspace.github_operations`; attributes `message: str`, `reset_at: datetime | None`. Raised by all caches on a rate limit; nothing is saved for that run.
- `caching.pull_requests.PullRequestCache` — `load(pr_manager)`, `find_pr(branch)`, `base_tip(base_branch)`, `mergeable_state(pr, issue)`, `ci_status(pr, issue)`, `alerts(pr, issue) -> AlertsResult`, `feedback(pr, issue)`, `label_events(pr, issue)`, `save()`.
- `pr_types.AlertsResult` — `TypedDict`: `alerts: list[AlertData]`, `skipped: int | None`, `final: bool`; act only on `final: True`.
- `caching.branches.BranchLookupCache` — `load(manager)`, `lookup(issue) -> BranchLookup`, `save()`.
- `caching.branches.invalidate_branch_entry(repo_identifier, issue_number)` — called by `create_remote_branch_for_issue` on success.
- `IssueBranchManager.resolve_branch_for_issue(issue_number, repo_owner, repo_name) -> BranchLookup` — raises on every error (`ValueError`, `BranchLookupError`, `GitHubRateLimitError`, `GithubException`) instead of returning `None`. `BranchLookupError` is exported from `github_operations.issues`.
- `issues.BranchLookup` — `NamedTuple`: `status: "found" | "not_found" | "ambiguous"`, `branch: str | None`.
- `issues.get_issue_cache_last_checked(repo_identifier) -> datetime | None`.
- `IssueManager.check_body_trust(issue) -> BodyTrustResult` — no caching; one editor GraphQL request per call with an untrusted author; raises `GitHubRateLimitError` on a rate limit.
- `issues.BodyTrust` — enum `TRUSTED` / `UNTRUSTED` / `LOOKUP_FAILED`, values `trusted` / `untrusted` / `lookup_failed`.
- `issues.BodyTrustResult` — `NamedTuple`: `status: BodyTrust`, `reason: str`.

### Behaviour changes

- `get_all_cached_issues` raises `GitHubRateLimitError` on a rate limit instead of
  returning stale data, and saves nothing. Other errors keep the stale-return path.
- `get_branch_with_pr_fallback` returns `None` when the linked-branch query fails, instead
  of continuing with the timeline fallback.

### Deprecations

- `_get_cache_file_path`, `_load_cache_file`, `_save_cache_file` and
  `_log_stale_cache_entries` exports from `github_operations.issues` will be removed after
  MarcusJellinghaus/mcp_coder#1300 ships. Use `get_issue_cache_last_checked`.

### Assumptions still to verify against live GitHub

- New comments and reviews bump the PR's `updated_at`.
- Resolving a review thread may **not** bump the PR's `updated_at`; the issue `updated_at`
  in the fingerprint and the maximum age cover this.
- A CI run finishing and the base branch moving do **not** bump the PR's `updated_at`
  (hence the CI and base-tip fingerprints).
- Linking a branch to an issue, or a PR cross-referencing it, bumps the issue's `updated_at`.

## Next minor release — git_operations: missing operations, remote queries, rebase primitives (#352)

### Summary

Adds the `mcp_workspace.git_operations` primitives mcp-coder needs so it can stop running
git directly (MarcusJellinghaus/mcp_coder#1299): commit/stage/pull operations, remote
queries without fetch, a rebase-conflict probe, and the building blocks for driving a
rebase that has stopped mid-flight. All additions are exported from
`mcp_workspace.git_operations`. Minor release; the compatibility notes below list the
small behaviour changes to existing functions.

### New functions

All take `project_dir: Path` (the repository) unless noted.

- `pull(project_dir) -> GitResult` — `git pull --no-edit` from the upstream; honors `pull.rebase`.
- `commit_paths(message: str, paths: list[Path], project_dir) -> CommitResult` — commit only `paths` (`git commit --only`).
- `unstage_paths(paths: list[Path], project_dir) -> GitResult` — remove `paths` from the index, keep working-tree content.
- `get_working_tree_status(project_dir) -> StatusResult` — staged, modified and untracked files in one call.
- `probe_rebase_conflicts(project_dir, base_ref: str) -> RebaseProbe` — predict a rebase conflict via `git merge-tree --write-tree` (git 2.38+).
- `probe_origin_branch(project_dir, branch: str) -> BranchProbe` — does `refs/heads/<branch>` exist on origin (ls-remote, no fetch).
- `list_remote_branches(project_dir) -> RemoteBranchesResult` — every head on origin (ls-remote, no fetch).
- `detect_base_branch_with_source(project_dir, current_branch=None, issue_data=None, pr_manager=None, issue_manager=None) -> Optional[tuple[str, BaseBranchSource]]` — base branch plus how it was found.
- `is_rebase_in_progress(project_dir) -> bool`
- `rebase_start(project_dir, onto_ref: str) -> RebaseResult` — no fetch, no auto-abort.
- `rebase_continue(project_dir) -> RebaseResult` — does not stage first.
- `rebase_skip(project_dir) -> RebaseResult`
- `rebase_abort(project_dir) -> GitResult` — success no-op when no rebase is running.
- `reset_hard(project_dir, sha: str) -> GitResult`
- `list_unmerged_paths(project_dir) -> list[str]` — repo-relative, forward slashes.
- `get_conflict_blob_info(project_dir) -> ConflictBlobInfoResult` — stages present and binary flag per unmerged path.
- `read_conflict_stage(project_dir, stage: int, path: str) -> ConflictStageResult` — content of stage 1/2/3.
- `resolve_take_theirs_or_remove(project_dir, path: str) -> GitResult` — take stage 3 (the replayed feature commit) and stage it, or remove the path if stage 3 is absent.
- `has_staged_changes(project_dir) -> bool` — index differs from HEAD (empty tree on an unborn HEAD).
- `list_tree(project_dir, ref: str, path: str) -> TreeListing` — direct contents of a directory at any ref.

Paths are matched literally (`*`, `[`, `:(` have no special meaning). Refs/shas starting
with `-` are rejected.

### New types

`TypedDict`s unless noted; every `*Result`/`*Probe`/`TreeListing` extends `GitResult`.

- `GitResult` — `success: bool`, `error: Optional[str]`, `returncode: Optional[int]`, `stderr: Optional[str]` (`returncode`/`stderr` are `None` when no git process ran).
- `StatusResult` — `clean`, `staged`, `modified`, `untracked`.
- `RebaseProbe` — `status: "conflict" | "clean" | "unsupported" | "error"`, `files`.
- `BranchProbe` — `exists: Optional[bool]` (`None` when origin couldn't answer).
- `RemoteBranchesResult` — `branches` (empty on failure).
- `BaseBranchSource` — `Enum`: `ISSUE="issue"`, `PR="pr"`, `MERGE_BASE="merge_base"`, `DEFAULT="default"`.
- `RebaseResult` — `status: "completed" | "stopped_on_conflict" | "error"`.
- `ConflictBlobEntry` — plain: `path`, `stages: list[int]`, `is_binary`.
- `ConflictBlobInfoResult` — `entries: list[ConflictBlobEntry]`.
- `ConflictStageResult` — `content: Optional[str]` (`None` for a binary blob or an absent side), `is_binary`.
- `TreeEntry` — plain: `mode`, `type`, `sha`, `path`.
- `TreeListing` — `entries: list[TreeEntry]`.

### Result contract

- `success` means the goal was reached, so `if result["success"]:` is always safe.
- Conflict outcomes (a rebase stopped on a conflict, a probe that found one) are
  `success=False, error=None`; read `status` to tell them apart from real errors.
- `GitResult` functions don't raise for routine failures, including "not a git
  repository" — they return an error result.
- Plain-value queries (`is_rebase_in_progress`, `has_staged_changes`,
  `list_unmerged_paths`) raise `ValueError` for a non-repo and `GitCommandError` for any
  other git failure. Nothing fails open.

### Compatibility

- `CommitResult` is now a `GitResult` subtype with required `returncode` and `stderr`.
  Code that builds a `CommitResult` literal must add both keys (mcp-coder:
  `tests/test_module_integration.py:90`). New `error_category` value
  `"nothing_to_commit"`.
- `clone_repo` accepts an existing empty directory (previously `ValueError`). Clone errors
  no longer chain the original exception, and credentials are scrubbed from URLs in the
  message.
- `detect_base_branch` gains an optional trailing `issue_manager`; return type unchanged.
- `get_full_status` reads the `-z` status: paths are raw UTF-8 (no C-quoting), a
  staged-renamed-then-modified file is reported by its new path (not `old -> new`), and a
  status failure gives all-empty lists (never partial).
- `rebase_onto_branch` no longer aborts a rebase that was already in progress; it returns
  `False` and leaves it alone.
- `stage_all_changes` no longer reports success when it cannot read the status; it runs
  `git add --all` directly, so any git failure is `False`.
- `commit_all_changes` returns `success=False` (`error_category="commit_failed"`) when
  `git status` fails, instead of reporting "nothing to commit".

### Migration traps

- `rev-parse --verify origin/<base>` → `get_remote_branch_commit_sha(project_dir, branch_name)`
  (`git_operations.branch_queries`); returns the full sha.
- `git diff HEAD --stat` → `git_diff(project_dir, ["HEAD", "--stat"])`
  (`git_operations.read_operations`) truncates at 100 lines and returns
  `"No changes found"` when the diff is empty.
- `get_remote_url` returns `None` both for "no origin" and "not a git repository".
