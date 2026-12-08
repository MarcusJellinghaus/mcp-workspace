# Step 1 — `describe` command

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_1.md`). Implement Step 1 only. Use TDD: write the tests below first and see them fail, then implement. Run `run_format_code`, then pylint, pytest (`extra_args=["-n", "auto"]`), mypy, ruff, tach, lint-imports, and `check_file_size(max_lines=750)`. All must pass. Then make exactly one commit.

## WHERE

- `src/mcp_workspace/git_operations/arg_validation.py`
- `src/mcp_workspace/git_operations/read_operations.py`
- `src/mcp_workspace/toolset/git.py`
- `tests/git_operations/test_arg_validation.py`
- `tests/git_operations/test_git_path_args.py`
- `tests/git_operations/test_read_describe_reflog.py` (new)

## Tests first

### `tests/git_operations/test_arg_validation.py`

Add two classes after `TestValidateArgsRevParseAllowed`, in the style of the existing ones:

```python
class TestValidateArgsDescribeAllowed:
    """Allowed describe flags pass through silently."""

    @pytest.mark.parametrize(
        "args",
        [
            ["--tags"], ["--all"], ["--long"], ["--always"], ["--abbrev=7"],
            ["--exact-match"], ["--first-parent"], ["--contains"],
            ["--candidates=5"], ["--match=v*"], ["--match", "v*"],
            ["--exclude=rc*"],
        ],
    )
    def test_allowed(self, args: list[str]) -> None:
        validate_args("describe", args)


class TestValidateArgsDescribeRejected:
    """describe flags that write or run other commands are refused."""

    @pytest.mark.parametrize("flag", ["--dirty", "--dirty=-x", "--broken", "--debug"])
    def test_rejected(self, flag: str) -> None:
        with pytest.raises(ValueError, match="not in the security allowlist"):
            validate_args("describe", [flag])
```

### `tests/git_operations/test_git_path_args.py`

In `test_commands_without_paths_are_not_checked`, add `"describe"` to the parametrize list.

### `tests/git_operations/test_read_describe_reflog.py` (new)

```python
"""Integration tests for git describe and reflog walking through git()."""

from pathlib import Path

import pytest
from git import Repo
from git.exc import GitCommandError

from mcp_workspace.git_operations.read_operations import git

from .conftest import commit_files

pytestmark = pytest.mark.git_integration
```

Tests, all using the `git_repo_with_commit` fixture:

1. `test_describe_tags_long`
   - Setup: `repo.create_tag("v1.0")` (lightweight), then `sha = commit_files(repo, {"a.txt": "a"}, "second")`.
   - Call: `out = git("describe", project_dir, args=["--tags", "--long", sha]).strip()`.
   - Assert: `out.startswith("v1.0-1-g")` and `sha.startswith(out.rsplit("-g", 1)[1])`.
2. `test_describe_match_separate_value`
   - Setup: tag `v1.0` on the initial commit, a second commit, then tag `other` on HEAD.
   - Call: `git("describe", project_dir, args=["--tags", "--match", "v*", "HEAD"])`.
   - Assert: the output starts with `v1.0-1-g`. Without `--match` the result would be `other`.
3. `test_describe_without_tags_raises`
   - With no tags, `git("describe", project_dir, args=["HEAD"])` raises `GitCommandError`.

## WHAT / HOW

### `arg_validation.py`

After `REV_PARSE_ALLOWED_FLAGS`, add:

```python
DESCRIBE_ALLOWED_FLAGS: frozenset[str] = frozenset(
    {
        "--tags",
        "--all",
        "--long",
        "--always",
        "--abbrev",
        "--exact-match",
        "--first-parent",
        "--contains",
        "--candidates",
        "--match",
        "--exclude",
    }
)
```

Also add `"describe": DESCRIBE_ALLOWED_FLAGS,` to `_ALLOWLISTS`, after `"rev_parse"`.

Leave these unchanged: `_SEPARATE_VALUE_FLAGS`, `_SUPPORTS_PATHSPEC`, `_REMOTE_COMMANDS`.

### `read_operations.py`

- In the `handlers` dict of `git()`, after `"rev_parse"`, add:
  ```python
  "describe": lambda: _run_simple_command(
      "describe",
      project_dir,
      "describe",
      list_args,
      None,
      resolved_max_lines,
      use_safety_flags=False,
  ),
  ```
- Module docstring: `12 supported sub-commands` → `13 supported sub-commands`.
- `_run_simple_command` docstring: `(fetch, rev_parse, ls_tree, ls_files, ls_remote)` → `(fetch, rev_parse, describe, ls_tree, ls_files, ls_remote)`.

### `toolset/git.py`

`command` description: insert `describe, ` after `rev_parse, `. Keep the string-literal line split within the formatter's line length.

## ALGORITHM

None new. The `describe` path reuses `_run_simple_command`: split args (no-op) → `validate_args` → `run_git_text(repo, "describe", *args)` → truncate.

## DATA

`git("describe", ...)` returns a string like `v1.0-1-g<sha7>`, possibly with a trailing newline stripped by GitPython. Empty output gives `"No output."`. A git failure raises `GitCommandError`.

## Precondition

If `read_operations.py` is over 750 lines after `run_format_code`, write one line to `pr_info/.blocked.txt` and stop.
