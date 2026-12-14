# Step 3 — Rules text: pylint runs in CI only

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md` exactly.
> Documentation and skill text only, no code.

## WHERE

- `.claude/CLAUDE.md`: section "Code quality checks"
- `docs/processes-prompts/refactoring-guide.md`: section "Standard Checks"
- `.claude/skills/rebase/SKILL.md`: front-matter `allowed-tools`
- `.claude/knowledge_base/python.md`: whole file

## WHAT

### 1. `.claude/CLAUDE.md`

In the line `All must pass. Pylint only when CI reports a finding or the user asks. Never call \`ruff\` directly.`,
remove the sentence `Pylint only when CI reports a finding or the user asks.`. After that line, add this paragraph
(verbatim from mcp_coder's `.claude/CLAUDE.md`):

```markdown
**Pylint:** runs in CI only, on every push — not per change, and not in the local check gates (`implement_final`, `mcp-coder rebase`). Run `mcp__mcp-tools-py__run_pylint_check` only when CI reports a pylint finding, or when the issue or the user asks for it. A check list in a plan step or tracker sub-task does not count as asking.
```

Leave the `| Run pylint |` row of the tool-mapping table unchanged.

### 2. `docs/processes-prompts/refactoring-guide.md`

In the "Standard Checks" code block, change `mcp__mcp-tools-py__run_pylint_check` to `mcp__mcp-tools-py__run_ruff_check`.

### 3. `.claude/skills/rebase/SKILL.md`

In `allowed-tools`, change `- mcp__mcp-tools-py__run_pylint_check` to `- mcp__mcp-tools-py__run_ruff_check`.
Leave the rest of the file as is.

### 4. `.claude/knowledge_base/python.md`

Overwrite it with the copy from reference project `mcp_coder`, path `.claude/knowledge_base/python.md`
(`copy_reference_files`; it reads the reference's `main`). This takes two calls:

1. `copy_reference_files(..., dry_run=True)`: writes nothing and returns the diff that ALGORITHM step 4 needs.
2. `copy_reference_files(..., overwrite=True)`: replaces the file. Without `overwrite=True` the tool refuses to
   replace a destination that differs.

## HOW

- Text edits only.
- If mcp_coder's `.claude/CLAUDE.md` no longer contains the `**Pylint:**` paragraph above, use the text given here.
- If mcp_coder's `.claude/knowledge_base/python.md` doesn't exist, write one line to `pr_info/.blocked.txt` and stop.

## ALGORITHM

```
1. edit CLAUDE.md: drop the old sentence, add the Pylint paragraph
2. swap run_pylint_check -> run_ruff_check in refactoring-guide.md and rebase/SKILL.md
3. dry-run copy of python.md from mcp_coder -> diff
4. from that diff, note any convention change besides the pylint line
5. copy python.md from mcp_coder with overwrite=True
```

## DATA

None.

## Tests

None. No test covers these texts.

## Commit

`docs: pylint runs in CI only; ruff in local checks`. The body must name the two convention changes that the
`python.md` copy brings:

- "Conditional imports only for declared optional extras" replaces "Avoid conditional imports".
- New bullet "Function-local imports need a reason". It applies only to repos that select `PLC0415`, so it has no effect here.

Also name any other difference found in ALGORITHM step 4.
