# Step 5: documents

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_5.md`. Steps 1 to 4 are done.
> Implement step 5 only. Take the behaviour from the code and the tool description of
> `replace_in_files`. Produce one commit with all checks passing.

## WHERE and WHAT

| File | Change |
|---|---|
| `README.md` | Tool list bullet, tools table row, a short section with a preview and real-run example. Do not copy the "Edit File" section: it describes an old interface |
| `SECURITY.md` | Name the tool in the list of write tools that read-only paths refuse; say it skips symlinks |
| `docs/LIBRARY_USE.md` | Add to the `workspace.write` row; add to the sentence on filtering by `spec.read_only` if the group wording there does not cover it |
| `docs/ARCHITECTURE.md` | Short subsection: module, flow and locking, from the summary |
| `docs/release-notes.md` | New top section: `## Next minor release — new tool replace_in_files (#534)` |
| `tests/LLM_Test.md` | New test in Section 1: preview, real run with `expected_count`, read back, delete |
| `.claude/CLAUDE.md` | Tool table row: `Replace across files` → `mcp__mcp-workspace__replace_in_files` |

## HOW / ALGORITHM / DATA

Text only, no code.

## TESTS

No new tests. Slow or integration tests: none.
