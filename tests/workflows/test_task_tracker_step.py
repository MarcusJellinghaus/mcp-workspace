"""Tests for the current-step helpers in task_tracker."""

from pathlib import Path

import pytest

from mcp_workspace.workflows.task_tracker import (
    TaskTrackerFileNotFoundError,
    TaskTrackerSectionNotFoundError,
    _current_step,
    get_incomplete_tasks,
    get_incomplete_tasks_and_step,
)

THREE_STEPS_STEP2_OPEN = """# Task Status Tracker

## Tasks

### Step 1: Add the parser

- [x] Implementation: parser and tests
- [x] Quality checks (pylint, mypy, pytest) — fix all issues
- [x] Prepare git commit message for Step 1

### Step 2: Wire the parser in

- [x] Implementation: call the parser
- [ ] Quality checks (pylint, mypy, pytest) — fix all issues
- [ ] Prepare git commit message for Step 2

### Step 3: Document it

- [ ] Implementation: update docs
- [ ] Prepare git commit message for Step 3

## Pull Request

- [ ] PR review
- [ ] PR summary prepared
"""

ONLY_META_OPEN = """## Tasks

### Step 1: Add the parser

- [x] Implementation: parser and tests
- [ ] Prepare git commit message for Step 1

### Step 2: Wire the parser in

- [ ] Implementation: call the parser

## Pull Request

- [ ] PR review
"""

ALL_STEPS_DONE = """## Tasks

### Step 1: Add the parser

- [x] Implementation: parser and tests
- [x] Prepare git commit message for Step 1

### Step 2: Wire the parser in

- [x] Implementation: call the parser

## Pull Request

- [ ] PR review
- [ ] PR summary prepared
"""

NO_STEP_HEADERS = """## Tasks

- [ ] Implementation: parser and tests
- [ ] Quality checks

## Pull Request

- [ ] PR review
"""


def test_current_step_first_open_step() -> None:
    assert _current_step(THREE_STEPS_STEP2_OPEN) == (2, 3, "Wire the parser in")


def test_current_step_meta_task_counts_as_open() -> None:
    assert _current_step(ONLY_META_OPEN) == (1, 2, "Add the parser")


def test_current_step_none_when_only_pr_tasks_open() -> None:
    assert _current_step(ALL_STEPS_DONE) is None


def test_current_step_none_without_step_headers() -> None:
    assert _current_step(NO_STEP_HEADERS) is None


def test_get_incomplete_tasks_and_step_matches_get_incomplete_tasks(
    tmp_path: Path,
) -> None:
    (tmp_path / "TASK_TRACKER.md").write_text(THREE_STEPS_STEP2_OPEN, encoding="utf-8")

    tasks, step = get_incomplete_tasks_and_step(str(tmp_path), exclude_meta_tasks=True)

    assert tasks == get_incomplete_tasks(str(tmp_path), exclude_meta_tasks=True)
    assert tasks == [
        "Quality checks (pylint, mypy, pytest) — fix all issues",
        "Implementation: update docs",
    ]
    assert step == (2, 3, "Wire the parser in")


def test_get_incomplete_tasks_and_step_missing_file(tmp_path: Path) -> None:
    with pytest.raises(TaskTrackerFileNotFoundError):
        get_incomplete_tasks_and_step(str(tmp_path))


def test_get_incomplete_tasks_and_step_missing_section(tmp_path: Path) -> None:
    (tmp_path / "TASK_TRACKER.md").write_text(
        "# Task Status Tracker\n\nNo tasks here.\n", encoding="utf-8"
    )

    with pytest.raises(TaskTrackerSectionNotFoundError):
        get_incomplete_tasks_and_step(str(tmp_path))
