# Step 1 — Transient push retry with an `attempts` keyword

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_1.md`), then implement this step only.
> TDD: update and add the tests in `tests/git_operations/test_push_retry.py` first, then change `_push_retry.py`, `remotes.py` and `branches.py` until they pass.
> Follow the issue's decisions exactly as restated here. Don't edit functions outside the ones named below, and don't edit `pr_info/TASK_TRACKER.md`.
> Run `run_format_code`, `check_file_size(max_lines=750)`, pylint, mypy, ruff, pytest (`-n auto`) and the serial performance run (`markers=["performance"], extra_args=["-n", "0"]`). All must pass. Produce exactly one commit.

## WHERE

- `src/mcp_workspace/git_operations/_push_retry.py`
- `src/mcp_workspace/git_operations/remotes.py`: `git_push`, `push_branch`, `push_current_branch`, and the import line
- `src/mcp_workspace/git_operations/branches.py`: import, `delete_branch` call and docstring Note
- `tests/git_operations/test_push_retry.py`

## WHAT

### `_push_retry.py`

```python
_RETRY_WAITS: tuple[float, ...] = (5.0, 15.0, 30.0, 60.0)

_TRANSIENT = re.compile(
    r"\[remote rejected\] .*\((?:Internal Server Error|failed)\)"
    r"|The requested URL returned error: 50[0234]\b"
    r"|RPC failed; HTTP 50[0234]\b"
)

def _match_transient(stderr: str | None) -> str | None: ...   # renamed _match_500, same code, new docstring

def check_attempts(attempts: int) -> None:
    """Reject an attempt count below 1.

    Raises:
        ValueError: If ``attempts`` is below 1.
    """

def retry_push(fn: Callable[..., T], *args: Any, attempts: int = 2) -> T: ...
```

- `_match_transient` docstring: "Find the stderr line that shows a transient push failure." Keep the note on the unanchored per-line search and the `Returns:` entry.
- `retry_push` docstring: replace every "HTTP 500" with a transient failure (a transient rejection or HTTP 500/502/503/504):
  - Summary: e.g. "Call a push function, retrying it on a transient GitHub failure."
  - `Returns:` "Whatever ``fn`` returns on the first attempt without a transient failure, or on the last attempt."
  - Keep the `Raises: GitCommandError` entry, reworded to "Re-raised at once unless it shows a transient failure; from the last attempt, raised as is."
  - Add an `Args:` section documenting `fn` (the push callable), `*args` (positional arguments passed to `fn` on every attempt) and `attempts` (the total number of calls; a value below 1 raises `ValueError`). All three are required: ruff D417 rejects an `Args:` section that omits a parameter. Don't add `ValueError` under `Raises:` (DOC502).
- Module docstring:
  - Cover the transient failures: HTTP 500/502/503/504 and a bare `(failed)` rejection.
  - Keep the never-retried list.
  - Say a push gets `attempts` tries (default 2), and give the wait table: 5, 15, 30, then 60 s for each further retry.
  - Keep the reason for the WARNING.

### `remotes.py`

```python
def git_push(project_dir: Path, force_with_lease: bool = False, *, attempts: int = 2) -> dict[str, Any]
def push_branch(branch_name: str, project_dir: Path, set_upstream: bool = True, *, attempts: int = 2) -> bool
def push_current_branch(project_dir: Path, force: bool = False, *, attempts: int = 2) -> GitResult
```

- Import: `from ._push_retry import check_attempts, retry_push`.
- In each of the three functions:
  - Make `check_attempts(attempts)` the first statement after the docstring, before `logger.debug`, `is_git_repository` and any other early return.
  - Pass `attempts=attempts` to every `retry_push` call.
- Docstrings in all three:
  - Replace "A push that GitHub answers with HTTP 500 is retried (3 attempts)." with a sentence saying a push that fails with a transient GitHub error is retried.
  - Add a one-line `Args:` entry, e.g. `attempts: Push attempts, at least 1 (ValueError otherwise)`. Don't add a `Raises:` section (DOC502).
- `attempts` stays keyword-only: `tests/toolset/test_git_push*.py` assert `push_current_branch.assert_called_once_with(tmp_path, False/True)`.

### `branches.py`

- `from ._push_retry import retry_push`. The call becomes `retry_push(repo.git.push, "origin", "--delete", branch_name)`, with no `attempts`, so the default applies.
- Change the Note "A remote delete that GitHub answers with HTTP 500 is retried" to "A remote delete that fails with a transient GitHub error is retried".

## HOW — line budget in `remotes.py`

`remotes.py` is at 747 lines. The CI limit is 750 and the file is not allowlisted. Make room inside the three push functions only:

1. `git_push`: build the lease flag once and make one `retry_push` call and one success debug log. For example, `lease = ["--force-with-lease"] if force_with_lease else []`, then `retry_push(repo.git.push, *lease, "origin", current_branch, attempts=attempts)`. Keep the force wording through a format argument, e.g. `" with lease" if force_with_lease else ""`.
2. `push_branch`: the same pattern for `--set-upstream`. Delete the comments `# Validate branch name`, `# Check if branch exists locally` and `# Check if origin remote exists`.
3. `push_current_branch`: build a local args tuple, e.g. `args = ("push", *flags, "origin", refspec)`, then `retry_push(run_git_timed, project_dir, *args, attempts=attempts)`.

