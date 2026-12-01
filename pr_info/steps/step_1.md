# Step 1 — `git_move` passes `--` before both paths

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_1.md`).
> Implement step 1 only, test first: add the parametrized move test, confirm it fails,
> then add `--` to the `git mv` call in `git_move`. Run format, pylint, pytest
> (`-n auto`) and mypy; all must pass. Produce exactly one commit.

## WHERE

- `tests/file_tools/test_move_git_integration.py` — new test method in `TestGitMoveIntegration`
  (module already has `pytestmark = pytest.mark.git_integration`).
- `src/mcp_workspace/git_operations/file_tracking.py` — `git_move`, the `repo.git.mv(...)` line.

## WHAT

Test (new method, parametrized — step 2 adds more rows):

```python
@pytest.mark.parametrize(("src", "dest"), [("a.txt", "-b.txt")])
def test_move_tracked_file_special_name_uses_git(
    self, tmp_path: Path, src: str, dest: str
) -> None:
```

Implementation — signature unchanged:

```python
def git_move(source_path: Path, dest_path: Path, project_dir: Path) -> bool:
```

## HOW

- Test setup inline (no shared helper):
  ```python
  repo = Repo.init(tmp_path)
  with repo.config_writer() as config:
      config.set_value("core", "quotepath", "true")
  (tmp_path / src).write_text(f"content of {src}", encoding="utf-8")
  repo.git.add("--", src)          # never repo.index.add
  repo.index.commit("Initial commit")
  result = move_file(src, dest, project_dir=tmp_path)
  assert result["method"] == "git"
  ```
- Implementation: replace `repo.git.mv(source_git, dest_git)` with
  `repo.git.mv("--", source_git, dest_git)`. Nothing else changes.

## ALGORITHM

```
normalize source and destination to git paths (unchanged)
run: git mv -- <source_git> <dest_git>
on success return True; GitCommandError is logged and re-raised (unchanged)
```

## DATA

- `git_move` → `bool` (unchanged).
- `move_file` → dict with `"method": "git"` when `git mv` succeeded, `"filesystem"` on fallback.

## Precondition

Before the implementation change, the new test must fail (`method == "filesystem"`,
because `git mv a.txt -b.txt` exits 129). If it passes before the fix, write one line to
`pr_info/.blocked.txt` and stop.

## Commit

`fix(git_operations): git_move passes -- before paths`
