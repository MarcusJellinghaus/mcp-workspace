# Step 1 — Port mcp_coder's task-tracker parser and its tests

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`).
Port mcp_coder's task-tracker parser into `src/mcp_workspace/workflows/task_tracker.py`,
port its parser tests with import changes only, add the real-tracker guard test for
`_collect_task_status`, and adjust the existing mcp-workspace tests listed below. Write the
tests first, then the module. Read the mcp_coder sources through the `mcp_coder` reference
project (`read_reference_file`). Run pylint, mypy, pytest (`-n auto`), tach, lint-imports,
vulture, ruff and the file-size check; all must pass. One commit.

**Precondition:** `read_reference_file(reference_name="mcp_coder",
file_path="src/mcp_coder/workflow_utils/task_tracker.py")` succeeds. If it does not, write
one line to `pr_info/.blocked.txt` and stop.

## WHERE

- `src/mcp_workspace/workflows/task_tracker.py` — rewritten
- `tests/workflows/test_task_tracker.py` — modified
- `tests/workflows/test_task_tracker_incomplete_tasks.py`, `_parsing.py`, `_scan.py`,
  `_status.py`, `_step.py`, `test_task_tracker_integration.py` — new (ported)
- `tests/checks/test_data/populated_tracker.md` — new (copied verbatim)
- `tests/checks/test_branch_status_task_tracker.py` — new

## Tests (write first)

### 1. Real-tracker guard (`tests/checks/test_branch_status_task_tracker.py`)

Copy mcp_coder's `tests/workflow_utils/test_data/populated_tracker.md` byte for byte into
`tests/checks/test_data/populated_tracker.md`. Test, no mocks:

```
tmp_path/pr_info/steps/step_1.md  ← "step"
tmp_path/pr_info/TASK_TRACKER.md  ← fixture content
status, reason, blocking = _collect_task_status(tmp_path)
assert status == TaskTrackerStatus.INCOMPLETE
assert reason == "33 of 36 tasks complete"
assert blocking is True
```

This passes with both the old and the new parser; it pins that `Tasks=` does not change on
real-format trackers. If it fails on the **old** parser (before the rewrite), write one
line to `pr_info/.blocked.txt` and stop.

### 2. Ported parser tests

Source files in mcp_coder: `tests/workflow_utils/test_task_tracker_incomplete_tasks.py`,
`_parsing.py`, `_scan.py`, `_status.py`, `_step.py`, and `tests/test_integration_task_tracker.py`.
Copy each to `tests/workflows/` (integration test → `test_task_tracker_integration.py`).
Only these changes:

- `mcp_coder.workflow_utils.task_tracker` → `mcp_workspace.workflows.task_tracker`
- `mcp_coder.workflow_utils` (integration test) → `mcp_workspace.workflows.task_tracker`
- `tests.workflow_utils.test_task_tracker` → `tests.workflows.test_task_tracker`
- `_normalize_task_name` → `normalize_task_name`
- the minimum edits pylint / mypy / ruff require in this repo, if any

### 3. `tests/workflows/test_task_tracker.py`

- Merge in mcp_coder's `tests/workflow_utils/test_task_tracker.py`: `MULTI_PHASE_CONTENT`,
  `create_test_tracker_content` (module level — the ported `_parsing` and `_status` tests
  import it from here), `TestTaskInfo`, `TestExceptions`, `TestReadTaskTracker`,
  `TestCreateTestTrackerContent`, `TestMultiPhaseTaskTracker`.
- Delete the existing `TestTaskInfo` (replaced by mcp_coder's) and `TestGetStepProgress`
  (the fixtures have no `###` headers; the ported tests cover header grouping).
- `test_exclude_meta_tasks`: "Step N" names are no longer meta tasks. Assert
  `get_incomplete_tasks(folder, exclude_meta_tasks=True) == ["Step 1: Create Package
  Structure", "Add type hints", "Add docstrings"]` on `with_subtasks.md`.
- `test_task_not_found`: assert `is_task_done("Nonexistent task", folder) is False`.
- Keep everything else unchanged (`TestTaskTrackerStatus`, `TestGetIncompleteTasks`,
  `TestHasIncompleteWork`, `TestGetTaskCounts`, `TestValidateTaskTracker`,
  `TestIsTaskDone`, `TestTaskTrackerTemplate`, the fixture helpers). They must still pass.

## WHAT — module contents (`src/mcp_workspace/workflows/task_tracker.py`)

Copy mcp_coder's module, then apply the listed differences. Keep
`from __future__ import annotations` and `logger = logging.getLogger(__name__)`.

