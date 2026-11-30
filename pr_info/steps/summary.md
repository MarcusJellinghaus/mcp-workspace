# Summary — git_commit(paths) keeps a staged mode change (#425)

## Problem

`commit_paths` runs `git commit --only -- <paths>`. `--only` builds a temporary
index from HEAD plus the **working tree** of the paths. Under
`core.fileMode=false` (Windows) a mode change that exists only in the index
(`git add --chmod=+x`, `git update-index --chmod=+x`) is dropped:

- mode-only path → git prints `nothing to commit` on **stdout**, rc 1 → the tool
  reports an empty `commit_failed`;
- mode-only path + changed path → commit succeeds **without** the mode;
- new file staged `+x` → committed as `100644`.

## Design changes

### 1. Two routes in `commit_paths`

```
validate → status (untracked check) → unborn? → base tree
        → trigger query: git diff --cached --raw -z --no-renames --no-abbrev --ita-visible-in-index -- <paths>
        ├─ no staged mode change → "--only" route  (unchanged commit command)
        │     pre-check: git diff --quiet --no-ext-diff --ignore-submodules=dirty <base> -- <paths>
        │     commit:    git commit --only -m <msg> -- <paths>
        └─ staged mode change   → "temp-index" route (new)
              guard:     MERGE_HEAD / CHERRY_PICK_HEAD file → commit_failed (git's wording)
              build:     GIT_INDEX_FILE=<mkdtemp>/index
                         read-tree HEAD (not when unborn)
                         update-index --add --cacheinfo <mode>,<sha>,<path> ... (every staged A/M/T entry)
                         add -u -- <paths>
              pre-check: git diff-index --cached --quiet <base>
              commit:    git commit -m <msg>              (temp index, no pathspec)
              after:     git reset -q HEAD -- <paths>     (real index; failure = warning only)
              finally:   shutil.rmtree(tmpdir, ignore_errors=True)
```

`<base>` is `HEAD`, or the empty tree (`git hash-object -t tree --stdin`) on an
unborn HEAD. Unborn is detected with `rev-parse --verify -q HEAD`.

**Trigger** (`_needs_temp_index`): an `M`/`T` entry whose index mode differs
from HEAD's, or an `A` entry whose index mode is not `100644`. Never `D`, never
`U`, never an entry with `160000` on either side.

### 2. Nothing-to-commit = tree comparison, not `git status`

`git status --porcelain` stays only for the untracked-path check. One rc rule
for both pre-checks: `0` → `nothing_to_commit`, `1` → commit, other →
`commit_failed`. Safety net: a failed commit whose stdout contains
`nothing to commit` / `nothing added to commit` / `no changes added to commit`
is also `nothing_to_commit`.

### 3. Error text includes git's stdout

`Git error creating commit: <stderr>` + `\n<stdout>` when stdout is non-empty.
The `stderr` field and signing classification stay stderr-only.

### 4. Shared helpers (KISS)

- `_commit_failure(...)` — module-level version of today's inner `_failure`.
- `_run_commit(repo, args, env)` — one commit + classification + hash read for
  both routes.
- `_change_check(rc, err)` — the shared rc rule for both pre-checks.
- `_chunk_paths(..., overhead=0)` — existing chunker gets a per-item overhead,
  used to chunk `--cacheinfo` arguments by their formatted length.
- `parse_diff_raw_z` — new pure parser in `porcelain_parsers.py`.

All git calls stay in `commits.py` and go through `run_git_raw(...,
literal_paths=True)`, so the mocked tests' patch on
`mcp_workspace.git_operations.commits.run_git_raw` covers every call.

## Files

| File | Change |
|---|---|
| `src/mcp_workspace/git_operations/commits.py` | modify — helpers, pre-check, trigger, temp-index route, docstring |
| `src/mcp_workspace/git_operations/porcelain_parsers.py` | modify — `DiffRawEntry`, `parse_diff_raw_z` |
| `src/mcp_workspace/git_operations/core.py` | modify — `_chunk_paths(overhead=)` |
| `src/mcp_workspace/toolset/git_write.py` | modify — `git_commit` docstring |
| `tests/git_operations/test_commit_paths.py` | modify — mocked sequences, stdout/fallback/pre-check tests, mocked failure-path tests |
| `tests/git_operations/test_porcelain_parsers.py` | modify — `TestParseDiffRawZ` |
| `tests/git_operations/test_staging.py` | modify — `_chunk_paths` overhead test |
| `tests/git_operations/test_commit_paths_mode.py` | **create** — temp-index route integration tests |
| `README.md` | modify — `git_commit` row |
| `docs/release-notes.md` | modify — new entry |

## Steps

1. Commit failure: stdout in error text + stdout fallback (`_run_commit`).
2. Nothing-to-commit pre-check against `HEAD` / empty tree.
3. Pure parser `parse_diff_raw_z`.
4. `_chunk_paths` per-item overhead.
5. Trigger + temp-index route.
6. Merge / cherry-pick guard on the temp-index route.
7. Tool description, README, release notes.
