# Step 5 — Trigger + temp-index route

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_5.md` only.
> Steps 1–4 are done (`_commit_failure`, `_run_commit`, `_base_tree`,
> `_change_check`, `parse_diff_raw_z`, `_chunk_paths(overhead=)`). TDD: write
> the tests first, then the code. Run `run_pylint_check`, `run_pytest_check`
> (`extra_args=["-n", "auto"]`) and `run_mypy_check`; all must pass. Run
> `run_format_code`. One commit for this step.

## WHERE

- `src/mcp_workspace/git_operations/commits.py` — all new git calls stay here
  (the mocked tests patch `mcp_workspace.git_operations.commits.run_git_raw`).
- `tests/git_operations/test_commit_paths.py` — mocked sequences.
- `tests/git_operations/test_commit_paths_mode.py` — **new**.

## WHAT

```python
_SUBMODULE_MODE = "160000"
_PARTIAL_COMMIT_STATE = (
    ("MERGE_HEAD", "cannot do a partial commit during a merge."),
    ("CHERRY_PICK_HEAD", "cannot do a partial commit during a cherry-pick."),
)

def _needs_temp_index(entries: list[DiffRawEntry]) -> bool: ...

def _commit_via_temp_index(
    repo: Repo,
    message: str,
    rel_paths: list[str],
    entries: list[DiffRawEntry],
    base: str,
    unborn: bool,
) -> CommitResult: ...
```

## HOW

`commit_paths`, after `_base_tree`:

```
rc, out, err = run_git_raw(repo, "diff", "--cached", "--raw", "-z", "--no-renames",
                           "--no-abbrev", "--ita-visible-in-index", "--", *rel_paths, literal_paths=True)
rc != 0 → _commit_failure(f"git diff failed: {err.strip()}", "commit_failed", rc, err)
entries = parse_diff_raw_z(out)
if _needs_temp_index(entries): return _commit_via_temp_index(repo, message.strip(), rel_paths, entries, base, unborn)
(--only route from step 2 unchanged)
```

Imports: `shutil`, `tempfile`, `DiffRawEntry`, `parse_diff_raw_z`, `_chunk_paths`.

Comment above `_commit_via_temp_index` (why it exists): `--only` rebuilds the
paths from HEAD + working tree, so an index-only mode is lost under
`core.fileMode=false`; the temp index starts from the staged entries instead.
Precedent: IntelliJ's case-only-rename handling
(https://blog.jetbrains.com/idea/2016/06/how-to-support-case-only-rename-in-git/).
Comment that the merge/cherry-pick guard exists because a plain commit from a
temp index, unlike `--only`, does not refuse a partial commit there.

Rewrite the `commit_paths` docstring: summary line "Commit exactly ``paths``";
describe both routes and the trigger; nothing-to-commit rule per route; the
ghost-path rule per route (`--only`: alone → `nothing_to_commit`, mixed with a
changed path → `commit_failed`; temp-index route: `add -u` fails →
`commit_failed`); merge/cherry-pick refusal on the temp-index route.

## ALGORITHM

`_needs_temp_index`:
```
for e in entries:
    if e.status in ("D", "U") or _SUBMODULE_MODE in (e.src_mode, e.dst_mode): continue
    if e.status in ("M", "T") and e.dst_mode != e.src_mode: return True
    if e.status == "A" and e.dst_mode != "100644": return True
return False
```

`_commit_via_temp_index`:
```
for name, msg in _PARTIAL_COMMIT_STATE: if (Path(repo.git_dir) / name).exists(): return _commit_failure(msg, "commit_failed")
tmpdir = tempfile.mkdtemp(); env = {"GIT_INDEX_FILE": str(Path(tmpdir) / "index")}
try:
    copies = [f"{e.dst_mode},{e.dst_sha},{e.path}" for e in entries if e.status in ("A", "M", "T")]
    calls = ([] if unborn else [("read_tree", "HEAD")])
          + [("update_index", "--add", *[a for c in chunk for a in ("--cacheinfo", c)]) for chunk in _chunk_paths(copies, overhead=len("--cacheinfo "))]
          + [("add", "-u", "--", *rel_paths)]
    for call in calls: rc, _, err = run_git_raw(repo, *call, env=env, literal_paths=True); rc != 0 → _commit_failure(f"git {call[0]} failed: {err.strip()}", "commit_failed", rc, err)
    rc, _, err = run_git_raw(repo, "diff_index", "--cached", "--quiet", base, env=env, literal_paths=True); failure := _change_check(rc, err) → return it
    result = _run_commit(repo, ["-m", message], env)
    if result["success"]: rc, _, err = run_git_raw(repo, "reset", "-q", "HEAD", "--", *rel_paths, literal_paths=True); rc != 0 → logger.warning(...)
    return result