```python
# constants (copied): CHECKBOX_PATTERN, BOLD_PATTERN, ITALIC_PATTERN, LINK_REFERENCE_PATTERN,
# MARKDOWN_LINK_PATTERN, CHECKBOX_REMOVE_PATTERN, WHITESPACE_PATTERN, STEP_HEADER_PATTERN
TASK_TRACKER_TEMPLATE: str            # mcp-workspace's existing text, unchanged

class TaskTrackerError(Exception)
class TaskTrackerFileNotFoundError(TaskTrackerError)
class TaskTrackerSectionNotFoundError(TaskTrackerError)
class TaskTrackerStatus(StrEnum)      # kept: COMPLETE, INCOMPLETE, N_A, ERROR
@dataclass class TaskInfo             # name, is_complete, line_number, indentation_level

def _read_task_tracker(folder_path: str) -> str
def _find_implementation_section(content: str) -> str
def is_task_line(line: str) -> tuple[bool, bool]          # was _is_task_line
def clean_task_name(raw_line: str) -> str                 # was _clean_task_name
def _parse_task_lines(section_content: str) -> list[TaskInfo]
def normalize_task_name(name: str) -> str                 # was _normalize_task_name
def _get_incomplete_tasks(content: str, exclude_meta_tasks: bool = False) -> list[str]
def get_incomplete_tasks(folder_path: str = "pr_info", exclude_meta_tasks: bool = False) -> list[str]
def _scan_steps(content: str) -> list[tuple[int, str, bool]]
def _current_step(content: str) -> tuple[int, int, str] | None
def get_incomplete_tasks_and_step(folder_path: str = "pr_info", exclude_meta_tasks: bool = False
    ) -> tuple[list[str], tuple[int, int, str] | None]
def get_step_states(folder_path: str = "pr_info") -> list[tuple[int, str, bool]]
def has_incomplete_work(folder_path: str = "pr_info") -> bool
def get_task_counts(folder_path: str = "pr_info") -> tuple[int, int]
def get_step_progress(folder_path: str = "pr_info") -> dict[str, dict[str, int | list[str]]]
def _save_step_progress(progress, step_name: str, tasks: list[TaskInfo]) -> None
def is_task_done(task_name: str, folder_path: str = "pr_info") -> bool
def validate_task_tracker(folder_path: str = "pr_info") -> None
```

Differences from mcp_coder's module:

- Rename `_is_task_line`, `_clean_task_name`, `_normalize_task_name` to the public names
  and update their call sites. No `_`-prefixed aliases.
- Add `TaskTrackerStatus` (from the current module, unchanged) and keep this repo's
  `TASK_TRACKER_TEMPLATE` text (do not take mcp_coder's).
- `TaskInfo` docstring: `line_number` is "1-based, counted from the line after the
  section header", not "in the original file".
- `get_step_progress`: copy mcp_coder's positional version unchanged in this step (fixed in
  step 2).
- Docstrings: drop `Examples:` blocks (project rule: no examples in docstrings); keep
  Args / Returns / Raises. Exception messages stay byte-identical:
  - `f"TASK_TRACKER.md not found at {tracker_path}"`
  - `"Implementation Steps or Tasks section not found in TASK_TRACKER.md"`
- Remove the old helpers `_read_tracker_file`, `_find_tasks_section`, `_parse_tasks`,
  `_is_meta_task` and the old `_TASK_PATTERN` / `_TASKS_SECTION_PATTERN` /
  `_SECTION_PATTERN`. The `os` import goes; `Path` is used instead.
- Keep the `DOC502` per-file ignore in `pyproject.toml` as is.

## HOW

- No caller changes: `checks/branch_status.py` imports `TaskTrackerFileNotFoundError`,
  `TaskTrackerSectionNotFoundError`, `TaskTrackerStatus`, `get_task_counts`;
  `branch_status_rendering.py` imports `TaskTrackerStatus`. All stay.
- No `__all__` in the module; all names are module-level and importable.
- Module stays under 750 lines (expected about 650).

## ALGORITHM — `validate_task_tracker` on the new internals

```
content = _read_task_tracker(folder_path)              # file error: mcp_coder's message
section = _find_implementation_section(content)        # section error: mcp_coder's message
if not _parse_task_lines(section):
    raise TaskTrackerError("No tasks found in the Tasks section")
```

## DATA

- `get_task_counts` → `(total, completed)`; `get_incomplete_tasks` → `list[str]` of cleaned
  names; `get_step_states` → `[(number, cleaned_title, done), ...]`;
  `get_incomplete_tasks_and_step` → `(incomplete_names, (n, total_steps, title) | None)`;
  `get_step_progress` → `{header_text: {"total", "completed", "incomplete",
  "incomplete_tasks"}}`.
