# Summary — `git_branch(update=True)` fetches and fast-forwards the branch (#441)

## Goal

`git_branch(name, create=False, base=None, update=False)`. With `update=True`:
"put me on this branch, up to date with origin" in one call, e.g.
`git_branch("main", update=True)` after a merge. Fast-forward only: never pushes,
forces, rebases or creates a merge commit. `update=False` keeps today's behaviour.

## Flow with `update=True`

```
_git_branch(project_dir, name, create, base, update)
  1. existing guards (base needs create, guard_name name/base, guard_operation)  — no network before these
  2. fetch_origin_pruned(project_dir)            failure → "Error: ..."  (nothing changed)
  3. create=True  → existing create path, no fast-forward
  4. neither refs/heads/<name> nor refs/remotes/origin/<name> → "Error: branch ... after fetching origin"
     was_current = get_current_branch_name() == name
     switch_branch(name)                         failure → "Error: ..." as today
  5. fast_forward_current_branch(project_dir)    → rendered as "<Switched to|Already on> <name>; <update part>"
```

## Output lines (one per case)

`<prefix>` is `Switched to` or `Already on` (only with `update=True`; with
`update=False` the line stays `Switched to <name>`).

| Case | Line |
|------|------|
| origin ahead, fast-forwarded | `<prefix> <name>; updated <old7>..<new7> (<n> commit[s])` |
| nothing new either side | `<prefix> <name>; already up to date` |
| only local commits | `<prefix> <name>; already up to date (<n> local commit[s] not on origin)` |
| no `origin/<name>` | `<prefix> <name>; no origin/<name>, not updated` |
| diverged | `Error: <prefix lower> <name>, but not updated: diverged (<n> local, <m> on origin)` |
| git refused the merge (local changes in the way) | `Error: <prefix lower> <name>, but not updated: fast-forward refused` + `\n<git stderr>` |
| unexpected library error | `Error: <prefix lower> <name>, but not updated: <error>` (+ stderr) |
| name on neither side after the fetch | `Error: branch '<name>' not found locally or as origin/<name> after fetching origin` |
| fetch failed / no origin remote / switch failed | `Error: <reason>` (via `failure()`) |

## Architectural / design changes

- **New library function `fast_forward_current_branch(project_dir) -> FastForwardResult`**
  in `git_operations/branches.py`. Non-fetching. Works on the branch `HEAD` points to
  (so it can never fast-forward the wrong branch); detached HEAD → `status="error"`.
  Uses full refs only (`refs/heads/<b>`, `refs/remotes/origin/<b>`), counts with
  `rev-list --left-right --count` before merging (because `merge --ff-only` says
  "Already up to date" when only the local side has commits), then
  `merge --ff-only --no-autostash` (`--no-autostash` defeats a user's
  `merge.autoStash`, which would otherwise turn git's refusal into a conflicted tree
  plus a stash entry). The configured upstream `@{u}` is ignored.
- **New TypedDict `FastForwardResult(GitResult)`** in `git_operations/core.py`, next to
  the other result types: `status`, `old_sha`, `new_sha`, `local_only`, `origin_only`.
  `success` is True only for `updated` / `up_to_date`; `diverged`, `blocked`,
  `no_origin_branch` have `error` None (normal-but-not-done, as `GitResult` documents).
  Exported from `git_operations/__init__.py` (import + `__all__`) like the other result
  TypedDicts (`RemoteBranchesResult`, `CommitResult`).
- **New fetch helper `fetch_origin_pruned(path) -> GitOutput`** plus constant
  `PRUNE_FETCH_ARGS` in `git_operations/origin_fetch.py`: `FETCH_ARGS` with `--prune`
  instead of `--no-prune` (a branch deleted on GitHub leaves no stale
  `origin/<name>`), one `run_git_timed` attempt, default timeout (120 s). Not
  `fetch_remote` (no timeout, #219), not `fetch_origin` (silently skips without origin).
  No origin pre-check: git's own failure is the error.
- **Tool layer**: `git_write.git_branch` gains `update`; `_git_write_helpers._git_branch`
  orchestrates and renders with one prefix variable and one error format string.
  Still under `ctx.git_write_lock`, via `run_tool`, `read_only=False`. A concurrent
  fetch from the `git` read tool failing on a ref lock surfaces as `Error:` (run_git_timed
  never raises).
- **`switch_branch` hint text**: "run git fetch first" → points to `git_branch(update=True)`.
  Only `update=False` callers see it; `update=True` checks the refs after its fetch and
  returns its own not-found line.
- `merge --no-autostash` needs git ≥ 2.27 (documented in the release notes, no probe).

## Files

Created:
- `pr_info/steps/summary.md`, `pr_info/steps/step_1.md` … `step_4.md` (this plan)
- `tests/toolset/test_git_branch_update.py` — real-clone tests for every update case

Modified:
- `src/mcp_workspace/git_operations/origin_fetch.py` — `PRUNE_FETCH_ARGS`, `fetch_origin_pruned`
- `src/mcp_workspace/git_operations/core.py` — `FastForwardResult`
- `src/mcp_workspace/git_operations/__init__.py` — export `FastForwardResult`
- `src/mcp_workspace/git_operations/branches.py` — `fast_forward_current_branch`; `switch_branch` hint text
- `src/mcp_workspace/toolset/git_write.py` — `update` parameter, docstring
- `src/mcp_workspace/toolset/_git_write_helpers.py` — orchestration + rendering
- `tests/git_operations/test_origin_fetch.py` — prune-fetch args test
- `tests/git_operations/test_branch_writes.py` — fast-forward tests; hint assertion
- `tests/toolset/test_git_branch.py` — unit tests (ordering, fetch failure, create+update); hint assertion
- `tests/toolset/tool_schemas/git_branch.json` — new `update` property
- `README.md`, `SECURITY.md`, `docs/LIBRARY_USE.md`, `docs/ARCHITECTURE.md`,
  `.claude/CLAUDE.md`, `tests/LLM_Test.md`, `docs/release-notes.md`

## Steps

1. `fetch_origin_pruned` (library, origin_fetch.py)
2. `FastForwardResult` + `fast_forward_current_branch` (library, core.py + branches.py)
3. `git_branch(update=True)` tool wiring, rendering, hint text, schema snapshot, tests
4. Documentation

## Out of scope

Rebasing and conflicts (stay with Bash `/rebase`); updating a branch without checking
it out; switching mcp_coder callers (`/epic_run`) to the new parameter.
