"""Tests for the step scan of task_tracker: titles and done states."""

from pathlib import Path

import pytest

from mcp_workspace.workflows.task_tracker import (
    TaskTrackerFileNotFoundError,
    TaskTrackerSectionNotFoundError,
    _scan_steps,
    get_incomplete_tasks_and_step,
    get_step_states,
)

MIXED_STATES = """# Task Status Tracker

## Tasks

### Step 1: Setup

- [x] Implementation (tests + production code)
- [x] Quality checks — fix all issues
- [x] Commit message prepared

### Step 2: **Bold** and *italic* [link](x.md)

- [x] Implementation (tests + production code)
- [ ] Prepare git commit message for Step 2

### Step 3: `parseRule` and the gate

See [step_3.md](./steps/step_3.md)

### Step 4: Document it

- [ ] Implementation: update docs

## Pull Request

- [ ] PR review
"""

ALL_DONE = """## Tasks

### Step 1: Setup

- [x] Implementation

### Step 2: Wire it in

- [x] Implementation

## Pull Request

- [ ] PR review
"""


def _write(tmp_path: Path, content: str) -> str:
    (tmp_path / "TASK_TRACKER.md").write_text(content, encoding="utf-8")
    return str(tmp_path)


def test_scan_steps_cleans_title_and_keeps_backticks() -> None:
    titles = [title for _, title, _ in _scan_steps(MIXED_STATES)]

    assert titles == [
        "Setup",
        "Bold and italic link",
        "`parseRule` and the gate",
        "Document it",
    ]


def test_scan_steps_done_flags() -> None:
    # Step 1 all [x]; step 2 an open meta task; step 3 no boxes; step 4 open
    assert [(n, done) for n, _, done in _scan_steps(MIXED_STATES)] == [
        (1, True),
        (2, False),
        (3, True),
        (4, False),
    ]


def test_scan_steps_ignores_pull_request_boxes() -> None:
    assert _scan_steps(ALL_DONE) == [(1, "Setup", True), (2, "Wire it in", True)]


def test_get_incomplete_tasks_and_step_returns_current_title(tmp_path: Path) -> None:
    folder = _write(tmp_path, MIXED_STATES)

    tasks, step = get_incomplete_tasks_and_step(folder, exclude_meta_tasks=True)

    assert tasks == ["Implementation: update docs"]
    assert step == (2, 4, "Bold and italic link")


def test_get_incomplete_tasks_and_step_none_when_all_steps_done(
    tmp_path: Path,
) -> None:
    folder = _write(tmp_path, ALL_DONE)

    _, step = get_incomplete_tasks_and_step(folder)

    assert step is None


def test_get_step_states_reads_tracker(tmp_path: Path) -> None:
    folder = _write(tmp_path, ALL_DONE)

    assert get_step_states(folder) == [(1, "Setup", True), (2, "Wire it in", True)]


def test_get_step_states_missing_file(tmp_path: Path) -> None:
    with pytest.raises(TaskTrackerFileNotFoundError):
        get_step_states(str(tmp_path))


def test_get_step_states_missing_section(tmp_path: Path) -> None:
    folder = _write(tmp_path, "# Task Status Tracker\n\nNo tasks here.\n")

    with pytest.raises(TaskTrackerSectionNotFoundError):
        get_step_states(folder)
