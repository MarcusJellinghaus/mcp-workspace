# Step 4 — Reword the stale jenkins_watch comment

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_4.md` exactly.
> Comment only; keep the per-file ignore itself.

## WHERE

`pyproject.toml`: `[tool.ruff.lint.per-file-ignores]`, the comment above `"tools/jenkins_watch*.py" = ["I001"]`.

## WHAT

Replace:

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

## HOW

The comment no longer says "copied verbatim". mcp_coder moved that code, so no sync keeps the two copies identical.
The `I001` ignore stays.

## ALGORITHM

```
1. replace the two comment lines
2. ruff output unchanged (the ignore entry is untouched)
```

## DATA

None.

## Tests

None.

## Commit

`chore(pyproject): reword stale jenkins_watch comment`