Run `run_format_code`, then `check_file_size(max_lines=750)`. If the file is over 750 lines, apply these in order and re-check after each, still inside the push functions only:

- shorten `git_push`'s success debug log to one line;
- drop `logger.debug("Current branch: %s", …)` and its blank line;
- drop the blank line before `return True` in `push_branch`.

Don't move or edit unrelated functions, and don't add an allowlist entry. If `remotes.py` is still over 750 lines after all of these, write one line to `pr_info/.blocked.txt` and stop.

The exact call arguments must stay as they are: `("origin", b)`, `("--force-with-lease", "origin", b)`, `("--set-upstream", "origin", b)`, `(project_dir, "push", "-u", [lease flags], "origin", refspec)`, and `("origin", "--delete", b)`.

## ALGORITHM — `retry_push`

```
check_attempts(attempts)
for i in range(attempts - 1):
    wait = _RETRY_WAITS[min(i, len(_RETRY_WAITS) - 1)]
    call fn(*args): GitCommandError -> line = _match_transient(e.stderr), re-raise if None;
                    dict with success False -> line = _match_transient(result["stderr"]); else return result
    logger.warning("transient push failure (attempt %d of %d), retrying in %g s: %s",
                   i + 1, attempts, wait, scrub_credentials(line)); time.sleep(wait)
return fn(*args)        # last attempt outside the loop: its result or exception reaches the caller unchanged
```

## DATA

- `retry_push` returns whatever `fn` returns: `None` or a string from GitPython, or a `GitOutput` dict from `run_git_timed`.
- `check_attempts` returns `None` or raises `ValueError`.
- The push functions' return types and `error` texts are unchanged.

## Tests (`tests/git_operations/test_push_retry.py`) — write first

All tests patch `f"{MODULE}.time.sleep"` and never sleep for real. Keep everything in this file. If `check_file_size(max_lines=750)` flags it, move only the new tests into `tests/git_operations/test_push_retry_attempts.py`.

**Renames**
- Imports: `_match_transient, retry_push` (no test calls `check_attempts` directly; importing it would fail ruff F401).
- Classes: `TestMatch500` → `TestMatchTransient`, `TestRetry500GitPython` → `TestRetryPushGitPython`, `TestRetry500Dict` → `TestRetryPushDict`.
- Change docstrings that say "HTTP 500" to "transient". Update the module docstring too.

**Change to the default of 2 attempts** (2 side effects, the last one is `[1]`, `call_count == 2`, docstrings "two"):
- `TestRetryPushGitPython.test_500_every_attempt_raises_last_error`: sleeps `[5.0]`.
- `TestRetryPushDict.test_500_every_attempt_returns_last_result`
- `TestGitPushRetry.test_500_every_attempt`
- `TestPushBranchRetry.test_500_every_attempt`
- `TestDeleteBranchRetry.test_500_every_attempt_still_succeeds`
- `TestPushCurrentBranchRetry.test_500_every_attempt_returns_last_result`: two results, with the last stderr `f"{SUBPROCESS_REJECTED_500}\nattempt 2"`.
- `TestRetryLogging.test_one_warning_per_retry`: keep two failures then success, call `retry_push(fn, attempts=3)`, and keep the assertions "attempt 1 of 3"/"5 s" and "attempt 2 of 3"/"15 s".

