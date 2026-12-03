# Step 6 — `github_issue_list` `blocked` param and marker

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_6.md`).
> Implement step 6 only, test first. Steps 1–5 are done.
> Run pylint, pytest (`-n auto`), mypy, lint-imports and `check_file_size(max_lines=750)`; all must pass.
> Produce exactly one commit.

## WHERE

- `src/mcp_workspace/toolset/github_read.py`
- Tests: extend `tests/github_operations/test_github_read_tools_dependencies.py`.

## WHAT

```python
def github_issue_list(..., max_results=30, reference_name=None,
    blocked: Annotated[bool | None, Field(description=...)] = None) -> str: ...
```

## HOW

- Field description: `True` lists only issues with an open native blocker, `False` the rest; filters on **native** dependency links only, not the `blocked` label; issues without a dependency summary count as unblocked.
- Pass `blocked=blocked` to `manager.list_issues(...)` and to `format_issue_list(...)`.
- Docstring: row format `#N [state] [blocked by N open] [untrusted @login] Title  labels` — marker first, from the summary, no extra request; its wording differs from the `blocked` label.

## ALGORITHM

```
issues = manager.list_issues(state=..., ..., max_results=capped + 1, blocked=blocked)
return format_issue_list(issues, capped, full_name, trusted=trusted, blocked=blocked)
```

## DATA

Unchanged `str` output.

## Tests

- `blocked=True` / `False` forwarded to `list_issues`; default call forwards `blocked=None`.
- Row with `blocked_by_open=2` shows the marker before the untrusted prefix.
- Closed blocker only (`blocked_by_open == 0`, `blocked_by_total > 0`) → no marker; the issue is listed under `blocked=False`.
- PR or `null` dependency summary (all three keys `None`) → no marker; counts as unblocked (listed under `blocked=False`).
- Empty result with `blocked=True` → `No blocked issues found in o/r.`; `False` → `No unblocked issues found in o/r.`; unset → unchanged text.
- Existing list tests still pass unchanged.
