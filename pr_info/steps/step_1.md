# Step 1 — Manager-building base-branch detection in `github_operations`

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_1.md`), then implement
> Step 1 with TDD: write the tests first (they fail on import), then the module and the export,
> then the release note. Do not change `src/mcp_workspace/git_operations/base_branch.py`,
> `tach.toml` or `.importlinter`. Run format, pylint, mypy, pytest (`-n auto`), ruff, tach and
> lint-imports; all must pass. Produce exactly one commit.

## WHERE

| Action | Path |
|--------|------|
| Create | `tests/github_operations/test_base_branch.py` |
| Modify | `tests/github_operations/test_package_exports.py` |
| Create | `src/mcp_workspace/github_operations/base_branch.py` |
| Modify | `src/mcp_workspace/github_operations/__init__.py` |
| Modify | `docs/release-notes.md` |

## WHAT

`src/mcp_workspace/github_operations/base_branch.py`:

```python
def detect_base_branch_with_source(
    project_dir: Path,
    current_branch: str | None = None,
    issue_data: IssueData | None = None,
) -> tuple[str, BaseBranchSource] | None: ...

def detect_base_branch(
    project_dir: Path,
    current_branch: str | None = None,
    issue_data: IssueData | None = None,
) -> str | None: ...

def _build_managers(
    project_dir: Path, current_branch: str, issue_data: IssueData | None
) -> tuple[PullRequestManager | None, IssueManager | None]: ...
```

## HOW

Imports in the new module:

```python
from mcp_workspace.git_operations.base_branch import BaseBranchSource
from mcp_workspace.git_operations.base_branch import (
    detect_base_branch_with_source as _low_level_detect_with_source,
)
from mcp_workspace.git_operations.branch_queries import (
    extract_issue_number_from_branch,
    get_current_branch_name,
)
from .issues import IssueData, IssueManager
from .pr_manager import PullRequestManager
```

`github_operations/__init__.py`: add
`from .base_branch import detect_base_branch, detect_base_branch_with_source` and both names to
`__all__` (alphabetical). Do **not** export `BaseBranchSource`.

Logging: `logger = logging.getLogger(__name__)`, `%s`-style (`logger.debug("PR manager unavailable: %s", e)`).
Each manager build uses `except Exception as e:  # pylint: disable=broad-exception-caught`.

Docstrings (module + both public functions) must say:
- this package builds the GitHub managers from `project_dir`; the same-named functions in
  `git_operations` do not (they skip the issue/PR steps without managers);
- detection order: issue `### Base Branch` → PR base → merge-base (origin probe) → default branch;
- a malformed Base Branch section is skipped and detection falls back; for caller-supplied
  `issue_data` this relies on every `IssueData` producer setting `base_branch=None` when
  `base_branch_error` is set;
- the issue is fetched via `IssueManager.get_issue`, so Base Branch trust rules apply.

## ALGORITHM

```
detect_base_branch_with_source(project_dir, current_branch, issue_data):
    if current_branch is None: current_branch = get_current_branch_name(project_dir)
    if current_branch is None: return None                      # detached HEAD
    pr_manager, issue_manager = _build_managers(project_dir, current_branch, issue_data)
    return _low_level_detect_with_source(project_dir, current_branch=current_branch,
        issue_data=issue_data, pr_manager=pr_manager, issue_manager=issue_manager)

_build_managers: try PullRequestManager(project_dir) except → None (debug log)
    if issue_data is None and extract_issue_number_from_branch(branch) is not None:
        try IssueManager(project_dir=project_dir) except → None (debug log)

detect_base_branch: result = detect_base_branch_with_source(...); return result[0] if result else None
```

## DATA

- `detect_base_branch_with_source` → `(branch_name, BaseBranchSource)` or `None`.
- `detect_base_branch` → branch name or `None`.
- `_build_managers` → `(PullRequestManager | None, IssueManager | None)`.

## Tests (write first)

`tests/github_operations/test_base_branch.py` — run the **real** low-level function; mock only
managers and git helpers.

Fixture `mocks` patches:
- in `mcp_workspace.github_operations.base_branch`: `get_current_branch_name` (returns
  `"123-feature"`), `PullRequestManager`, `IssueManager`;
- in `mcp_workspace.git_operations.base_branch`: `detect_parent_branch_via_merge_base`
  (default `None`), `get_default_branch_name` (default `None`), `remote_branch_exists`
  (`False`, so the origin probe is skipped).

Do not patch `get_current_branch_name` in `git_operations.base_branch`: the new module always
passes a resolved branch. Build `IssueData` with a local helper like `_issue(...)` in
`tests/git_operations/test_base_branch_source.py`; PR manager mock:
`find_pull_request_by_head.return_value = [{"base_branch": ..., "number": 7}]` or `[]`.

Tests (parametrize where listed):
1. `test_detection_order` — parametrized: issue base set → `("feature/v2", ISSUE)`; no issue base,
   PR base → `PR`; no PR, merge-base → `MERGE_BASE`; no merge-base, default → `DEFAULT`;
   nothing → `None`. Called **without** `current_branch` (covers auto-detection). Assert
   `PullRequestManager` called with `PROJECT_DIR`, `IssueManager` with `project_dir=PROJECT_DIR`,
   `get_issue` with `123`.
2. `test_manager_failure_does_not_cancel_other` — parametrized: PR class raises `ValueError` →
   issue result still returned; issue class raises `ValueError` → PR result still returned;
   both raise (no token) → merge-base result, and with merge-base `None` → default branch.
3. `test_issue_manager_not_built` — parametrized: `issue_data` given (its `base_branch` wins,
   source `ISSUE`); branch `"feature-x"` (PR result returned). Assert `IssueManager` not called.
4. `test_detached_head_returns_none` — `get_current_branch_name` → `None`; result `None`; no
   manager class called.
5. `test_malformed_base_branch_falls_back` — parametrized: fetched issue (`get_issue` returns
   `_issue(base_branch="feature/v2", base_branch_error="...")`), so the test fails if
   `base_branch` is used despite the error; passed-in `issue_data` with `base_branch_error` set
   and no `base_branch`. Both → PR base, source `PR`.
6. `test_detect_base_branch_returns_name_only` — returns the name; returns `None` when nothing
   is found.

`tests/github_operations/test_package_exports.py` — add one test: both names importable from
`mcp_workspace.github_operations`, in `__all__`, and `is not` the
`mcp_workspace.git_operations.base_branch` objects.

## Release note

New top entry in `docs/release-notes.md`:

```markdown
## Next minor release — base-branch detection that builds its own managers (#458)

- New `detect_base_branch(project_dir, current_branch=None, issue_data=None) -> str | None` and `detect_base_branch_with_source(...) -> tuple[str, BaseBranchSource] | None`, exported from `github_operations`. They build `PullRequestManager` / `IssueManager` from `project_dir` (a manager that can't be built, e.g. no token, is skipped) and run the `git_operations` detection: issue Base Branch → PR base → merge-base → default branch.
- A malformed Base Branch section is skipped and detection falls back, unlike the `get_base_branch` tool, which errors.
- `git_operations.detect_base_branch*` are unchanged; `BaseBranchSource` stays in `git_operations`.
```

## Checks / precondition

Run `run_format_code`, then pylint, mypy, pytest (`extra_args=["-n", "auto"]`), ruff, tach,
lint-imports. If tach or lint-imports reject `github_operations.base_branch` importing
`git_operations` and passing would need a `tach.toml` / `.importlinter` change, write one line
to `pr_info/.blocked.txt` and stop.

Commit message: `feat(github_operations): base-branch detection that builds its own managers (#458)`.
