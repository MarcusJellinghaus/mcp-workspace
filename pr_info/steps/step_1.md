# Step 1 — CI aggregate: finished runs never read as "running"

## LLM prompt

> Read `pr_info/steps/summary.md` (section "CI aggregate") and this file. Implement
> Step 1 with TDD: first add the tests below, then change `aggregate_conclusion`.
> Touch nothing else. Run the project's required checks; commit once.

## WHERE

- `src/mcp_workspace/github_operations/ci_results_manager.py` — `aggregate_conclusion`
- `tests/github_operations/test_ci_results_manager_aggregation.py` — class `TestAggregateConclusion`

## WHAT

Signature unchanged:

```python
def aggregate_conclusion(runs: list[Any]) -> tuple[str | None, str]: ...
```

Add a module constant next to it:

```python
_OK_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
```

Update the docstring: priority failure > not completed > success; "not completed" means
`status != "completed"`, or a completed run with no conclusion yet (`None`); a failure
is a completed run whose non-`None` conclusion is not in `_OK_CONCLUSIONS`, or a run
whose status or conclusion is `action_required`.

## ALGORITHM

```
if not runs: return (None, "not_configured")
failed = any("action_required" in (r.status, r.conclusion)
             or (r.status == "completed" and r.conclusion is not None
                 and r.conclusion not in _OK_CONCLUSIONS) for r in runs)
if failed: return ("failure", "completed")
if any(r.status != "completed" or r.conclusion is None for r in runs): return (None, "in_progress")
return ("success", "completed")
```

`action_required` counts in status or conclusion, as the issue requires. A completed
run with a `None` conclusion stays in progress, as today — it must not fall through
to success.

## DATA

Return values unchanged: `("failure", "completed")`, `(None, "in_progress")`,
`("success", "completed")`, `(None, "not_configured")`.

## Tests (write first, `SimpleNamespace(conclusion=..., status=...)` as in the file)

Parametrize one test over (runs → expected):

| runs (conclusion, status) | expected |
|---|---|
| `[success/completed, skipped/completed]` | `("success","completed")` |
| `[success/completed, neutral/completed]` | `("success","completed")` |
| `[skipped/completed]` | `("success","completed")` |
| `[neutral/completed]` | `("success","completed")` |
| `[success/completed, startup_failure/completed]` | `("failure","completed")` |
| `[success/completed, action_required/completed]` | `("failure","completed")` |
| `[success/completed, None/action_required]` | `("failure","completed")` |
| `[success/completed, stale/completed]` | `("failure","completed")` |
| `[success/completed, None/completed]` | `(None,"in_progress")` |
| `[success/completed, None/in_progress]` | `(None,"in_progress")` |
| `[success/completed, None/waiting]` | `(None,"in_progress")` |
| `[success/completed, None/requested]` | `(None,"in_progress")` |
| `[failure/completed, None/in_progress]` | `("failure","completed")` |

Existing tests in the file must keep passing unchanged.
