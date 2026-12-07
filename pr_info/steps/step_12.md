# Step 12 — Docs

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 12 only** from
> `pr_info/steps/step_12.md`. Docs only, apart from the `toolset/reference.py`
> docstring and `usage` string. Run pylint, pytest (`-n auto`) and mypy through the
> MCP tools; all must pass. One commit.

## WHERE / WHAT

| File | Change |
|---|---|
| `src/mcp_workspace/toolset/reference.py` | Module docstring: no longer "read-only access" only; name `copy_reference_files` (in `reference_copy.py`) as the one tool that writes, to the workspace. `get_reference_projects` `usage` string: add that `copy_reference_files` copies files from a reference into the workspace. |
| `README.md` | Tool list/table entry. Change the statements that reference projects are read-only and read at `origin/<default>` (`copy_reference_files` writes workspace copies; `ref` reads any commit in the clone). Update the byte-identical copy of the `usage` string together with `reference.py`: `tests/test_reference_projects_mcp_tools.py::test_readme_usage_example_matches_source` asserts it. |
| `docs/LIBRARY_USE.md` | Group table: a second `workspace.reference` row for the non-read-only tool (as `workspace.git` has). The `workspace.reference` description. The sentence about filtering on `spec.read_only`: name `copy_reference_files`. |
| `SECURITY.md` | Reference tools "only read" → except `copy_reference_files`, which writes to the workspace. Reads at `origin/<default>` → `ref` allows any commit in the reference clone. The read-only refusal list (destinations follow `.mcp-file-access`; a read-only destination is refused). Git write tools act on the workspace only → this tool stages workspace paths, only its own destinations (`git add --chmod`, never `-f`). Scope items. |
| `docs/reference-projects.md` | A section on copying files: checkout semantics, the executable bit and staging, `dry_run` as a drift check, `ref`. |
| `docs/ARCHITECTURE.md` | The write path: two phases, locks, `checkout_render.py`, layering. Mention it in the reference-reads section. |
| `.claude/CLAUDE.md` | Opening line: "read-only file access to reference projects" → include the copy tool. Tool-mapping table row: `Copy files from a reference project` → `mcp__mcp-workspace__copy_reference_files`. |
| `docs/release-notes.md` | Prepend `## Next minor release — copy_reference_files (#462)` with 3–5 bullets: signature, checkout semantics, mode and staging, `dry_run` diff, `ref`. |

## HOW

- Follow the CLAUDE.md writing style: short, outcome first, no filler.
- Find every statement to update with `search_files` for `read-only`, `only read` and
  `origin/<default>` in `README.md`, `SECURITY.md` and `docs/`.

## Tests

`tests/test_reference_projects_mcp_tools.py::test_readme_usage_example_matches_source`
passes. The schema snapshots strip descriptions, so they don't change. If that test
can't be satisfied because the README copy isn't byte-identical in its current form,
write one line to `pr_info/.blocked.txt` and stop.
