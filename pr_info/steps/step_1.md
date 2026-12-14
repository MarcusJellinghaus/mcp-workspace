# Step 1 — ruff takes over pylint's E/W checks; fix the hits

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly.
> Enabling the rules and fixing the hits must land in the same commit. Change no runtime behaviour.

## WHERE

- `pyproject.toml`: `[tool.ruff.lint] select`, `[tool.pylint.messages_control] disable`, and the jenkins_watch
  comment in `[tool.ruff.lint.per-file-ignores]`
- `src/mcp_workspace/_ssl.py`
- `src/mcp_workspace/github_operations/_client.py`
- `src/mcp_workspace/github_operations/_network.py`: `maybe_log_network_diagnostics` and `_reset_network_diagnostics_guard`
- `src/mcp_workspace/traffic_log.py`
- `src/mcp_workspace/file_tools/tree_listing.py`: the `for` loop in the tree-building function

## WHAT

### 1. `pyproject.toml`: ruff `select`

Replace these four lines:

```toml
    # PLW1510 only: the PL prefix would re-enable pylint's disabled R category (PLR09xx).
    "PLW1510",
    # PLE2502 bidirectional-unicode: covers bandit B613 (trojansource), which has no S port.
    "PLE2502",
```

with:

```toml
    # PLE and PLW: ruff takes over pylint's E/W checks while developing, because
    # pylint runs only in CI (mcp_coder#1860).
    # Not PL as a whole: PL would also enable PLR, pylint's refactor
    # category, which is off here (mcp_coder#1163).
    # PLE includes PLE2502 bidirectional-unicode: covers bandit B613 (trojansource), which has no S port.
    "PLE",
    "PLW",
```

Use the `mcp_coder#…` form for both references. A bare `#1860` or `#1163` would point to unrelated issues in this repo.

### 2. `pyproject.toml`: pylint `disable`

Insert this line directly after the `"W0611"` entry:

```toml
    "W0603",   # global-statement — owned by ruff PLW0603
```

### 3. `pyproject.toml`: reword the stale jenkins_watch comment

In `[tool.ruff.lint.per-file-ignores]`, replace:

```toml
# The Jenkins watcher is copied verbatim from mcp_coder, whose import sorting
# treats mcp_coder as first-party; re-sorting here would make every sync a diff.
"tools/jenkins_watch*.py" = ["I001"]
```

with:

```toml
# The Jenkins watcher started as a copy of mcp_coder's (now in
# src/mcp_coder/jenkins_tools/watch_*.py), whose import sorting treats
# mcp_coder as first-party; its imports keep that order.
"tools/jenkins_watch*.py" = ["I001"]
```

Change only the comment and keep the `I001` ignore. mcp_coder moved that code, so no sync keeps the two copies identical any
more.

### 4. The five `global` lines

Replace `# pylint: disable=global-statement` with a ruff `noqa` and a reason. Leave the rest of each line as it is.

| File | New line |
|------|----------|
| `_ssl.py` | `global _activated  # noqa: PLW0603  # once-only activation flag` |
| `_client.py` | `global _warned_missing  # noqa: PLW0603  # module-level state, reset by tests` |
| `_network.py` (both sites) | `global _LOGGED  # noqa: PLW0603  # module-level state, reset by tests` |
| `traffic_log.py` | `global _command  # noqa: PLW0603  # module-level state, reset by tests` |

`_ssl.py`'s `_activated` stays a plain flag. Don't convert it to `functools.cache`: after a failed
`inject_into_ssl()` the flag stays False, so a later call retries.

### 5. `tree_listing.py`: `PLW2901`

```python
for raw_path in file_paths:
    # Normalize separators so split("/") works on Windows
    file_path = raw_path.replace("\\", "/")
    # ... rest of the loop body unchanged (still uses file_path)
```

## HOW

No imports, decorators or signatures change. The edits touch config and comments, plus one loop-variable rename.

## ALGORITHM

```
1. mcp__mcp-tools-py__run_ruff_check(select=["PLE", "PLW"], target_directories=["src", "tests", "tools"])
                                                   -> expect the 6 hits listed in summary.md (the failing "test")
2. apply the pyproject.toml edits (select, pylint disable, jenkins_watch comment)
3. apply the noqa edits and the loop rename
4. mcp__mcp-tools-py__run_ruff_check(target_directories=["src", "tests", "tools"])
                                                   -> must be clean
5. run the project's checks per CLAUDE.md
```

The default `run_ruff_check` call scans only `src` and `tests` and skips `tools/`. List `tools` explicitly so the
local run matches CI ruff (`src tests tools`).

If step 1 or 4 reports a hit that isn't one of the 6 in `summary.md` and isn't a `PLW0603` or `PLW2901` site that
can be fixed the same way, write one line to `pr_info/.blocked.txt` naming the rule and location, and stop.

## DATA

No data structures change. `tree_listing` returns the same tree. The existing tests for it cover the rename.

## Tests

No new tests. ruff's findings act as the failing test, and the existing tests cover behaviour.

## Commit

`chore(lint): ruff selects PLE and PLW; pylint W0603 owned by ruff`.
The body mentions mcp_coder#1860, lists the 6 fixed sites, and notes the reworded jenkins_watch comment.
