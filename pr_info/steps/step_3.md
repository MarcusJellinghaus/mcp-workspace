# Step 3 — Test: repo folder can be deleted without gc

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md`.
> Steps 1–2 are done. This step adds one test only; no `src` change is
> expected. If the folder cannot be deleted because a file is still held
> open, write one line to `pr_info/.blocked.txt` (the path and the last
> operation before it) and stop — do not bring back `gc.collect()` in
> `_NoGcRepo.close()`. Run pylint, pytest (`-n auto`) and mypy; all must
> pass. One commit.

## WHERE

- `tests/git_operations/test_repo_close.py` (add to the file from step 1)

## WHAT

```python
def _make_writable_and_retry(func: Callable[[str], object], path: str, _exc: object) -> None:
    """rmtree handler: git object files are read-only, which fails a plain rmtree on Windows."""

def _rmtree(path: Path) -> None:
    """shutil.rmtree with _make_writable_and_retry: onexc on 3.12+, onerror on 3.11."""

def test_repo_folder_deletable_without_gc(tmp_path: Path) -> None: ...
```

## ALGORITHM

```
setup (no plain Repo anywhere — only git.Git(...) and core._NoGcRepo):
    remote = tmp_path/"remote.git": git.Git(tmp_path).init("--bare", str(remote))
    work = tmp_path/"work": git.Git(work).init(); config user.name/email,
        commit.gpgsign false, core.autocrlf false; remote add origin <remote>
gc.disable(); patch("gc.collect", counting no-op returning 0)
try:
    repo = core._NoGcRepo(work); write a.txt; repo.index.add(["a.txt"]);
        repo.index.commit("init"); repo.git.branch("-M", "main");
        repo.git.push("origin", "main"); core._close_repo_safely(repo); del repo
    create_branch("feature", work); write b.txt; commit_all_changes("feature", work)
    assert fetch_remote(work); assert "b.txt" in get_branch_diff(work, "main")
    assert checkout_branch("main", work)
    with open_ref_snapshot(work, "proj") as snap: assert RefSnapshot; list_files(); read_bytes("a.txt")
    _rmtree(work); assert not work.exists(); assert count == 0
finally:
    gc.enable()
```

`count == 0` shows every open in the sequence went through `_NoGcRepo`.
Module is already marked `git_integration` (step 1).

## DATA

None (test only).
