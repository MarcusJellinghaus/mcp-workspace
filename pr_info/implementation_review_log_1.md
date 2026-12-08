# review-implementation review log 1

## Round 1 — 2026-12-08

**Findings**:

`src/mcp_workspace/toolset/_reference_copy_run.py:503` — medium — `_act` writes or chmods `project_dir / plan.rel`, which is the caller's spelling, while git calls use the index or disk spelling (`run.git_rels[i]`). On Windows, a destination `X.sh` for a tracked `x.sh` makes `write_bytes_atomically` unlink `x.sh` and create `X.sh`. That renames the file on disk away from its index spelling. Write to `project_dir / run.git_rels[i]` instead.
`src/mcp_workspace/toolset/_reference_copy_run.py:268` — medium — No test covers the case-variant spelling mapping (`_Run.spell` / `_disk_spelling`), which the issue requires after a probed failure: `ls-files` misses `X.sh` and `git add --chmod` returns rc 0 without staging. Add a Windows-only (`skipif`) test: copy to `X.sh` for a tracked `x.sh`, then check `staged` and the index mode.
`src/mcp_workspace/toolset/_reference_copy_run.py:553` — medium — When staging fails for a tracked mode-only item (`mode_set` with `overwrite=True` on Windows, `core.fileMode=false`, for example under `core.safecrlf=true`), the item is reported `identical` even though the index mode still differs from the source. The issue's "identical unless changed or staged" rule covers untracked destinations only. A tracked item whose mode change was not applied should not be reported `identical`; report it `failed` or keep `mode_set` with `staged: false`.
`src/mcp_workspace/toolset/_reference_copy_run.py:524` — low — `_WARN_STAGE_CONTENT` ("replaced any partial staging of this path") is added whenever `git add` was attempted, including when it failed or the path was untracked. Ignored paths then get this warning next to `_WARN_NOT_ADDED`, and the two contradict each other. Add it only when the index confirms the staging.
`src/mcp_workspace/toolset/reference_copy.py:106` — low — The `.gitattributes`-first ordering is computed twice, and the two rules differ. `_plan` builds `order` with a case-sensitive `PurePosixPath(...).name` match. `apply_items` (`_reference_copy_run.py:647`) splits the items again with the case-folded `_is_gitattributes`, so `order` only keeps the input order. Keep one rule in one place.

**Decisions**:

tasks

- In `_act` (src/mcp_workspace/toolset/_reference_copy_run.py:503), write and chmod `project_dir / run.git_rels[i]` (the index/disk spelling) instead of `project_dir / plan.rel`. On Windows, a case-variant destination must not unlink the tracked file and recreate it under a different case.
- Add a Windows-only test (`pytest.mark.skipif` when not win32) that copies a reference file to `X.sh` while `x.sh` is tracked. Assert that the result reports `staged`, that the index mode is updated, and that the on-disk filename keeps the original `x.sh` spelling.
- At src/mcp_workspace/toolset/_reference_copy_run.py:553: when staging fails for a tracked mode-only item (`mode_set`, overwrite=True, core.fileMode=false), stop reporting it as `identical`. Report it as `failed`, with an error saying the mode change could not be staged. Add a test that forces the staging failure, for example with `core.safecrlf=true`, and asserts the `failed` status.
- At src/mcp_workspace/toolset/_reference_copy_run.py:524: add `_WARN_STAGE_CONTENT` only when the index confirms the path was staged. It must not appear for failed `git add` calls or for ignored/untracked paths that also get `_WARN_NOT_ADDED`. Add or adjust a test for an ignored path that asserts only `_WARN_NOT_ADDED` appears.
- Keep a single rule for putting `.gitattributes` first: remove the duplicate ordering in `_plan` (src/mcp_workspace/toolset/reference_copy.py:106), or remove the split in `apply_items` (_reference_copy_run.py:647). Whichever one remains must use the case-folded `_is_gitattributes` check.

**Changes**:

applied
applied
applied
applied
applied
applied

## Round 2 — 2026-12-08

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
