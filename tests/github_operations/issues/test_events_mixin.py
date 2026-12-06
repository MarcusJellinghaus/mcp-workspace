"""Unit tests for IssueManager event operations with mocked dependencies."""

from datetime import datetime
from unittest.mock import MagicMock, Mock

import pytest
from github import Consts
from github.GithubException import GithubException
from github.IssueEvent import IssueEvent

from mcp_workspace.github_operations import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import (
    IssueEventType,
    IssueManager,
    events_mixin,
)

from .._issue_test_helpers import make_mock_issue


@pytest.fixture
def list_events(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Replace the events request helper; its return value is the event list."""
    mock = Mock(return_value=[])
    monkeypatch.setattr(events_mixin, "_list_issue_events", mock)
    return mock


def _make_event(
    name: str,
    day: int,
    label: str | None = None,
    actor: str | None = "alice",
) -> MagicMock:
    event = MagicMock()
    event.event = name
    event.created_at = datetime(2023, 1, day)
    if label is not None:
        event.label.name = label
    if actor is None:
        event.actor = None
    else:
        event.actor.login = actor
    return event


class TestIssueManagerEvents:
    """Unit tests for IssueManager event and timeline operations with mocked dependencies."""

    def test_get_issue_events_success(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        """Test successful issue events retrieval."""
        issue_number = 1
        mock_issue = make_mock_issue(issue_number)
        mock_event1 = MagicMock()
        mock_event1.event = "labeled"
        mock_event1.created_at = datetime(2023, 1, 1)
        mock_event2 = MagicMock()
        mock_event2.event = "closed"
        mock_event2.created_at = datetime(2023, 1, 2)

        mock_issue_manager._repository.get_issue.return_value = mock_issue
        list_events.return_value = [mock_event1, mock_event2]

        result = mock_issue_manager.get_issue_events(issue_number)

        assert len(result) == 2
        assert result[0]["event"] == "labeled"
        assert result[1]["event"] == "closed"

    def test_get_issue_events_invalid_issue_number(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test getting events with invalid issue number."""
        with pytest.raises(ValueError, match="Issue number must be a positive integer"):
            mock_issue_manager.get_issue_events(0)

    def test_get_issue_events_filter_label_events(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        """Test filtering for labeled events only."""
        issue_number = 1
        mock_issue = make_mock_issue(issue_number)
        mock_labeled_event = MagicMock()
        mock_labeled_event.event = "labeled"
        mock_labeled_event.label = MagicMock()
        mock_labeled_event.label.name = "bug"
        mock_closed_event = MagicMock()
        mock_closed_event.event = "closed"

        mock_issue_manager._repository.get_issue.return_value = mock_issue
        list_events.return_value = [mock_labeled_event, mock_closed_event]

        result = mock_issue_manager.get_issue_events(
            issue_number, event_type=IssueEventType.LABELED
        )

        assert len(result) == 1
        assert result[0]["event"] == "labeled"

    def test_get_issue_events_api_error_raises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test that API errors are raised when getting events."""
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            500, {"message": "Internal server error"}, None
        )

        with pytest.raises(GithubException):
            mock_issue_manager.get_issue_events(1)

    def test_get_issue_events_filter_unlabeled(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        """Test filtering for unlabeled events."""
        issue_number = 1
        mock_issue = make_mock_issue(issue_number)
        mock_unlabeled_event = MagicMock()
        mock_unlabeled_event.event = "unlabeled"
        mock_unlabeled_event.label = MagicMock()
        mock_unlabeled_event.label.name = "bug"
        mock_labeled_event = MagicMock()
        mock_labeled_event.event = "labeled"

        mock_issue_manager._repository.get_issue.return_value = mock_issue
        list_events.return_value = [mock_unlabeled_event, mock_labeled_event]

        result = mock_issue_manager.get_issue_events(
            issue_number, event_type=IssueEventType.UNLABELED
        )

        assert len(result) == 1
        assert result[0]["event"] == "unlabeled"

    def test_get_issue_events_empty_events(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        """Test getting events from issue with no events."""
        issue_number = 1
        mock_issue = make_mock_issue(issue_number)

        mock_issue_manager._repository.get_issue.return_value = mock_issue
        list_events.return_value = []

        result = mock_issue_manager.get_issue_events(issue_number)

        assert len(result) == 0

    def test_get_issue_events_transferred_issue_raises(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        """The routed events fetch raises before reading the other repository."""
        transferred = make_mock_issue(220, repo_full_name="test/other-repo")
        mock_issue_manager._repository.get_issue.return_value = transferred

        with pytest.raises(
            IssueIdentityMismatchError, match="was transferred to test/other-repo#220"
        ):
            mock_issue_manager.get_issue_events(72)

        list_events.assert_not_called()


class TestEventTypes:
    """Several event types in one call through ``event_types``."""

    def test_filters_to_requested_types_in_api_order(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        mock_issue_manager._repository.get_issue.return_value = make_mock_issue(1)
        list_events.return_value = [
            _make_event("labeled", 1, label="bug"),
            _make_event("assigned", 2),
            _make_event("unlabeled", 3, label="bug"),
            _make_event("commented", 4),
            _make_event("closed", 5, actor=None),
            _make_event("reopened", 6, actor="bob"),
        ]

        result = mock_issue_manager.get_issue_events(
            1,
            event_types=[
                IssueEventType.LABELED,
                IssueEventType.UNLABELED,
                IssueEventType.CLOSED,
                IssueEventType.REOPENED,
            ],
        )

        assert result == [
            {
                "event": "labeled",
                "label": "bug",
                "created_at": datetime(2023, 1, 1).isoformat(),
                "actor": "alice",
            },
            {
                "event": "unlabeled",
                "label": "bug",
                "created_at": datetime(2023, 1, 3).isoformat(),
                "actor": "alice",
            },
            {
                "event": "closed",
                "label": None,
                "created_at": datetime(2023, 1, 5).isoformat(),
                "actor": None,
            },
            {
                "event": "reopened",
                "label": None,
                "created_at": datetime(2023, 1, 6).isoformat(),
                "actor": "bob",
            },
        ]

    def test_event_type_and_event_types_raises(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        with pytest.raises(ValueError, match="not both"):
            mock_issue_manager.get_issue_events(
                1,
                event_type=IssueEventType.LABELED,
                event_types=[IssueEventType.CLOSED],
            )
        mock_issue_manager._repository.get_issue.assert_not_called()
        list_events.assert_not_called()

    def test_empty_event_types_raises(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        get_repository = Mock()
        mock_issue_manager._get_repository = get_repository  # type: ignore[method-assign]
        with pytest.raises(ValueError, match="must not be empty"):
            mock_issue_manager.get_issue_events(1, event_types=[])
        get_repository.assert_not_called()
        list_events.assert_not_called()

    def test_repository_unavailable_raises_for_event_types(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        mock_issue_manager._get_repository = Mock(return_value=None)  # type: ignore[method-assign]
        mock_issue_manager._last_repository_error = "boom"
        with pytest.raises(RuntimeError, match="boom"):
            mock_issue_manager.get_issue_events(1, event_types=[IssueEventType.LABELED])
        list_events.assert_not_called()

    def test_repository_unavailable_single_type_returns_empty(
        self, mock_issue_manager: IssueManager, list_events: Mock
    ) -> None:
        mock_issue_manager._get_repository = Mock(return_value=None)  # type: ignore[method-assign]
        mock_issue_manager._last_repository_error = "boom"
        assert (
            mock_issue_manager.get_issue_events(1, event_type=IssueEventType.LABELED)
            == []
        )
        list_events.assert_not_called()


class TestListIssueEvents:
    """The events request: issue events endpoint, 100 per page."""

    def test_builds_paginated_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        paginated = Mock()
        monkeypatch.setattr(events_mixin, "PaginatedList", paginated)
        manager = Mock()
        issue = Mock()
        issue.url = "https://api.github.com/repos/o/r/issues/7"

        result = events_mixin._list_issue_events(manager, issue)

        assert result is paginated.return_value
        paginated.assert_called_once_with(
            IssueEvent,
            manager._github_client.requester,
            "https://api.github.com/repos/o/r/issues/7/events",
            {"per_page": 100},
            headers={"Accept": Consts.mediaTypeLockReasonPreview},
        )
