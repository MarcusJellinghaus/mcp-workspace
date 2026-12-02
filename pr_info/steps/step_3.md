# Step 3 — `git_branch(update=True)`: tool wiring, rendering, tests

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_3.md`)
only. Steps 1 and 2 are done (`fetch_origin_pruned`, `fast_forward_current_branch`).
TDD: write the tests first, then the code. Run pylint, pytest
(`extra_args=["-n", "auto"]`) and mypy; all must pass. Run `run_format_code`, then
make exactly one commit for this step.

## WHERE

- `src/mcp_workspace/toolset/git_write.py` — `update` parameter, docstring
- `src/mcp_workspace/toolset/_git_write_helpers.py` — orchestration + rendering
- `src/mcp_workspace/git_operations/branches.py` — `switch_branch` hint text only
- `tests/toolset/tool_schemas/git_branch.json` — snapshot
- `tests/toolset/test_git_branch.py` — unit tests; `test_switch_typo` assertion
- `tests/toolset/test_git_branch_update.py` — **new**, real-clone tests
- `tests/git_operations/test_branch_writes.py` — `test_unknown_branch` assertion

## WHAT

```python
# git_write.py — new parameter after base
update: Annotated[
    bool,
    Field(description=(
        "Fetch origin (with --prune) first. Without create: switch, then "
        "fast-forward the branch to origin/<name>; never merges, rebases or "
        "forces. With create: only fetches, then creates as usual."
    )),
] = False
# ... helpers.do_git_branch(ctx, name, create, base, update)

# _git_write_helpers.py
def do_git_branch(ctx, name: str, create: bool, base: str | None, update: bool = False) -> str
def _git_branch(project_dir: Path, name: str, create: bool, base: str | None, update: bool) -> str
def _render_update(name: str, was_current: bool, ff: FastForwardResult) -> str
```

Docstring of the tool: drop "Never fetches: a branch that exists only on GitHub needs a
`git fetch` first"; describe `update=True` in two sentences; extend Returns with
`"<Switched to|Already on> <name>; <update result>"` and
`"Error: <switched to|already on> <name>, but not updated: <reason>"`.

Docstring of `do_git_branch` in `_git_write_helpers.py`: Args gains
`update: Fetch origin with --prune first; without create, then fast-forward the
branch to origin/<name>.` Returns adds `<Switched to|Already on> <name>; <update
result>` (with `update=True`) and `Error: <switched to|already on> <name>, but not
updated: <reason>` to the existing forms.

## HOW

- Imports in `_git_write_helpers.py`: `fast_forward_current_branch` from
  `git_operations.branches`, `fetch_origin_pruned` from `git_operations.origin_fetch`,
  `FastForwardResult` from `git_operations.core`. `get_current_branch_name` is
  already imported.
- `git_write.py` still holds `ctx.git_write_lock` and calls via `asyncio.to_thread`;
  `do_git_branch` still wraps the body in `run_tool`.
- `switch_branch` not-found message becomes
  `f"Branch '{name}' not found locally or as origin/{name}; git_branch(update=True) fetches first"`.
  That hint only reaches `update=False` callers: with `update=True`, `_git_branch` checks
  after the fetch that `refs/heads/<name>` or `refs/remotes/origin/<name>` resolves
  (`resolve_commit`, already imported) and otherwise returns
  `f"Error: branch '{name}' not found locally or as origin/{name} after fetching origin"`
  without calling `switch_branch`.

## ALGORITHM

```
# _git_branch: existing guards unchanged, then
if update and not (fetched := fetch_origin_pruned(project_dir))["success"]: return failure(fetched)
if create: <existing create path, unchanged>          # no fast-forward
if update and not (resolve_commit(refs/heads/<name>) or resolve_commit(refs/remotes/origin/<name>)):
    return f"Error: branch '{name}' not found locally or as origin/{name} after fetching origin"
