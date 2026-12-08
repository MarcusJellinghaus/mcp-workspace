# Step 3 — Documentation

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_3.md`). Steps 1 and 2 are already committed. Implement Step 3 only. It changes documentation only, so there are no tests to write. Run pylint, pytest (`extra_args=["-n", "auto"]`) and mypy to confirm nothing broke. Then make exactly one commit.

## WHERE / WHAT

### `README.md`, section `#### Git` → **Features**

Append two bullets:

- `` `git describe` names the nearest tag of a commit: `describe --tags --long <sha>` → `<tag>-<n>-g<sha>`. `--tags` includes lightweight tags, `--always` falls back to a short SHA, `--match`/`--exclude` filter tags. `--dirty` and `--broken` are not available ``
- `` Reflog: `log -g` (or `--walk-reflogs`), e.g. `log -g --oneline -n 8` for `git reflog -8`, `log -g origin/main` for a remote-tracking ref after a fetch. There is no `reflog` command ``

### `SECURITY.md`

- `git` tool block: after the `branch` bullet, add `` - `log -g` shows reflog entries: commits no longer reachable from a branch, and local reflog messages, in the workspace or a reference clone. ``
- Credentials paragraph ("Credentials embedded in remote URLs … are removed from …"): add `` `log -g` `` to the list, after `ls_remote`.

### `.claude/CLAUDE.md` (Git operations, "Prefer MCP tools" line)

Change the command list to `(log, diff, status, merge_base, show, branch, fetch, rev_parse, describe, ls_tree, ls_files, ls_remote; reflog: log -g)`.

### `tests/LLM_Test.md`, Test 2.1

Append two steps. Section 2 is local and has no network, so these are the After-merge calls without `reference_name`:

9. `` `git(command="describe", args=["--tags", "--long", "--always", "HEAD"])` — expect `<tag>-<n>-g<sha>`, or a short SHA if no tag is reachable ``
10. `` `git(command="log", args=["-g", "--oneline", "-n", "8"])` — expect up to 8 lines with `HEAD@{n}` selectors ``

### `tests/LLM_Test.md`, Test 1.13

This test has network access. Append one step that checks the acceptance criterion "Both commands work with `reference_name`":

6. `` Both commands work with `reference_name` (skip if `get_reference_projects()` lists no `mcp-workspace`): `git(command="describe", args=["--tags", "--long", "--always", "HEAD"], reference_name="mcp-workspace")` — expect `<tag>-<n>-g<sha>` or a short SHA; then `git(command="log", args=["-g", "--oneline", "-n", "8"], reference_name="mcp-workspace")` — expect up to 8 lines with `HEAD@{n}` selectors from the reference clone's own reflog ``

### `docs/release-notes.md`

Insert at the top, below `# Release notes`:

```markdown
## Next minor release — git describe and reflog (#470)

- `git` tool: new command `describe` (`--tags`, `--all`, `--long`, `--always`, `--abbrev`, `--exact-match`, `--first-parent`, `--contains`, `--candidates`, `--match`, `--exclude`). `--dirty` and `--broken` are not allowed. Failures raise like `rev_parse`.
- `git log` accepts `-g` / `--walk-reflogs`: `log -g --oneline -n 8` replaces `git reflog -8`. There is no `reflog` command.
- URL credentials are removed from `log -g` output.
```

## ALGORITHM / DATA

None. This step changes documentation only.
