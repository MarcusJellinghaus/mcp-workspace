# Step 2 — `get_step_progress`: assign tasks to steps by line number

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_2.md`).
Replace the positional task-to-header pairing in `get_step_progress`
(`src/mcp_workspace/workflows/task_tracker.py`) with assignment by line number. Write the
tests in `tests/workflows/test_task_tracker_step_progress.py` first and see the
misalignment tests fail, then fix the function. All tests ported in step 1 must keep
passing unchanged. Run pylint, mypy, pytest (`-n auto`), tach, lint-imports, vulture, ruff
and the file-size check; all must pass. One commit.

**Precondition:** step 1 is committed (`get_step_states` exists in
`mcp_workspace.workflows.task_tracker`). If not, write one line to `pr_info/.blocked.txt`
and stop.

## WHERE

- `src/mcp_workspace/workflows/task_tracker.py` — `get_step_progress` only
- `tests/workflows/test_task_tracker_step_progress.py` — new

## Tests (write first)

Each test writes `TASK_TRACKER.md` into `tmp_path` and calls `get_step_progress`
(and `get_task_counts` where stated). Use `pytest.mark.parametrize` for the variants.

1. **Checkbox before the first step** — parametrized prefix, placed between `## Tasks` and
   `### Step 1: A`:
   - `- [ ] Stray`
   - a multi-line HTML comment containing `- [ ] Stray`, e.g.
     `<!--\n- [ ] Stray\n-->`

   Tracker body after the prefix:
   ```
   ### Step 1: A
   - [x] A1
   ### Step 2: B
   - [ ] B1
   ## Pull Request
   - [ ] PR review
   ```
   Expected: `{"Step 1: A": {total 1, completed 1, incomplete 0, incomplete_tasks []},
   "Step 2: B": {total 1, completed 0, incomplete 1, incomplete_tasks ["B1"]}}` —
   "Stray" belongs to no step.

2. **Empty-named checkbox inside a step** — parametrized line `- [ ]` and
   `- [ ] - [file.md](steps/file.md)`, placed after `- [x] A1` in Step 1 of the body
   above (no prefix). Expected: same dict as test 1, and `get_task_counts == (2, 1)`
   (the empty-named checkbox is not a task).

3. **`## Phase N:` header continues the step**:
   ```
   ## Tasks
   ### Step 1: A
   - [x] A1
   ## Phase 2: Review fixes
   - [ ] A2
   ### Step 2: B
   - [ ] B1
   ## Pull Request
   - [ ] PR review
   ```
   Expected: `"Step 1: A"` has total 2, incomplete_tasks `["A2"]`; `"Step 2: B"` has
   total 1; no key for the Phase header.

Tests 1 and 2 fail before the fix (tasks shift into the wrong step); test 3 passes before
and after.

## WHAT

```python
def get_step_progress(
    folder_path: str = "pr_info",
) -> dict[str, dict[str, int | list[str]]]
```

Signature, return shape and `_save_step_progress` unchanged. Update the docstring: tasks
belong to the nearest preceding `###`-or-deeper header; tasks before the first header
belong to no step; steps without tasks are omitted.

## HOW

- Uses `_read_task_tracker`, `_find_implementation_section`, `_parse_task_lines` (the same
  tasks `get_task_counts` counts) and `_save_step_progress`.
- `TaskInfo.line_number` and header line numbers both count 1-based from the section
  start (`enumerate(section.split("\n"), start=1)`), so they compare directly.
- `bisect` from the standard library for the nearest-header lookup.

## ALGORITHM

```
section = _find_implementation_section(_read_task_tracker(folder_path))
headers = [(n, line.strip().lstrip("#").strip()) for n, line in enumerate(section.split("\n"), start=1)
           if line.strip().startswith("###")]
grouped = [[] for _ in headers]; header_lines = [n for n, _ in headers]
for task in _parse_task_lines(section):
    i = bisect.bisect_left(header_lines, task.line_number) - 1
    if i >= 0: grouped[i].append(task)
progress = {}
for (_, name), tasks in zip(headers, grouped):
    if name and tasks: _save_step_progress(progress, name, tasks)   # later duplicate overwrites
return progress
```

The `name and tasks` guard matches mcp_coder: a bare `###` header ends the previous step
and its tasks are not reported; a step without tasks is omitted and does not overwrite an
earlier step of the same name.

## DATA

`{header_text: {"total": int, "completed": int, "incomplete": int,
"incomplete_tasks": list[str]}}`, keys in first-appearance order of their header text.
