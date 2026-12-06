"""Integration test for get_issue_events(event_types=...) against the GitHub API.

Requires GITHUB_TOKEN and GITHUB_TEST_REPO_URL (or the config file equivalents);
skipped otherwise.
"""

import datetime
import time
from collections.abc import Generator
from typing import TYPE_CHECKING

import pytest

from mcp_workspace.github_operations.issues import (
    EventData,
    IssueEventType,
    IssueManager,
)
from mcp_workspace.github_operations.labels_manager import LabelsManager

if TYPE_CHECKING:
    from tests.conftest import GitHubTestSetup

pytestmark = pytest.mark.github_integration

_LABEL = "test"
_TIMELINE_TYPES = [
    IssueEventType.LABELED,
    IssueEventType.UNLABELED,
    IssueEventType.CLOSED,
    IssueEventType.REOPENED,
]
_EXPECTED = ["labeled", "unlabeled", "closed", "reopened"]


@pytest.fixture
def issue_manager(
    github_test_setup: "GitHubTestSetup",
) -> Generator[IssueManager, None, None]:
    """IssueManager for the integration repo, with the label "test" present."""
    from tests.conftest import create_github_manager

    try:
        labels = create_github_manager(LabelsManager, github_test_setup)
        if not labels.get_label(_LABEL):
            labels.create_label(_LABEL, "ededed", "Integration test marker")
        manager = create_github_manager(IssueManager, github_test_setup)
    except Exception as e:  # pylint: disable=broad-exception-caught
        pytest.skip(f"Failed to create IssueManager: {e}")
    yield manager


def _poll_timeline(manager: IssueManager, number: int) -> list[EventData]:
    """Read the timeline until all expected events show up (the API can lag)."""
    events: list[EventData] = []
    for _ in range(10):
        events = manager.get_issue_events(number, event_types=_TIMELINE_TYPES)
        if set(_EXPECTED) <= {e["event"] for e in events}:
            return events
        time.sleep(1)
    pytest.fail(f"Timeline incomplete after polling: {events}")


def test_label_timeline_oldest_first(issue_manager: IssueManager) -> None:
    """labeled → unlabeled → closed → reopened come back in that order."""
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    created = issue_manager.create_issue(
        title=f"Integration Test - Label Timeline - {timestamp}",
        body="Label timeline test for get_issue_events(event_types=...).",
        labels=[_LABEL],
    )
    assert created["number"] > 0, "Expected issue creation to return data"
    number = created["number"]
    try:
        issue_manager.remove_labels(number, _LABEL)
        issue_manager.close_issue(number)
        issue_manager.reopen_issue(number)

        events = _poll_timeline(issue_manager, number)

        assert [e["event"] for e in events] == _EXPECTED
        created_at = [e["created_at"] for e in events]
        assert created_at == sorted(created_at)
        assert events[0]["label"] == _LABEL
        assert events[1]["label"] == _LABEL
    finally:
        issue_manager.close_issue(number)
