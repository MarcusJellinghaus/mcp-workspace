"""Unmocked task tracker status on a real-format TASK_TRACKER.md."""

from pathlib import Path

from mcp_workspace.checks.branch_status import _collect_task_status
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

POPULATED_TRACKER = Path(__file__).parent / "test_data" / "populated_tracker.md"


def test_collect_task_status_on_populated_tracker(tmp_path: Path) -> None:
    """Counts on a real-format tracker: 36 tasks, 33 done, PR tasks excluded."""
    steps_dir = tmp_path / "pr_info" / "steps"
    steps_dir.mkdir(parents=True)
    (steps_dir / "step_1.md").write_text("step", encoding="utf-8")
    (tmp_path / "pr_info" / "TASK_TRACKER.md").write_bytes(
        POPULATED_TRACKER.read_bytes()
    )

    status, reason, blocking = _collect_task_status(tmp_path)

    assert status == TaskTrackerStatus.INCOMPLETE
    assert reason == "33 of 36 tasks complete"
    assert blocking is True