was_current = update and get_current_branch_name(project_dir) == name
result = switch_branch(project_dir, name);  not success → failure(result)
return _render_update(name, was_current, fast_forward_current_branch(project_dir)) if update else f"Switched to {name}"
```

```
# _render_update
prefix = "Already on" if was_current else "Switched to"
updated → f"updated {short(old)}..{short(new)} ({n} commit{'s'*(n!=1)})"; up_to_date → "already up to date" + (f" ({n} local commit[s] not on origin)" if n else "")
no_origin_branch → f"no origin/{name}, not updated";   success-like → f"{prefix} {name}; {part}"
reason: diverged → f"diverged ({l} local, {o} on origin)"; blocked → "fast-forward refused"; error → ff["error"]
return scrub_credentials(f"Error: {prefix.lower()} {name}, but not updated: {reason}" + (f"\n{stderr}" if stderr else ""))
```

## DATA

Returns one string per case, exactly as in the table in `summary.md`. `update=False`
returns exactly what it returns today (`Switched to <name>`, `Created ...`, `Error: ...`).

## Schema snapshot

`tests/toolset/tool_schemas/git_branch.json`: add, in alphabetical order after `name`:

```json
"update": {
  "default": false,
  "type": "boolean"
}
```

## Tests (write first)

### Unit — `tests/toolset/test_git_branch.py` (library patched)

Extend the `lib` fixture defaults with `fetch_origin_pruned` (successful `GitOutput`,
`stdout=""`), `get_current_branch_name` (`"main"`) and `fast_forward_current_branch`
(an `up_to_date` result). Extend `_no_mutation` or add a helper asserting
`fetch_origin_pruned` was not called. New tests:

- guards come before any network: `base` without `create`, invalid name, and an
  operation in progress, each with `update=True` → same error as today, fetch not called.
- fetch failure → `failure()` text (e.g. `Error: git fetch failed (exit 128)\nfatal: ...`);
  no switch, no create, no fast-forward.
- `create=True, update=True` → fetch called once, `create_and_switch_branch` called,
  `fast_forward_current_branch` not called; result `Created feature from HEAD (<sha7>)`.
- `update=False` (existing `test_switch`) → fetch and fast-forward not called.
- `update=True`, `resolve_commit` returning None → `Error: branch 'feature' not found
  locally or as origin/feature after fetching origin`; fetch called, `switch_branch` and
  the fast-forward not called.
- `status="error"` from the fast-forward → `Error: switched to feature, but not updated: <error>`
  (the only line the integration tests cannot reach).
- `test_switch_typo` (integration class): assert `"update=True"` in the result instead of
  `"run git fetch first"`.

### Integration — new `tests/toolset/test_git_branch_update.py`

`@pytest.mark.git_integration`; reuse the `_git_branch(project_dir, **kwargs)` calling
pattern from `test_git_branch.py`. Helper `_push_commit(clone, branch, path, content)`:
in a second clone (`make_clone("other")`), check out `branch`, write `path`, commit,
push `refs/heads/<branch>:refs/heads/<branch>`; return the new SHA. No manual
`git fetch` in `origin_clone` in any test. Assert the exact line for each case, plus the
repository state.

Local tracking branches (cases 3 and 10): create the branch in `origin_clone`
(`git checkout -b <branch>`, one commit for `feature`), `git push -u origin <branch>`,
`git checkout main`; only then call `make_clone("other")`, which clones the branch.
The second clone then pushes to it (case 3) or runs `git push origin --delete gone`
(case 10). The `-u` push sets `refs/remotes/origin/<branch>` in `origin_clone` without a
fetch.

1. branch only on origin → `Switched to remote-only; already up to date`; tracks `origin/remote-only`.
2. already on `main`, origin 1 ahead → `Already on main; updated <old7>..<new7> (1 commit)`; HEAD == pushed SHA.
3. switch to `feature` (local, tracking, origin 2 ahead) from `main` → `Switched to feature; updated ... (2 commits)`.
4. nothing new → `Already on main; already up to date`.
5. one local commit only → `Already on main; already up to date (1 local commit not on origin)`; HEAD unchanged.
6. diverged → `Error: already on main, but not updated: diverged (1 local, 1 on origin)`; HEAD unchanged.
7. dirty `README.md`, origin changes `README.md` → starts with `Error: already on main, but not updated: fast-forward refused`; HEAD and file content unchanged.
8. dirty `README.md`, origin changes `other.txt` → `Already on main; updated ...`; `README.md` still dirty.
9. same as 7 with `merge.autoStash=true` in the clone's config → same refusal; `git stash list` empty; no conflict markers in `README.md`.
10. branch deleted on origin (`gone` pushed, local tracking branch created, second clone `push origin --delete gone`), switch from `main` → `Switched to gone; no origin/gone, not updated`; `refs/remotes/origin/gone` no longer exists.
11. local tag `origin/main` at the old HEAD, origin 1 ahead → still `updated` to the pushed SHA (full refs; a tag is not picked up).
12. dirty file blocks the switch → `Error: ...` from checkout; still on `main`.
13. name on neither side (`no-such-branch`) → exactly `Error: branch 'no-such-branch' not found locally or as origin/no-such-branch after fetching origin` (no `update=True` hint); still on `main`, no branch created.
14. no `origin` remote (`git remote remove origin`) → starts with `Error: git fetch`; branch unchanged.
15. `create=True, update=True, base="origin/main"`, origin 1 ahead → `Created feature from origin/main (<pushed7>)`.
16. `create=True, update=True` for a name only just pushed to origin → `Error: origin/feature already exists; ...`.

If `tests/toolset/test_git_branch_update.py` exceeds the file size limit
(`check_file_size`), split cases 14–16 into `tests/toolset/test_git_branch_update_create.py`.
