# Summary — #483 rebase_onto_branch: log an expected merge conflict at INFO, not WARNING

## Goal

`rebase_onto_branch` (`src/mcp_workspace/git_operations/remotes.py`) logs a merge
conflict as `WARNING: Skipping rebase: merge conflicts detected, aborting rebase`.
A conflict is an expected outcome: mcp-coder falls back to an LLM rebase on it, and
Jenkins marks every such build UNSTABLE because of the `WARNING:` line.

Rule (mcp-coder `docs/architecture/logging.md`): the code that knows the consequence
picks the level. A library reports expected outcomes at INFO at most; the caller
decides WARNING or ERROR.

## Architectural / design changes

- **Log level of one outcome only.** The conflict outcome of `rebase_onto_branch`
  moves from WARNING to INFO. No other level, no return type, no signature changes.
- **Ordering guarantee.** The INFO line
  `Rebase onto origin/<target> stopped on merge conflicts - aborted, branch unchanged`
  is logged only after `rebase_abort` succeeded, so its claim is always true.
  If the abort fails, only the existing `Failed to abort rebase: …` WARNING is logged
  (the branch may be left mid-rebase — a real problem).
- **Return contract unchanged.** `rebase_onto_branch` keeps returning `bool`
  (`False` on conflict). mcp-coder checks `if not rebased:` and mocks the `bool`;
  a reason-returning variant would be a separate new function (out of scope).
- **Unchanged WARNINGs** (real problems the caller cannot re-derive):
  `Skipping rebase: failed to fetch from origin`, `Skipping rebase: <stderr>`
  (incl. dirty-tree block), `Unexpected error during rebase: …`.

## Files

| File | Change |
|---|---|
| `src/mcp_workspace/git_operations/remotes.py` | Conflict branch of `rebase_onto_branch`: abort first, then INFO on success / existing WARNING on failure |
| `tests/git_operations/test_remotes.py` | Update `test_rebase_onto_branch_conflict_in_linked_worktree` (INFO capture, new text); new unit test class with mocked git calls |
| `docs/release-notes.md` | New top section for #483 |

No new modules, folders or public symbols.

## Steps

1. [step_1.md](./step_1.md) — log the conflict at INFO after a successful abort, with tests and release note (one commit).
