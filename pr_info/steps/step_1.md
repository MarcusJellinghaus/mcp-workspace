# Step 1 — `dependency_summary` and the `IssueData` counts

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_1.md`).
> Implement step 1 only, test first: write the tests below, see them fail, then implement.
> Run pylint, pytest (`-n auto`), mypy and lint-imports; all must pass. Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/types.py`
- Tests: new `tests/github_operations/issues/test_dependency_summary.py`; update `tests/github_operations/issues/test_types.py`.

## WHAT

```python
DependencyKind = Literal["blocked_by", "blocking"]

class DependencySummary(NamedTuple):
    blocked_by_open: int | None
    blocked_by_total: int | None
    blocking_total: int | None

class DependencyRef(NamedTuple):
    """One dependency link: the linked issue's repo, number and state."""
    repo_full_name: str
    number: int
    state: str

def dependency_summary(issue: "Issue") -> DependencySummary: ...
```

`IssueData` gains:

```python
blocked_by_open: NotRequired[int | None]
blocked_by_total: NotRequired[int | None]
blocking_total: NotRequired[int | None]
```

`issue_to_data` always sets all three from `dependency_summary(github_issue)`.
`create_empty_issue_data` is unchanged. Add the new names to `__all__`.

## HOW

- `types.py` keeps `Issue` under `TYPE_CHECKING` only — no runtime PyGithub import.
- `dependency_summary` reads the raw payload, never the `issue_dependencies_summary` attribute
  (that would trigger a lazy GET). Carries `# pylint: disable=protected-access`, as `toolset/github_read.py` does.
- `DependencyRef` / `DependencyKind` live here (pure) so `formatters.py` can use them without PyGithub.

## ALGORITHM

```
raw_data = getattr(issue, "_rawData", None)
summary = raw_data.get("issue_dependencies_summary") if isinstance(raw_data, dict) else None
if not isinstance(summary, dict): return DependencySummary(None, None, None)
count(key) = value if isinstance(value, int) and not isinstance(value, bool) else None
return DependencySummary(count("blocked_by"), count("total_blocked_by"), count("total_blocking"))
```

## DATA

- `DependencySummary(blocked_by_open, blocked_by_total, blocking_total)`, each `int | None`.
- `issue_to_data(...)` → `IssueData` with the three keys always present.

## Tests

`test_dependency_summary.py`:
- Real `Issue(MagicMock(), {}, attrs)` with `issue_dependencies_summary={"blocked_by": 1, "blocking": 0, "total_blocked_by": 2, "total_blocking": 3}` → `(1, 2, 3)`, and the mock requester made no request.
- Summary `None` (PR), key absent, non-dict (list / str) → all `None`.
- A count that is `True`, a string, or a float → that count `None`, others kept.
- `MagicMock()` issue → all `None`.

`test_types.py`:
- `TestIssueToData.test_copies_fields`: the exact dict includes the three keys (the mock helper's `_rawData` carries a summary so values are ints; add one case without a summary → `None`).
- Search the test suite for other exact-dict assertions on `issue_to_data` / `get_issue` / `list_issues` output and add the three keys where needed (run the full suite to find them).
