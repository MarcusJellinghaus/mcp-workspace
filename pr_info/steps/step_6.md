# Step 6 — Tool description, README, release notes

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_6.md` only.
> Documentation only; no behaviour change. Run `run_pylint_check`,
> `run_pytest_check` (`extra_args=["-n", "auto"]`) and `run_mypy_check`; all
> must pass. Run `run_format_code`. One commit for this step.

## WHERE

- `src/mcp_workspace/toolset/git_write.py` — `git_commit` docstring (not the `paths` field description)
- `README.md` — `git_commit` row (line ~375)
- `docs/release-notes.md` — new entry at the top

## WHAT

1. `git_commit` docstring: add one sentence after the first paragraph, e.g.
   "A staged mode change on a given path (e.g. `+x`) is committed; set it with
   `git add --chmod=+x <file>`." Do **not** claim the command is approved or
   permitted — the description ships to every consumer repo.
2. README row: `Commits the given paths or all changes; a staged mode change, e.g. `+x`, is kept; no amend, no hook bypass (modifies the repository)`.
3. Release notes, inserted above the current first entry, in the existing style:

```markdown
## Next minor release — git_commit keeps a staged mode change (#425)

- `git_commit(paths=…)` / `commit_paths` commit a mode change that exists only in the index (`git add --chmod=+x`, `git update-index --chmod=+x`), also for new files and on an unborn HEAD; before, under `core.fileMode=false`, it was dropped or the commit failed with an empty error.
- Such a commit is built in a temporary index; other staged paths stay staged. During a merge or cherry-pick it is refused with git's `cannot do a partial commit during a …` message.
- `nothing_to_commit` is decided by comparing the paths against HEAD: a path whose worktree was reverted to HEAD while a change stays staged is `nothing_to_commit` (was an empty `commit_failed`).
- A failed commit's error text now includes git's stdout after its stderr.
```

Do not rewrite past entries.

## HOW / ALGORITHM / DATA

Not applicable (text only). `tests/toolset/tool_schemas/git_commit.json` strips
`description`, so no snapshot update is needed; if a schema snapshot test fails
anyway, update the snapshot.
