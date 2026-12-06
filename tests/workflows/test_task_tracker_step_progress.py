"""Tests for get_step_progress: tasks are assigned to steps by line number."""

from pathlib import Path

import pytest

from mcp_workspace.workflows.task_tracker import get_step_progress, get_task_counts

STEP_A_LINE = "### Step 1: A\n- [x] A1\n"
STEPS_BODY = """### Step 2: B
- [ ] B1
## Pull Request
- [ ] PR review
"""

EXPECTED_PROGRESS = {
    "Step 1: A": {
        "total": 1,
        "completed": 1,
        "incomplete": 0,
        "incomplete_tasks": [],
    },
    "Step 2: B": {
        "total": 1,
        "completed": 0,
        "incomplete": 1,
        "incomplete_tasks": ["B1"],
    },
}


def _write_tracker(tmp_path: Path, content: str) -> str:
    (tmp_path / "TASK_TRACKER.md").write_text(content, encoding="utf-8")
    return str(tmp_path)


@pytest.mark.parametrize(
    "prefix",
    [
        "- [ ] Stray\n",
        "<!--\n- [ ] Stray\n-->\n",
    ],
    ids=["plain-checkbox", "html-comment"],
)
def test_checkbox_before_first_step_belongs_to_no_step(
    tmp_path: Path, prefix: str
) -> None:
    folder = _write_tracker(tmp_path, "## Tasks\n" + prefix + STEP_A_LINE + STEPS_BODY)

    assert get_step_progress(folder) == EXPECTED_PROGRESS


@pytest.mark.parametrize(
    "empty_line",
    [
        "- [ ]\n",
        "- [ ] - [file.md](steps/file.md)\n",
    ],
    ids=["bare-checkbox", "link-only"],
)
def test_empty_named_checkbox_is_not_a_task(tmp_path: Path, empty_line: str) -> None:
    folder = _write_tracker(
        tmp_path, "## Tasks\n" + STEP_A_LINE + empty_line + STEPS_BODY
    )

    assert get_step_progress(folder) == EXPECTED_PROGRESS
    assert get_task_counts(folder) == (2, 1)


def test_phase_header_continues_the_step(tmp_path: Path) -> None:
    folder = _write_tracker(
        tmp_path,
        """## Tasks
### Step 1: A
- [x] A1
## Phase 2: Review fixes
- [ ] A2
### Step 2: B
- [ ] B1
## Pull Request
- [ ] PR review
""",
    )

    progress = get_step_progress(folder)

    assert list(progress) == ["Step 1: A", "Step 2: B"]
    assert progress["Step 1: A"]["total"] == 2
    assert progress["Step 1: A"]["incomplete_tasks"] == ["A2"]
    assert progress["Step 2: B"]["total"] == 1


def test_duplicate_header_text_last_step_with_tasks_wins(tmp_path: Path) -> None:
    folder = _write_tracker(
        tmp_path,
        """## Tasks
### Step 1: Same
- [x] First1
- [x] First2
### Step 2: Other
- [x] O1
### Step 1: Same
- [ ] Second1
### Step 1: Same
## Pull Request
- [ ] PR review
""",
    )

    progress = get_step_progress(folder)

    assert list(progress) == ["Step 1: Same", "Step 2: Other"]
    assert progress["Step 1: Same"] == {
        "total": 1,
        "completed": 0,
        "incomplete": 1,
        "incomplete_tasks": ["Second1"],
    }
