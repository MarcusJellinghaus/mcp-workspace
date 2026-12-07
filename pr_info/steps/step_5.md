# Step 5 — `checkout_render.py`: workspace settings, index, filter attributes

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 5 only** from
> `pr_info/steps/step_5.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- New: `src/mcp_workspace/git_operations/checkout_render.py`
- `src/mcp_workspace/utils/git_paths.py` (`fold_path`)
- `src/mcp_workspace/file_tools/path_utils.py`: `_folded` calls `fold_path` per segment
  (`[fold_path(x) for x in segments]`), so only one folding rule exists. `file_tools`
  already imports from `utils.git_paths`.
- New: `tests/git_operations/test_checkout_render.py` (`@pytest.mark.git_integration`;
  `fold_path` tests in `tests/utils/` are unit tests)

## WHAT

```python
# utils/git_paths.py
def fold_path(path: str) -> str:
    """Casefold on Windows (case-insensitive filesystem), unchanged elsewhere."""

# git_operations/checkout_render.py
@dataclass(frozen=True)
class IndexEntry:
    path: str    # index spelling
    mode: str    # stage-0 mode; the first stage's mode when conflicted
    stages: tuple[int, ...]   # all stages present; (0,) for a normal entry

class CheckoutRepo:
    """The workspace repository plus the settings a reference copy needs."""
    repo: Repo
    file_mode: bool       # core.fileMode, unset = True
    object_format: str    # "sha1" / "sha256"
    alternates: str | None  # reference objects dir for GIT_ALTERNATE_OBJECT_DIRECTORIES

    def read_index(self) -> dict[str, IndexEntry]: ...        # key: fold_path(path)
    def filter_drivers(self, paths: list[str]) -> dict[str, str]: ...  # only real drivers

@contextmanager
def open_checkout(project_dir: Path, alternates: str | None) -> Iterator[CheckoutRepo | None]:
    """Yield None for a non-git workspace (open_repo_if_any). Raises ValueError for an
    invalid core.fileMode (rc 128) or a failing git config / rev-parse."""
```

## HOW

- Opening: `open_repo_if_any(project_dir)` (no parent search, like the other workspace
  tools), then `repo.git.update_environment(**GIT_NONINTERACTIVE_ENV)`. Always close
  with `_close_repo_safely`.
- `core.fileMode`: `run_git_raw(repo, "config", "--type=bool", "core.fileMode")`. rc 0
  → `out == b"true"`. rc 1 with empty output → `True`. Anything else → `ValueError`
  naming git's stderr.
- `object_format`: `read_object_format(repo)` (step 2).
- `read_index`: `run_git_raw(repo, "ls_files", "-s", "-z")` with no pathspec. Parse it
  with `parse_ls_files_u_z` (`-s` has the same format as `-u`). Group by path: `mode`
  is the stage-0 mode if present, else the first entry's mode; `stages` lists every
  stage. rc != 0 → `ValueError`.
- `filter_drivers`: `run_git_raw(repo, "check_attr", "-z", "filter", "--", *chunk,
  literal_paths=True)` per `_chunk_paths(paths)`. The output is `path\0filter\0value\0`
  triples. Keep only values not in `{"unspecified", "unset", "set"}`. rc != 0 →
  `ValueError`.
- Not exported from `git_operations/__init__.py`. The toolset imports the module inside
  functions (lazy GitPython).

## ALGORITHM

```
read_index:
  entries = parse_ls_files_u_z(out)
  for e in entries: group[fold_path(e.path)].append(e)
  return {k: IndexEntry(es[0].path, stage0.mode if stage0 else es[0].mode,
                        tuple(e.stage for e in es)) for k, es in group.items()}
filter_drivers: fields = out.split(b"\0"); for i in range(0, len-2, 3): path, _, value
```

## DATA

- `read_index()` returns `dict[str, IndexEntry]`. "Tracked" means `0 in entry.stages`;
  an intent-to-add entry is stage 0 and counts as tracked. "Conflict" means any stage
  > 0.
- `filter_drivers()` returns `dict[str, str]` (path → driver name).

## Tests

- Not a repo → yields None.
- `core.fileMode` unset → True; `false` → False; `maybe` → `ValueError`.
- `read_index`:
  - a `100755` entry (staged with `update-index --chmod=+x`) → mode `"100755"`;
  - an intent-to-add file (`git add -N`) → stage 0;
  - a conflict built with `update-index --index-info` stages 1–3 → stages `(1, 2, 3)`;
  - on Windows (`skipif(os.name != "nt")`), `X.sh` finds the `x.sh` entry through
    `fold_path`.
- `filter_drivers`: `*.bin filter=lfs` → `{"a.bin": "lfs"}`; `-filter` / `filter`
  (set) / no attribute → absent; a path with `*` and spaces is matched literally.
- `fold_path`: unit test with `os.name` monkeypatched.
- The existing `ref_relative_path` / `path_utils` tests still pass after `_folded`
  calls `fold_path`.
