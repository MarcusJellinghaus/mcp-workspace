# Summary — #473: `remove_assignees` for `IssueManager.edit_issue` and `github_issue_edit`

## Goal

`IssueManager.edit_issue` can add assignees but not remove them. Add a
`remove_assignees` argument to the library method and to the MCP tool
`github_issue_edit`, so the mcp-coder hub ("Unassign me",
MarcusJellinghaus/mcp_coder#1663) can unassign through mcp-workspace instead of
PyGithub.

## Architectural / design changes

No new modules, classes or abstractions. The existing layers each gain one
argument:

```
github_issue_edit (toolset/github_write.py)
  ├─ resolve_assignees()  "@me" → login, both sides (cached, no extra API call)
  ├─ overlap check        plain "Error: …", before any write
  ├─ IssueManager.edit_issue(..., remove_assignees=...)
  │     ├─ overlap check  ValueError, before any fetch
  │     ├─ opening fetch  (unchanged)
  │     ├─ scalars → add_labels → remove_labels → add_assignees → remove_assignees (new, last)
  │     └─ refetch        (unchanged)
  └─ edit_change_lines(..., remove_assignees)  Applied / Not applied after partial failure
```

Design decisions (from the issue, kept as is):

| Topic | Decision |
|---|---|
| Same login in add and remove | Rejected before any write, casefolded. `ValueError` in `edit_issue`; plain `Error:` in the tool, checked **after** `"@me"` is resolved on both sides. |
| Login in remove that is not assigned | Filtered against the opening fetch's `github_issue.assignees` (casefolded, canonical login sent). Nothing left → no call, no write recorded. |
| Write order | `remove_assignees` last, recorded as `"remove_assignees"` in `attempted_writes`. |
| API call | One `issue.remove_from_assignees(*logins)` (PyGithub ≥ 2.10, one `DELETE …/assignees`). |
| Change report | `edit_change_lines`: removal is applied when no requested login is among the refetched assignees (casefolded). |

KISS choices:

- The filter walks the issue's current assignees against a casefolded set of
  requested logins. That sends the canonical login and drops duplicates without
  a lookup dict or an extra dedupe step.
- The overlap check is inlined in both layers (about 3 lines each). No shared
  helper, because it would need a cross-layer import.
- The optional integration-test extension (step 2.7 of
  `test_manager_integration.py`) is left out.
- Existing tests are extended where they already cover the case.

## Files modified

| File | Change |
|---|---|
| `src/mcp_workspace/github_operations/issues/manager.py` | `edit_issue`: `remove_assignees` parameter, overlap `ValueError`, filtered removal call, docstring |
| `src/mcp_workspace/toolset/_github_write_helpers.py` | `edit_change_lines`: `remove_assignees` parameter + check |
| `src/mcp_workspace/toolset/github_write.py` | `github_issue_edit`: `remove_assignees` argument, `"@me"` resolution, overlap `Error:`, forwarding, docstring |
| `tests/github_operations/issues/test_manager_edit_issue.py` | 2 extended tests, 3 new tests |
| `tests/github_operations/test_github_write_tools_issue_edit.py` | 2 extended tests, 3 new tests |
| `tests/toolset/tool_schemas/github_issue_edit.json` | `remove_assignees` property |
| `README.md` | `github_issue_edit` row |

No files are created (apart from these plan files) and none are deleted.

## Steps

- [Step 1](./step_1.md): `remove_assignees` end to end, covering manager, helper, tool, snapshot,
  README and tests. One commit. The tool cannot be tested without the manager
  argument, so there is no independent part to split off.