**New: each transient shape is retried.** Add one parametrized test, e.g. in `TestRetryPushDict` or a new `TestTransientShapes` class.
- Shapes (10):
  - `" ! [remote rejected] b -> b (Internal Server Error)"`
  - `" ! [remote rejected] b -> b (failed)"`
  - `"fatal: unable to access 'https://github.com/o/r.git/': The requested URL returned error: {c}"` for c in 500, 502, 503, 504
  - `"error: RPC failed; HTTP {c} curl 22"` for c in 500, 502, 503, 504
- Second axis, the mode:
  - `gitpython`: `MagicMock(side_effect=[_git_error(s), "ok"])`. This is the decorated stderr.
  - `dict`: `MagicMock(side_effect=[_failed(s), _ok()])`. This is the plain stderr.
- Assert the success value is returned and `fn.call_count == 2`.

**New: never-retried strings.** Extend `TestNoRetry.test_git_error_raised_once`'s parametrize list (ids in parentheses):
- `" ! [remote rejected] b -> b (pre-receive hook declined)"` (`hook-declined`)
- `" ! [remote rejected] b -> b (protected branch hook declined)"` (`protected-branch`)
- `" ! [rejected]        b -> b (fetch first)"` (`fetch-first`)
- `" ! [remote rejected] b -> b (failed to lock)"` (`failed-to-lock`)
- `" ! [remote rejected] b -> b (failed to update ref)"` (`failed-to-update-ref`)

Existing cases stay: non-fast-forward, stale lease, auth failure, the timeout test, the `OSError` test.

**New: schedule.** One parametrized test over `(kwargs, sleeps)`:
- `({}, [5.0])`
- `({"attempts": 1}, [])`
- `({"attempts": 4}, [5.0, 15.0, 30.0])`
- `({"attempts": 6}, [5.0, 15.0, 30.0, 60.0, 60.0])`

Use `fn = MagicMock(return_value=_failed(FATAL_500))`. Assert:
- `retry_push(fn, **kwargs)` returns that result;
- `fn.call_count == len(sleeps) + 1`;
- the recorded sleep values `== sleeps`;
- `fn` was never called with keyword arguments.

**New: `attempts=0`.**
- `retry_push(fn, attempts=0)` raises `ValueError`, and `fn` is not called.
- Add one test parametrized over the three push functions: `git_push(Path("repo"), attempts=0)`, `push_branch("feature", Path("repo"), attempts=0)` and `push_current_branch(Path("repo"), attempts=0)`.
  - Patch `f"{REMOTES}.is_git_repository"` with `return_value=False`. If the check doesn't run first, the function returns early instead of raising, and the test fails.
  - Also patch `safe_repo_context` to yield a repo mock and `f"{REMOTES}.run_git_timed"` with a `MagicMock`.
  - Assert `pytest.raises(ValueError)`, `repo.git.push.assert_not_called()` and `run.assert_not_called()`.

**New: `attempts` reaches the helper and never reaches git.** One test per push class, `attempts=3`, three transient failures:
- `TestGitPushRetry`: `_run_with_repo(REMOTES, repo, git_push, Path("repo"), attempts=3)`, then `repo.git.push.call_args_list == [call("origin", "b")] * 3`.
- `TestPushBranchRetry`: give `_push` a `**kwargs: Any` that it forwards to `push_branch`, then `call_args_list == [call("--set-upstream", "origin", "feature")] * 3`.
- `TestPushCurrentBranchRetry`: give `_push_current` a `**kwargs: Any` that it forwards to `push_current_branch`, then `run.call_args_list == [call(project_dir, "push", "-u", "origin", REFSPEC)] * 3`.

The exact-args equality proves that no `attempts` keyword reaches `repo.git.push` or `run_git_timed`.

## Done when

- The tests above pass, and the existing tests in `tests/toolset/` still pass unchanged.
- `check_file_size(max_lines=750)` passes with no new allowlist entry.
- pylint, mypy, ruff and pytest (parallel, plus the serial performance run) pass.
- One commit made with `git_commit(paths=[...])` after `run_format_code`. Example message: `feat(git_operations): retry transient push failures, add attempts keyword (#448)`.
