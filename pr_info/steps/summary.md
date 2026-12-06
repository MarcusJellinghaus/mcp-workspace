# Issue #460 — One task-tracker parser shared with mcp_coder

## Goal

`src/mcp_workspace/workflows/task_tracker.py` adopts the parsing rules of mcp_coder's
`src/mcp_coder/workflow_utils/task_tracker.py` (reference project `mcp_coder`) and gains
the functions only mcp_coder has. mcp_coder (#1615) can then replace its fork with a
re-export without behaviour change. One deliberate fix: `get_step_progress` assigns tasks
to steps by line number instead of by position.

## Architectural / design changes

- **Single parser, mcp_coder's rules.** The module becomes a port of mcp_coder's parser:
  - checkbox: dash optional, extra whitespace allowed;
  - section start: a header (`##` or deeper, case-insensitive) whose text is "Tasks" or
    contains "implementation steps"; the first match wins;
  - section end: only a header whose whole text is "Pull Request"; other `##` headers
    (e.g. `## Phase N:`) continue the section; no Pull Request header → end of file;
  - task names: bold, italic, inline links and trailing `- [file](link)` stripped,
    whitespace collapsed; empty names dropped;
  - meta tasks: "prepare git commit message…", "all … tasks completed";
  - `is_task_done`: case/whitespace-insensitive match, missing task → `False`;
  - `TaskInfo.line_number`: 1-based from the section start;
  - file check: `Path.exists()`; error messages copied exactly.
- **Content-based internals.** Public functions read the file once (`_read_task_tracker`
  → `str`) and pass the content to private helpers that keep mcp_coder's names
  (`_find_implementation_section`, `_parse_task_lines`, `_get_incomplete_tasks`,
  `_scan_steps`, `_current_step`, `_save_step_progress`), so mcp_coder's tests port with
  import changes only. The old line-list helpers (`_read_tracker_file`,
  `_find_tasks_section`, `_parse_tasks`, `_is_meta_task`) are removed.
- **New public API:** `get_incomplete_tasks_and_step`, `get_step_states`,
  `STEP_HEADER_PATTERN`, and the classifier helpers made public: `is_task_line`,
  `clean_task_name`, `normalize_task_name` (no `_`-prefixed aliases).
- **Kept upstream-only names:** `TaskTrackerStatus`, `TaskInfo`, `TaskTrackerError`,
  `TaskTrackerFileNotFoundError`, `TaskTrackerSectionNotFoundError`,
  `TASK_TRACKER_TEMPLATE` (this repo's text, unchanged), `validate_task_tracker`
  (contract unchanged, body on the new internals).
- **`get_step_progress` alignment fix (step 2).** Each parsed task goes to the nearest
  preceding header starting with `###` (incl. `####`), by line number. Tasks before the
  first such header belong to no step; `## Phase N:` headers neither start nor end a step;
  steps without tasks are dropped; duplicate header text → last wins. Output on
  real-format trackers is unchanged.
- **Consumer unchanged.** `checks/branch_status.py` `_collect_task_status` keeps calling
  `get_task_counts` and catching the same exception types. Counts on real-format trackers
  do not change (pinned by a new test on mcp_coder's `populated_tracker.md`: 36 total, 33
  done).
- No new dependencies; tach / import-linter layering unchanged (`mcp_workspace.workflows`
  still depends on nothing).

## Files

### Modified
- `src/mcp_workspace/workflows/task_tracker.py` — ported parser (steps 1 and 2).
- `tests/workflows/test_task_tracker.py` — merged with mcp_coder's
  `tests/workflow_utils/test_task_tracker.py`; superseded tests removed; two tests
  adjusted to the adopted rules.

### Created
- `tests/workflows/test_task_tracker_incomplete_tasks.py` (ported)
- `tests/workflows/test_task_tracker_parsing.py` (ported)
- `tests/workflows/test_task_tracker_scan.py` (ported)
- `tests/workflows/test_task_tracker_status.py` (ported)
- `tests/workflows/test_task_tracker_step.py` (ported)
- `tests/workflows/test_task_tracker_integration.py` (ported from mcp_coder's
  `tests/test_integration_task_tracker.py`)
- `tests/checks/test_data/populated_tracker.md` (copied from mcp_coder's
  `tests/workflow_utils/test_data/populated_tracker.md`)
- `tests/checks/test_branch_status_task_tracker.py` — unmocked `_collect_task_status`
  on the real-format tracker
- `tests/workflows/test_task_tracker_step_progress.py` — alignment-fix tests (step 2)

### Not changed
- `src/mcp_workspace/checks/branch_status.py`, `branch_status_rendering.py`
- Existing fixtures in `tests/workflows/test_data/`
- `pr_info/TASK_TRACKER.md`

## Steps

1. Port mcp_coder's parser, its tests and a real-tracker `Tasks=` guard (one commit).
2. Fix `get_step_progress` alignment by line number, with tests (one commit).
