# Step 1 — `fetch_origin_pruned`: fetch origin with `--prune`

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`)
only. TDD: write the test first, then the code. Run pylint, pytest
(`extra_args=["-n", "auto"]`) and mypy; all must pass. Run `run_format_code`, then
make exactly one commit for this step.

## WHERE

- `src/mcp_workspace/git_operations/origin_fetch.py`
- `tests/git_operations/test_origin_fetch.py`

## WHAT

```python
PRUNE_FETCH_ARGS: tuple[str, ...]   # FETCH_ARGS with "--no-prune" replaced by "--prune"

def fetch_origin_pruned(path: Path) -> GitOutput:
    """Fetch ``origin`` in ``path`` once, pruning deleted remote branches.

    Updates only remote-tracking refs and tags. No origin check of its own:
    a missing ``origin`` remote is git's own failure. Default network timeout.
    """
```

## HOW

- Derive the constant from `FETCH_ARGS` so the `-c maintenance.auto=false`,
  `-c gc.auto=0`, `--quiet`, `--no-recurse-submodules` options stay in sync:
  `PRUNE_FETCH_ARGS = tuple("--prune" if a == "--no-prune" else a for a in FETCH_ARGS)`.
- Call `run_git_timed(path, *PRUNE_FETCH_ARGS)` without a `timeout` argument
  (default `GIT_NETWORK_TIMEOUT`). One attempt, no retry.
- `GitOutput` is already imported from `._subprocess_git`.
- Do not change `FETCH_ARGS` or `fetch_origin`.
- Update the module docstring (today: "Fetch a reference project's ``origin``, retrying
  once.") to cover both helpers: `fetch_origin` fetches a reference project's `origin`
  and retries once; `fetch_origin_pruned` fetches the workspace's `origin` with
  `--prune` in one attempt. Keep the note that only remote-tracking refs are updated
  and that maintenance and auto-gc are off.

## ALGORITHM

```
return run_git_timed(path, *PRUNE_FETCH_ARGS)
```

## DATA

Returns `GitOutput` (`success`, `error`, `returncode`, `stderr`, `stdout`); never raises
for git failures. A timeout is `success=False`, `returncode=None`,
`error="git fetch timed out after 120 s"`.

## Tests (write first)

In `tests/git_operations/test_origin_fetch.py`, patching `_RUN_TARGET`:

- `PRUNE_FETCH_ARGS` equals `FETCH_ARGS` with only `--no-prune` swapped for `--prune`
  (contains `--prune`, not `--no-prune`, ends with `origin`).
- `fetch_origin_pruned(path)` calls `run_git_timed` exactly once with
  `(path, *PRUNE_FETCH_ARGS)` and no `timeout` keyword, and returns its result unchanged
  (also for a failed result: no retry).

Real prune behaviour is covered by the tool's integration tests in step 3.
