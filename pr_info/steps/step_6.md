# Step 6: label transition

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_6.md`. Implement step 6
> only, tests first. Keep the change minimal. Run the project's checks and leave
> them green. One commit.

## WHERE

`src/mcp_workspace/github_operations/issues/labels_mixin.py`

## WHAT

`transition_issue_label(issue_number, new_label, labels_to_clear=()) -> bool`
(unchanged).

## HOW

Call `self.get_issue_or_raise(issue_number)`. Keep the
`# type: ignore[attr-defined]` (the mixin's `self` type needs it). The existing
`@_handle_github_errors(default_return=False)` turns 404, 5xx and network errors
into `False`. Remove the `number == 0` check on the **read**; the one on the
`set_labels` result stays. Update the comment and the `Raises:` docstring.

## ALGORITHM

```
issue = get_issue_or_raise(issue_number)
current = set(issue["labels"])
(rest unchanged)
```

## DATA

`True` on success or no-op, `False` on a swallowed failure.

## TESTS

`issues/test_labels_mixin.py`:

- Replace `test_transition_get_issue_failure_returns_false` with a parametrized
  test through the real manager (404, 500 on `_repository.get_issue`): `False`,
  `set_labels` not called, exactly two ERROR records.
- Switch every `patch.object(IssueManager, "get_issue", ...)`, including the
  multi-line one in `test_transition_auth_error_reraises`, to
  `"get_issue_or_raise"`.

Slow or integration tests: none.
