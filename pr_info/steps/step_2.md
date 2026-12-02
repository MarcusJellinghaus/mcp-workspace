# Step 2 — `fast_forward_current_branch`: non-fetching fast-forward to `origin/<branch>`

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_2.md`)
only. TDD: write the tests first, then the code. Run pylint, pytest
(`extra_args=["-n", "auto"]`) and mypy; all must pass. Run `run_format_code`, then
make exactly one commit for this step.

## WHERE

- `src/mcp_workspace/git_operations/core.py` — `FastForwardResult`
- `src/mcp_workspace/git_operations/__init__.py` — export `FastForwardResult`
- `src/mcp_workspace/git_operations/branches.py` — `fast_forward_current_branch`
- `tests/git_operations/test_branch_writes.py`

## WHAT

```python
# core.py, after RemoteBranchesResult
class FastForwardResult(GitResult):
    """Result of fast-forwarding the current branch to ``origin/<branch>``.

    ``success`` is True only for ``updated`` and ``up_to_date``. ``diverged``,
    ``blocked`` and ``no_origin_branch`` have ``error`` None; ``blocked`` carries
    git's refusal in ``stderr``. SHAs are full; counts are 0 when not computed.
    """

    status: Literal[
        "updated", "up_to_date", "diverged", "blocked", "no_origin_branch", "error"
    ]
    old_sha: str | None      # branch tip before; None only for "error"
    new_sha: str | None      # tip after "updated", else same as old_sha (None for "error")
    local_only: int          # commits on the branch not on origin/<branch>
    origin_only: int         # commits on origin/<branch> not on the branch


# branches.py
def fast_forward_current_branch(project_dir: Path) -> FastForwardResult:
    """Fast-forward the checked-out branch to ``refs/remotes/origin/<branch>``.

    Never fetches, pushes, rebases or creates a merge commit. Uses the same-name
    remote-tracking ref, not the configured upstream; full refs only, so a tag of
    the same name is never picked up.
    """
```

## HOW

- Import `FastForwardResult` from `.core` in `branches.py` (`Literal` is already used in
  `core.py`).
- In `git_operations/__init__.py`, add `FastForwardResult` to the `from
  mcp_workspace.git_operations.core import (...)` block and to `__all__`, in
  alphabetical order, as `RemoteBranchesResult` and `CommitResult` are exported.
- Reuse `_ref_exists`, `run_git_raw`, `GIT_NONINTERACTIVE_ENV`, `safe_repo_context`,
  `_not_a_repository` patterns already in `branches.py`; catch
  `(InvalidGitRepositoryError, NoSuchPathError)` like the other GitResult functions and
  return a `status="error"` result.
- A small private builder `_ff_result(status, ...) -> FastForwardResult` keeps the
  return statements short; `success = status in ("updated", "up_to_date")`.
- `--no-autostash` on `merge` (git ≥ 2.27): a user's `merge.autoStash=true` must not
  turn git's "would be overwritten" refusal into a conflicted tree plus a stash entry.

## ALGORITHM

```
head = symbolic-ref -q HEAD;  not "refs/heads/..." → status "error", "HEAD is detached; check out a branch first"
remote = "refs/remotes/origin/" + head.removeprefix("refs/heads/");  old = rev-parse --verify head
if not _ref_exists(remote): return no_origin_branch(old)
local_only, origin_only = rev-list --left-right --count f"{head}...{remote}"
if origin_only == 0: return up_to_date(old, local_only)
if local_only > 0: return diverged(old, local_only, origin_only)
merge --ff-only --no-autostash remote → rc != 0: blocked(old, stderr) else updated(old, rev-parse head, origin_only)
```

Any other non-zero git exit (symbolic-ref aside, e.g. `rev-list`) → `status="error"`
with `error="git <cmd> failed (exit <rc>)"` and git's stderr.

## DATA

`FastForwardResult` as above. Examples:
- updated: `success=True, status="updated", old_sha=A, new_sha=B, local_only=0, origin_only=2`
- up to date with local commits: `success=True, status="up_to_date", old_sha=new_sha=A, local_only=1, origin_only=0`
- diverged: `success=False, error=None, status="diverged", local_only=1, origin_only=1`
- blocked: `success=False, error=None, status="blocked", stderr="error: Your local changes ... would be overwritten ..."`

## Tests (write first)

In `tests/git_operations/test_branch_writes.py` (where the other `branches.py` write
functions are tested), new class `TestFastForwardCurrentBranch`
(`@pytest.mark.git_integration`, `origin_clone` + `make_clone`). A manual
`git fetch origin` in `origin_clone` is fine here — the library never fetches:

- `test_updated`: a second clone (`make_clone("other")`) commits and pushes to `main`;
  `origin_clone` runs `git fetch origin`; result is `updated`, `old_sha` is the old
  HEAD, `new_sha` equals `refs/remotes/origin/main`, `origin_only == 1`, HEAD moved.
- `test_outcome`, one test parametrized over a setup id and the expected
  `(status, success, local_only, origin_only)`; every case asserts those fields and
  `error is None`. Cases other than `tag_not_used` also assert HEAD unchanged and
  `new_sha == old_sha`:
  - `up_to_date_local_only`: one local commit on `main`, nothing new on origin →
    `("up_to_date", True, 1, 0)`.
  - `diverged`: one local commit, second clone pushes one commit, fetch →
    `("diverged", False, 1, 1)`.
  - `blocked`: second clone pushes a change to `README.md`, fetch, `README.md` dirty in
    `origin_clone` → `("blocked", False, 0, 1)`; `stderr` non-empty, file content unchanged.
  - `no_origin_branch`: `git checkout -b local-only` → `("no_origin_branch", False, 0, 0)`.
  - `tag_not_used`: second clone pushes one commit, fetch, then tag `origin/main` at the
    old HEAD in `origin_clone` → `("updated", True, 0, 1)`; `new_sha` equals
    `refs/remotes/origin/main` (full refs: the tag is not picked up).
- `test_detached_head`: `git checkout --detach`; result `success False`,
  `status "error"`, error mentions detached; HEAD unchanged.
- `test_non_repository(tmp_path)`: `status "error"`, "Not a git repository" in error.
