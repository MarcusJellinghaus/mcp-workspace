# Step 1 — `remove_assignees` in `edit_issue`, `edit_change_lines` and `github_issue_edit`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md`
> (issue #473). Follow TDD: write or extend the tests listed under **Tests**
> first, run them and see them fail, then implement the **Implementation**
> section until they pass. Use the MCP tools (CLAUDE.md). Keep the change
> minimal: no new modules, helpers or abstractions. When done, run
> `run_format_code`, `run_mypy_check`, `run_ruff_check`, the two changed test
> modules plus `tests/toolset/test_tool_schema_snapshot.py`, and finally the full
> unit suite (`markers=["not git_integration and not github_integration"]`).
> All must pass. Produce exactly one commit.

## Tests (write first)

### `tests/github_operations/issues/test_manager_edit_issue.py`

Use the existing `_make_editable_issue(assignees=[...])` and the
`mock_issue_manager` fixture.

Extend:

1. `test_edit_issue_scalars_only`: add `issue.remove_from_assignees.assert_not_called()`.
2. `test_edit_issue_records_attempted_writes`: build the issue with
   `assignees=["bob"]` and pass `remove_assignees=["bob"]`. Expected:
   `["scalars", "add_labels", "remove_labels", "add_assignees", "remove_assignees"]`.

New:

3. `test_edit_issue_remove_assignees_sends_canonical_login`: issue assignees
   `["Alice", "bob"]`, `remove_assignees=["alice", "ALICE"]` →
   `issue.remove_from_assignees.assert_called_once_with("Alice")` and
   `mock_issue_manager._repository.get_issue.call_count == 2`.
4. `test_edit_issue_remove_assignees_unassigned_is_no_write`, parametrized on
   `remove_assignees` ∈ `[["carol"], []]`: issue assignees `["alice"]`,
   `attempted_writes=attempted` → `remove_from_assignees.assert_not_called()`,
   `attempted == []`.
5. `test_edit_issue_same_assignee_added_and_removed_raises`:
   `add_assignees=["Alice"]`, `remove_assignees=["alice"]` →
   `pytest.raises(ValueError, match="both add and remove")`;
   `mock_issue_manager._repository.get_issue.assert_not_called()`.

### `tests/github_operations/test_github_write_tools_issue_edit.py`

Use the existing `_make_manager(login=...)`, `_make_issue`,
`_recording_edit_issue` and `_line_starting`.

Extend:

6. `test_github_issue_edit_forwards_arguments`: pass `remove_assignees=["bob"]`
   and assert `kwargs["remove_assignees"] == ["bob"]`.
7. `test_github_issue_edit_reports_only_requested_arguments`: add
   `assert "remove_assignees" not in result`.

New:

8. `test_github_issue_edit_resolves_me_on_remove_side`: `login="marcus"`,
   `remove_assignees=["@me"]` →
   `mock_mgr.edit_issue.call_args.kwargs["remove_assignees"] == ["marcus"]`.
9. `test_github_issue_edit_rejects_me_added_and_own_login_removed`:
   `login="marcus"`, `add_assignees=["@me"]`, `remove_assignees=["Marcus"]` →
   `result.startswith("Error:")` and `mock_mgr.edit_issue.assert_not_called()`.
   This also covers a literal overlap, which runs the same code.
10. `test_github_issue_edit_reports_assignee_removal`, parametrized on
    `(refetched_assignees, applied_line, not_applied_line)`:
    - `([], "Applied: remove_assignees", "Not applied: (none)")`
    - `(["Alice"], "Applied: (none)", "Not applied: remove_assignees")`

    `mock_mgr.edit_issue.side_effect = _recording_edit_issue(["remove_assignees"])`
    (empty sentinel → swallowed error → re-read),
    `mock_mgr.get_issue.return_value = _make_issue(assignees=refetched_assignees)`,
    then call with `remove_assignees=["alice"]` and check both lines via
    `_line_starting`.

## Implementation

### WHERE / WHAT

| File | Symbol |
|---|---|
| `src/mcp_workspace/github_operations/issues/manager.py` | `IssueManager.edit_issue(self, issue_number, title=None, body=None, add_labels=None, remove_labels=None, add_assignees=None, remove_assignees: list[str] \| None = None, state=None, attempted_writes=None) -> IssueData` |
| `src/mcp_workspace/toolset/_github_write_helpers.py` | `edit_change_lines(issue, title, body, state, add_labels, remove_labels, assignees: list[str], remove_assignees: list[str]) -> list[str]` |
| `src/mcp_workspace/toolset/github_write.py` | `github_issue_edit(..., add_assignees=None, remove_assignees=None, state=None, ...) -> str` |
| `tests/toolset/tool_schemas/github_issue_edit.json` | new `remove_assignees` property |
| `README.md` | `github_issue_edit` row (around line 368) |

### HOW / ALGORITHM

**`edit_issue`** (`manager.py`): add `remove_assignees` directly after
`add_assignees` in the signature. Callers pass keywords, so the position is
safe.

```python
# with the other input checks, before _get_repository()
overlap = {a.casefold() for a in add_assignees or []} & {
    r.casefold() for r in remove_assignees or []
}
if overlap:
    raise ValueError(f"Cannot both add and remove assignee(s): {', '.join(sorted(overlap))}")
...
# after the add_assignees block, before the refetch
wanted = {login.casefold() for login in remove_assignees or []}
removable = [a.login for a in github_issue.assignees if a.login.casefold() in wanted]
if removable:  # remove_from_assignees() with no args would still send a DELETE
    writes.append("remove_assignees")
    github_issue.remove_from_assignees(*removable)
```

Add a short comment on the filter: it uses the opening fetch, so an unassigned
login is a no-op with no write recorded, as `remove_labels` does. Update the
docstring: an Args entry for `remove_assignees`, and the `Raises: ValueError`
line gains "or a login is in both add_assignees and remove_assignees".
`_handle_github_errors` already re-raises `ValueError`, so nothing changes there.

**`edit_change_lines`** (`_github_write_helpers.py`): add the parameter after
`assignees`, add an Args docstring line, and append one check after
`add_assignees`:

```python
(
    "remove_assignees",
    bool(remove_assignees),
    all(a.casefold() not in assigned for a in remove_assignees),
),
```

**`github_issue_edit`** (`github_write.py`):

- New argument after `add_assignees`:
  ```python
  remove_assignees: Annotated[
      list[str] | None,
      Field(description='Usernames to unassign; "@me" means the authenticated user; logins not assigned are ignored'),
  ] = None,
  ```
- After `resolved = resolve_assignees(manager, add_assignees or [])`:
  ```python
  resolved_remove = resolve_assignees(manager, remove_assignees or [])
  overlap = {a.casefold() for a in resolved} & {r.casefold() for r in resolved_remove}
  if overlap:
      return f"Error: cannot both add and remove assignee(s): {', '.join(sorted(overlap))}"
  ```
  Both overlap checks run before any write, and this one runs after `"@me"` is
  resolved.
- Pass `remove_assignees=resolved_remove or None` to `manager.edit_issue`.
- Pass `resolved_remove` as the new last positional argument to `edit_change_lines`.
- Docstring: add a sentence saying assignees can be added and removed (a login
  in both lists is rejected).

**Schema snapshot** (`tests/toolset/tool_schemas/github_issue_edit.json`): add
this between `reference_name` and `remove_labels` (the comparison is by dict,
so order is cosmetic):

```json
"remove_assignees": {
  "anyOf": [
    {"items": {"type": "string"}, "type": "array"},
    {"type": "null"}
  ],
  "default": null
},
```

Use the same multi-line layout as the neighbouring properties.

**README** (`README.md`, `github_issue_edit` row): replace "Edits a GitHub
issue's title, body or labels; the body can come from a project file
(`body_file`)" with "Edits a GitHub issue's title, body, labels, state or
assignees (add/remove); the body can come from a project file (`body_file`)".

### DATA

- `edit_issue` still returns the refetched `IssueData`. `attempted_writes` may now
  end with `"remove_assignees"`.
- `edit_change_lines` still returns `["Applied: …", "Not applied: …"]`, which may
  now name `remove_assignees`.
- `github_issue_edit` output format is unchanged, apart from the new error string
  `"Error: cannot both add and remove assignee(s): <casefolded logins>"`.

## Commit

`feat(issues): add remove_assignees to edit_issue and github_issue_edit (#473)`
