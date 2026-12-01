# review-implementation review log 1

## Round 1 — 2026-12-02

**Findings**:

`src/mcp_workspace/file_tools/directory_utils.py:179` — high — Checking a missing path through the child `full / "_"` makes contents-only rules count as ignoring the directory itself. With `.gitignore` `docs/*` + `!docs/README.md`, the probe gave `is_path_gitignored("docs")` = True while `docs` is missing and False once it exists; `git check-ignore` gives False both times. This breaks the docstring's promise at lines 163-164 that the answer "does not reveal whether it exists", and it makes git and the tool disagree on a missing `docs`.
`src/mcp_workspace/file_tools/directory_utils.py:176` — medium — Out of scope for #433, which is about `is_file_tracked` and `git_mv`. Commits 7de92db and a0d1ed8 add an unrelated gitignore/igittigitt fix to `_matches_rules` and `_ignored_as_dir` with no linked issue, no release-notes entry and no new test in this diff. Split it into its own issue/PR so it gets reviewed separately.
`src/mcp_workspace/file_tools/file_access.py:480` — low — `_ignored_as_dir` only calls `is_path_gitignored` and has one caller (line 475). It is an extra layer that adds nothing; call `is_path_gitignored` directly at line 475 (KISS).

**Decisions**:

tasks

- Fix src/mcp_workspace/file_tools/directory_utils.py:179 so a missing path is not judged through the synthetic child `full / "_"`. Contents-only rules such as `docs/*` must not count as ignoring the directory itself. Judge the missing path as a directory by matching the path itself, for example with a directory flag or a trailing separator. The result for `is_path_gitignored("docs")` must be the same whether `docs` exists or not, and must agree with `git check-ignore`. With `.gitignore` containing `docs/*` and `!docs/README.md`, the result is False in both cases. Keep the docstring promise at lines 163-164 that the answer does not reveal whether the path exists.
- Add regression tests for is_path_gitignored on missing paths. (a) With `docs/*` and `!docs/README.md`, a missing `docs` returns False, the same as an existing `docs`. (b) A directory rule such as `build/` returns True for a missing `build`, the same as an existing `build`. (c) With `docs/*`, a missing `docs/sub` returns True. These cover the gitignore changes from commits 7de92db and a0d1ed8, which currently have no tests.
- Remove the `_ignored_as_dir` wrapper in src/mcp_workspace/file_tools/file_access.py:480. Its only caller is at line 475, so call `is_path_gitignored` directly there.

**Changes**:

applied
applied
applied
applied

## Round 2 — 2026-12-02

**Findings**:

Relevant tests pass (95 passed, 1 skipped: symlinks aren't available on this machine).

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