finally: shutil.rmtree(tmpdir, ignore_errors=True)
```

The temp index file must not exist before the first git call (no `mkstemp`):
`update-index` / `add -u` reject a 0-byte index.

## DATA

`CommitResult` as before. A failed real-index reset still returns
`success=True` with the hash.

## Tests

### `tests/git_operations/test_commit_paths.py` — mocked sequences

Insert the trigger response `(0, b"", "")` after the rev-parse response in every
mocked test (order: status, rev-parse --verify, diff --cached --raw,
diff --quiet, commit).

### `tests/git_operations/test_commit_paths_mode.py` (new)

Module docstring; `@pytest.mark.git_integration` on the class. A fixture builds
on `git_repo_with_commit` (or `git_repo` for unborn) and sets
`core.fileMode=false`. Stage modes via GitPython only:
`repo.git.update_index("--chmod=+x", "--", p)`, `repo.git.add("--chmod=+x", "--", p)`.
Local helpers: `_head_mode(repo, path)` (`ls-tree HEAD -- path`),
`_head_files(repo)`, `_staged_files(repo)`, `_status(repo)` (porcelain -z).

Cases (each asserts `success`/`error_category`, HEAD mode/files, and what stays staged):
1. mode-only change alone → committed, HEAD `100755`, nothing staged.
2. mode + content change on the same path → both committed.
3. mode change + `y.txt` staged outside `paths` → `y.txt` still staged, not in HEAD.
4. mode change on `x.sh` + unstaged content change on `a.txt`, both in `paths` → both committed, `x.sh` `100755`.
5. nothing to commit, temp-index route: `core.fileMode=true` in this test, index-only `+x` (worktree reads 644) → `nothing_to_commit`, HEAD unchanged. (The `--only` half is `test_reverted_worktree_is_nothing_to_commit` from step 2.)
6. merge in progress: second branch changes `b.txt`; `git merge --no-commit --no-ff <branch>`; `+x` on `x.sh`; call `commit_paths` directly → `commit_failed`, `"cannot do a partial commit during a merge." in error`, HEAD unchanged, `MERGE_HEAD` exists.
7. cherry-pick in progress: conflicting `git cherry-pick` on `c.txt` (call with `with_exceptions=False` or `pytest.raises(GitCommandError)`); `+x` on `x.sh` → `commit_failed`, cherry-pick wording, HEAD unchanged, `CHERRY_PICK_HEAD` exists.
8. intent-to-add `a.txt` (`git add -N`) + `+x` on `x.sh` → both committed with content, no `??` left.
9. new file `repo.git.add("--chmod=+x", "--", "new.sh")` → HEAD `100755`, status clean for it; parametrize over born and unborn HEAD.
10. staged `-x` (`100755 → 100644`) on a tracked file → HEAD `100644`.
11. directory path: committed `tools/x.sh` gets `+x`; untracked `tools/new.sh`; call `_commit_given_paths(project_dir, msg, ["tools"])` from `mcp_workspace.toolset._git_write_helpers` → both in HEAD, `tools/new.sh` not `??` afterwards.
12. `commit_paths` with an untracked file under a given directory (plus a `+x` file there) → `validation_failed`.
13. non-ASCII path (e.g. `skript_ü_日本.sh`) with `+x` → committed `100755`.
14. `[x.sh (+x), ghost.txt]` → `commit_failed`, HEAD unchanged, `x.sh` still staged `100755`.

Unit tests (no marker) in the same file for `_needs_temp_index`: `M` with
equal modes → False; `M 100644→100755` → True; `A 100644` → False;
`A 100755` → True; `T 100644→120000` → True; `D`, `U` → False;
`160000` on either side → False.
