# Summary — #490 `PullRequestManager.update_branch` (merge the base into a PR branch)

## Goal

Add `PullRequestManager.update_branch(pr_number, expected_head_sha=None) -> UpdateBranchResult`,
a thin wrapper over GitHub REST `PUT /repos/{owner}/{repo}/pulls/{pull_number}/update-branch`.
mcp_coder's hub uses it for "Update branch (merge main in)"; mcp_coder may not import
PyGithub, so the call lives here, next to `merge_pull_request`.

## Architectural / design changes

- **New method on the existing `PRMergeMixin`** (`github_operations/pr_merge_mixin.py`).
  No new mixin, no new module: `PullRequestManager` already inherits `PRMergeMixin`, so the
  method is available on the manager without touching `pr_manager.py`.
- **Direct request, not PyGithub's helper.** `PullRequest.update_branch()` uses `requestJson`
  and returns `status == 202`, never raising on HTTP errors. The new method calls
  `repo.requester.requestJsonAndCheck("PUT", ...)`, which raises `GithubException`
  (with `status` and `data`) for status >= 400. No `repo.get_pull` call. Precedent for
  `repo.requester.requestJsonAndCheck`: `caching/_pr_fetch.py`, `_security_probes.py`.
- **New result type `UpdateBranchResult`** (TypedDict in `pr_types.py`), exported from
  `mcp_workspace.github_operations` next to `MergeResult`:
  - `outcome: Literal["accepted", "refused", "error"]`
  - `message: str`
  - `status: int | None`
- **Outcome mapping** (same style as `merge_pull_request`, without the 405 re-fetch):

  | Condition | Result |
  |-----------|--------|
  | request does not raise | `accepted`, `status=202`, GitHub's 202 `message` or a fixed fallback |
  | `GithubException` 401 / 403 / 429 | re-raised (auth, permission, rate limit) |
  | `GithubException` 409 / 422 | `refused`, `"Update refused (<status>): <text>"` |
  | other `GithubException` (404, 5xx, ...) | `error`, `status=e.status` |
  | invalid PR number, no repository, network / other exception | `error` via `_failed_update_result()` |

  `<text>` is `e.data["message"]` when `e.data` is a dict containing it, else `str(e.data)`.
  429 joins the re-raise tuple so rate limits reach the caller as raw exceptions, as the
  issue requires (403 rate limits are already covered by the 403 entry).
- **Same infrastructure as `merge_pull_request`:** `@log_function_call`,
  `@_handle_github_errors(default_return=_failed_update_result)`, `_validate_pr_number`,
  `_get_repository`. `_failed_update_result()` is a factory like `_failed_merge_result()`.
- **No change to existing source behaviour.** `merge_pull_request` and the import contracts
  are untouched; `github` is still imported only inside `mcp_workspace.github_operations`.

## Files

| File | Change |
|------|--------|
| `src/mcp_workspace/github_operations/pr_types.py` | modify — add `UpdateBranchResult` |
| `src/mcp_workspace/github_operations/__init__.py` | modify — import + `__all__` entry |
| `src/mcp_workspace/github_operations/pr_merge_mixin.py` | modify — `_failed_update_result()`, `update_branch()`, docstrings |
| `tests/github_operations/test_pr_merge_mixin.py` | modify — `merge_env` fixture to module level, new `TestUpdateBranch` |
| `tests/github_operations/test_package_exports.py` | modify — extend the existing `MergeResult` export test |
| `docs/release-notes.md` | modify — "Next minor release" entry |
| `vulture_whitelist.py` | modify only if vulture flags an `UpdateBranchResult` field |

No new files or folders besides `pr_info/steps/`.

## Steps

1. `step_1.md` — `UpdateBranchResult`, `update_branch`, tests, export, release note (one commit).

## Out of scope

Rebase updates (GraphQL), waiting for the asynchronous merge, re-fetching the PR after
`refused`, any MCP tool exposing the method.
