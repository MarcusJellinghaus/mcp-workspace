# Step 7: `github_issue_edit` read-back

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_7.md`. Implement step 7
> only, tests first. Keep the change minimal. Run the project's checks and leave
> them green. One commit.

## WHERE

`src/mcp_workspace/toolset/github_write.py` (731 of 750 lines)

## WHAT

The read-back block inside `github_issue_edit` (signature unchanged).

## HOW

Use `find_issue` with `or create_empty_issue_data()`, so the code below is
unchanged. `reread_error` tells the cases apart: empty for a missing issue, set
after an exception. No new flag.

## ALGORITHM

```
try: issue = manager.find_issue(number) or create_empty_issue_data()
except Exception: empty issue; reread_error = ": ..."      # as today
if no issue and not attempted:
    problem = "could not be read" if reread_error else "not found or not accessible"
    return f"Error: issue #{number} {problem}{ref} ({reason}){reread_error} - no changes were made"
(attempted-writes message unchanged: "may or may not have been applied")
```

## DATA

The tool's reply string. The missing-issue text is exactly today's.

## TESTS

`github_operations/test_github_write_tools_issue_edit.py`:

- One parametrized test with `issue_manager` patched to return
  `make_issue_manager()`: 404 on `_repository.get_issue` gives today's full text;
  500 gives "could not be read ... no changes were made". Assert the ERROR count
  of the issue read only (records from `find_issue`: 0 and 1).
- Keep or add a case with attempted writes and a failed re-read: "may or may not
  have been applied".

Switch the `get_issue` mocks there and in `..._reference.py` and
`..._body_file.py`; empty-issue returns become `None`.

Slow or integration tests: none.
