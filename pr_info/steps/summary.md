# Summary — git tool: `describe` and reflog walking (`log -g`) (#470)

## Goal

Two read-only git uses that agents ran through Bash become reachable through the `git` MCP tool:

- `git describe --tags --long <sha>` → new command `describe`.
- `git reflog -8` → `log -g` / `log --walk-reflogs` (no `reflog` command, so `reflog expire` / `delete` stay unreachable).

Reflog messages store command arguments as typed (`pull <url>`), so `log -g` output is credential-scrubbed.

## Architectural / design changes

The `git` tool's architecture is unchanged: allowlist validation (`arg_validation.py`) → handler dispatch (`read_operations.py::git`) → filter/truncate. This issue only extends its data and adds one scrub call.

| Layer | Change |
|---|---|
| Allowlists (`arg_validation.py`) | New `DESCRIBE_ALLOWED_FLAGS`, registered in `_ALLOWLISTS["describe"]`. `LOG_ALLOWED_FLAGS` gains `-g`, `--walk-reflogs`. No entries in `_SEPARATE_VALUE_FLAGS`, `_SUPPORTS_PATHSPEC`, `_REMOTE_COMMANDS`: `describe` operands are commit-ish and never inspected, so `--match v*` with a separate value already works. |
| Dispatch (`read_operations.py::git`) | New `handlers["describe"]` → `_run_simple_command(..., use_safety_flags=False)`, same shape as `rev_parse`. No search / pathspec / compact / context support; the existing soft warnings cover them. Failures stay `GitCommandError`. |
| Credential scrub (`read_operations.py::git_log`) | When `-g` or `--walk-reflogs` is in the args, `scrub_credentials(output)` runs **before** `filter_log_output` and `truncate_output`. Plain `log` output is left unchanged. The `git()` scrub of `_REMOTE_COMMANDS` output is unchanged. |
| Tool surface (`toolset/git.py`) | `command` description lists `describe` and says `reflog: use log -g`. |

Excluded on purpose: `describe --dirty` (rewrites `.git/index`) and `--broken` (runs `git diff-index`).

Constraint: `read_operations.py` is 735 lines with a CI limit of 750. The changes add about 11 lines (9 for the `describe` entry, 2 for the scrub) → about 746. No `src/` file goes on the size allowlist.

## Files

Created:

- `tests/git_operations/test_read_describe_reflog.py`: `git_integration` tests for `describe`, `log -g`, and the scrub.

Modified:

- `src/mcp_workspace/git_operations/arg_validation.py`: allowlists.
- `src/mcp_workspace/git_operations/read_operations.py`: `describe` dispatch, the `log -g` scrub, and docstrings.
- `src/mcp_workspace/toolset/git.py`: the `command` description.
- `tests/git_operations/test_arg_validation.py`: flag validation.
- `tests/git_operations/test_arg_validation_clusters.py`: `"reflog"` is refused.
- `tests/git_operations/test_git_path_args.py`: `"describe"` is not path-checked.
- `README.md`: the `#### Git` Features bullets.
- `SECURITY.md`: the `git` tool block and the credentials paragraph.
- `.claude/CLAUDE.md`: the git command list.
- `tests/LLM_Test.md`: Test 2.1 smoke steps, and a new step 6 in Test 1.13 that checks both commands with `reference_name`.
- `docs/release-notes.md`.

## Steps

1. [step_1.md](./step_1.md): the `describe` command (allowlist, dispatch, tool description, tests).
2. [step_2.md](./step_2.md): reflog through `log -g` / `--walk-reflogs`, plus the credential scrub (allowlist, scrub, tool description, tests).
3. [step_3.md](./step_3.md): documentation.

Each step is one commit. Checks before each commit: `run_format_code`, then pylint, pytest (`-n auto`), mypy, ruff, tach, lint-imports, and `check_file_size(max_lines=750)`.
