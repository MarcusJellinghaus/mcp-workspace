# Step 1 — Types: link fields, payload helpers, `issue_to_data`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/types.py`
- `tests/github_operations/issues/test_types.py`
- `tests/github_operations/issues/test_dependency_summary.py`

## WHAT

```python
class IssueRefData(TypedDict):
    repo_full_name: str
    number: int
    state: str

class IssueParentData(TypedDict):
    repo: str      # "owner/repo"
    number: int

class SubIssuesPayloadCounts(NamedTuple):
    total: int | None
    completed: int | None

def sub_issues_payload_counts(issue: "Issue") -> SubIssuesPayloadCounts: ...
def parent_from_issue_api_url(url: object) -> IssueParentData | None: ...
```

New `NotRequired` fields on `IssueData`, each with a short comment:

```python
sub_issues_total: NotRequired[int | None]
sub_issues_completed: NotRequired[int | None]
parent: NotRequired[IssueParentData | None]
blocked_by: NotRequired[list[IssueRefData] | None]
sub_issues: NotRequired[list[IssueRefData] | None]
blocked_by_listed: NotRequired[dict[str, int | None]]   # {"open", "total"} at listing time
sub_issues_listed: NotRequired[dict[str, int | None]]   # {"total", "completed"} at listing time
```

Add `IssueRefData`, `IssueParentData`, `SubIssuesPayloadCounts`, `sub_issues_payload_counts` and `parent_from_issue_api_url` to `__all__`.

## HOW

- Add a private `_raw_payload(issue) -> dict[str, object] | None` that returns `getattr(issue, "_rawData", None)` when it is a dict. Use it in `dependency_summary` (no behaviour change) and in both new helpers, so a MagicMock `_rawData` yields `None` values.
- `sub_issues_payload_counts` reads `raw["sub_issues_summary"]` and accepts ints only, reusing `_count`. Its docstring names the difference from `sub_issues_mixin.sub_issue_total`, which reads the PyGithub attribute and can trigger a lazy GET.
- `issue_to_data` additionally sets `sub_issues_total`, `sub_issues_completed` and `parent` (from `raw.get("parent_issue_url")` when the raw payload is a dict, else `None`). It never sets the list or `*_listed` fields: those belong to the cache.
- Update the `issue_to_data` docstring.

## ALGORITHM

```
parent_from_issue_api_url(url):
    if not isinstance(url, str): return None
    parts = url.rstrip("/").split("/")
    if len(parts) < 4 or parts[-2] != "issues" or not parts[-1].isdigit(): return None
    number = int(parts[-1]); if number <= 0: return None
    return {"repo": f"{parts[-4]}/{parts[-3]}", "number": number}
```

This works for github.com (`https://api.github.com/repos/o/r/issues/5`) and GHE (`https://ghe/api/v3/repos/o/r/issues/5`).

## DATA

- `sub_issues_payload_counts`: `SubIssuesPayloadCounts(total, completed)`, each `None` when missing or not an int (bool excluded).
- `parent_from_issue_api_url`: `{"repo": "o/r", "number": 5}` or `None`.

## Tests (write first)

- `test_dependency_summary.py`:
  - `sub_issues_payload_counts`: ints; missing key; non-dict summary; bool / str values → `None`; MagicMock `_rawData` → `None`s; no attribute access on the issue beyond `_rawData` (use a real lazy `github.Issue.Issue(..., completed=False)` and assert the requester was not called, as `test_manager_dependencies.py` does).
  - `parent_from_issue_api_url`: github.com URL, GHE URL, trailing slash, `None`, non-str, wrong segment (`.../pulls/5`), non-digit, `0`.
- `test_types.py`:
  - Extend `test_copies_fields` (exact dict) with `sub_issues_total`, `sub_issues_completed` and `parent`; the fixture's `_rawData` gains `sub_issues_summary` and `parent_issue_url`.
  - Add a test that a payload without those keys gives `None` for all three.
- Run the full suite. Any other exact-dict assertion on `issue_to_data` / `get_issue` / `list_issues` output that now fails gets the three new keys added to its expectation.

Suggested commit message: `feat(issues): add link fields and payload helpers to IssueData`
