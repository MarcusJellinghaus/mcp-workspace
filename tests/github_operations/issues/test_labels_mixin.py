"""Unit tests for IssueManager label operations with mocked dependencies."""

import logging
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import IssueManager

from .._issue_test_helpers import make_mock_issue


class TestIssueManagerLabels:
    """Unit tests for IssueManager label operations with mocked dependencies."""

    def test_add_labels_success(self, mock_issue_manager: IssueManager) -> None:
        """Test successful label addition."""
        issue_number = 1
        labels = ["bug", "enhancement"]
        mock_issue = make_mock_issue(issue_number)

        mock_issue_manager._repository.get_issue.return_value = mock_issue

        mock_issue_manager.add_labels(issue_number, *labels)

        mock_issue.add_to_labels.assert_called_once_with(*labels)

    def test_add_labels_single_label(self, mock_issue_manager: IssueManager) -> None:
        """Test adding a single label."""
        issue_number = 1
        labels = ["bug"]
        mock_issue = make_mock_issue(issue_number)

        mock_issue_manager._repository.get_issue.return_value = mock_issue

        mock_issue_manager.add_labels(issue_number, *labels)

        mock_issue.add_to_labels.assert_called_once_with(*labels)

    def test_set_labels_transferred_does_not_write(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """The guard fires before any label write reaches the other repository."""
        mock_issue = make_mock_issue(220, repo_full_name="test/other-repo")
        mock_issue_manager._repository.get_issue.return_value = mock_issue

        with pytest.raises(IssueIdentityMismatchError):
            mock_issue_manager.set_labels(72, "bug")

        mock_issue.set_labels.assert_not_called()

    def test_add_labels_invalid_issue_number(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test adding labels with invalid issue number."""
        with pytest.raises(ValueError, match="Issue number must be a positive integer"):
            mock_issue_manager.add_labels(0, "bug")

    def test_add_labels_no_labels_provided(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test that empty labels list raises ValueError."""
        with pytest.raises(ValueError, match="At least one label must be provided"):
            mock_issue_manager.add_labels(1)

    def test_add_labels_auth_error_raises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test that authentication errors are raised when adding labels."""
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            401, {"message": "Bad credentials"}, None
        )

        with pytest.raises(GithubException):
            mock_issue_manager.add_labels(1, "bug")

    def test_remove_labels_success(self, mock_issue_manager: IssueManager) -> None:
        """Test successful label removal."""
        issue_number = 1
        labels = ["bug", "enhancement"]
        mock_issue = make_mock_issue(issue_number)

        mock_issue_manager._repository.get_issue.return_value = mock_issue

        mock_issue_manager.remove_labels(issue_number, *labels)

        mock_issue.remove_from_labels.assert_called_once_with(*labels)

    def test_remove_labels_single_label(self, mock_issue_manager: IssueManager) -> None:
        """Test removing a single label."""
        issue_number = 1
        labels = ["bug"]
        mock_issue = make_mock_issue(issue_number)

        mock_issue_manager._repository.get_issue.return_value = mock_issue

        mock_issue_manager.remove_labels(issue_number, *labels)

        mock_issue.remove_from_labels.assert_called_once_with(*labels)

    def test_remove_labels_invalid_issue_number(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test removing labels with invalid issue number."""
        with pytest.raises(ValueError, match="Issue number must be a positive integer"):
            mock_issue_manager.remove_labels(0, "bug")

    def test_remove_labels_no_labels_provided(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test that empty labels list raises ValueError."""
        with pytest.raises(ValueError, match="At least one label must be provided"):
            mock_issue_manager.remove_labels(1)

    def test_remove_labels_auth_error_raises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test that authentication errors are raised when removing labels."""
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            401, {"message": "Bad credentials"}, None
        )

        with pytest.raises(GithubException):
            mock_issue_manager.remove_labels(1, "bug")

    def test_set_labels_success(self, mock_issue_manager: IssueManager) -> None:
        """Test successful label setting."""
        issue_number = 1
        labels = ["bug", "priority-high"]
        mock_issue = make_mock_issue(issue_number)

        mock_issue_manager._repository.get_issue.return_value = mock_issue

        mock_issue_manager.set_labels(issue_number, *labels)

        mock_issue.set_labels.assert_called_once_with(*labels)

    def test_set_labels_empty_to_clear_all(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test setting empty labels to clear all labels."""
        issue_number = 1
        mock_issue = make_mock_issue(issue_number)

        mock_issue_manager._repository.get_issue.return_value = mock_issue

        mock_issue_manager.set_labels(issue_number)

        mock_issue.set_labels.assert_called_once_with()

    def test_set_labels_single_label(self, mock_issue_manager: IssueManager) -> None:
        """Test setting a single label."""
        issue_number = 1
        labels = ["bug"]
        mock_issue = make_mock_issue(issue_number)

        mock_issue_manager._repository.get_issue.return_value = mock_issue

        mock_issue_manager.set_labels(issue_number, *labels)

        mock_issue.set_labels.assert_called_once_with(*labels)

    def test_set_labels_invalid_issue_number(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test setting labels with invalid issue number."""
        with pytest.raises(ValueError, match="Issue number must be a positive integer"):
            mock_issue_manager.set_labels(0, "bug")

    def test_set_labels_auth_error_raises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Test that authentication errors are raised when setting labels."""
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            401, {"message": "Bad credentials"}, None
        )

        with pytest.raises(GithubException):
            mock_issue_manager.set_labels(1, "bug")

    @pytest.mark.parametrize("method", ["add_labels", "remove_labels", "set_labels"])
    def test_result_carries_author_association(
        self, mock_issue_manager: IssueManager, method: str
    ) -> None:
        """Label operations return the issue author's association."""
        mock_issue = make_mock_issue(1)
        mock_issue.author_association = "CONTRIBUTOR"
        mock_issue_manager._repository.get_issue.return_value = mock_issue

        result = getattr(mock_issue_manager, method)(1, "bug")

        assert result["author_association"] == "CONTRIBUTOR"


class TestGetIssueForStatus:
    """Unit tests for IssueManager.get_issue_for_status."""

    def _make_issue(self, number: int, state: str, labels: list[str]) -> MagicMock:
        """Build a non-PR mock issue with the given state and labels."""
        mock_issue = make_mock_issue(number)
        mock_issue.pull_request = None
        mock_issue.state = state
        mock_issue.labels = []
        for name in labels:
            label = MagicMock()
            label.name = name
            mock_issue.labels.append(label)
        mock_issue.html_url = f"https://github.com/test/repo/issues/{number}"
        return mock_issue

    def test_open_issue_returns_data(self, mock_issue_manager: IssueManager) -> None:
        """An open issue comes back with its labels and state, fetched once."""
        mock_issue = self._make_issue(5, "open", ["bug", "status-01:created"])
        mock_issue_manager._repository.get_issue.return_value = mock_issue

        result = mock_issue_manager.get_issue_for_status(5)

        assert result["number"] == 5
        assert result["state"] == "open"
        assert result["labels"] == ["bug", "status-01:created"]
        assert result["url"] == "https://github.com/test/repo/issues/5"
        mock_issue_manager._repository.get_issue.assert_called_once_with(5)

    def test_closed_issue_returned(self, mock_issue_manager: IssueManager) -> None:
        """A closed issue is returned, not rejected."""
        mock_issue = self._make_issue(6, "closed", [])
        mock_issue_manager._repository.get_issue.return_value = mock_issue

        result = mock_issue_manager.get_issue_for_status(6)

        assert result["state"] == "closed"

    def test_pull_request_rejected(self, mock_issue_manager: IssueManager) -> None:
        """A pull request number raises ValueError."""
        mock_issue = self._make_issue(7, "open", [])
        mock_issue.pull_request = MagicMock()
        mock_issue_manager._repository.get_issue.return_value = mock_issue

        with pytest.raises(ValueError, match="is a pull request"):
            mock_issue_manager.get_issue_for_status(7)

    def test_not_found_propagates(self, mock_issue_manager: IssueManager) -> None:
        """A 404 is not swallowed into an empty result."""
        error = GithubException(404, {"message": "Not Found"}, None)
        mock_issue_manager._repository.get_issue.side_effect = error

        with pytest.raises(GithubException) as exc_info:
            mock_issue_manager.get_issue_for_status(8)

        assert exc_info.value is error

    def test_invalid_issue_number(self, mock_issue_manager: IssueManager) -> None:
        """Issue number 0 raises ValueError."""
        with pytest.raises(ValueError, match="Issue number must be a positive integer"):
            mock_issue_manager.get_issue_for_status(0)

    def test_repository_unavailable_raises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """An unavailable repository raises instead of returning empty data."""
        with patch.object(IssueManager, "_get_repository", return_value=None):
            with pytest.raises(ValueError, match="Could not access repository"):
                mock_issue_manager.get_issue_for_status(1)


class TestTransitionIssueLabel:
    """Unit tests for IssueManager.transition_issue_label primitive."""

    def _build_issue_data(self, number: int, labels: list[str]) -> dict[str, Any]:
        """Helper to build minimal IssueData-shaped dict for the read mock."""
        return {
            "number": number,
            "title": "t",
            "body": "",
            "state": "open",
            "labels": labels,
            "assignees": [],
            "user": None,
            "created_at": None,
            "updated_at": None,
            "url": "",
            "locked": False,
            "author_association": "OWNER",
        }

    def test_transition_basic_adds_and_clears(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Current={implementing,bug}, new=code_review, clear={implementing,planning}."""
        issue_number = 1
        current = self._build_issue_data(
            issue_number, ["status-06:implementing", "bug"]
        )
        updated = self._build_issue_data(issue_number, ["status-07:code-review", "bug"])

        with (
            patch.object(
                IssueManager, "get_issue_or_raise", return_value=current
            ) as mock_get,
            patch.object(IssueManager, "set_labels", return_value=updated) as mock_set,
        ):
            result = mock_issue_manager.transition_issue_label(
                issue_number,
                "status-07:code-review",
                labels_to_clear=["status-06:implementing", "status-03:planning"],
            )

        assert result is True
        mock_get.assert_called_once_with(issue_number)
        mock_set.assert_called_once()
        call_args = mock_set.call_args
        assert call_args.args[0] == issue_number
        assert set(call_args.args[1:]) == {"status-07:code-review", "bug"}

    def test_transition_idempotent_noop_when_target_present_and_no_overlap(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Target present + no overlap with clear set → no set_labels call."""
        issue_number = 1
        current = self._build_issue_data(issue_number, ["status-07:code-review", "bug"])

        with (
            patch.object(IssueManager, "get_issue_or_raise", return_value=current),
            patch.object(IssueManager, "set_labels") as mock_set,
        ):
            result = mock_issue_manager.transition_issue_label(
                issue_number,
                "status-07:code-review",
                labels_to_clear=["status-06:implementing"],
            )

        assert result is True
        mock_set.assert_not_called()

    def test_transition_clears_stray_labels(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Target present, stray label in clear set → strips stray."""
        issue_number = 1
        current = self._build_issue_data(
            issue_number, ["status-07:code-review", "status-03:planning"]
        )
        updated = self._build_issue_data(issue_number, ["status-07:code-review"])

        with (
            patch.object(IssueManager, "get_issue_or_raise", return_value=current),
            patch.object(IssueManager, "set_labels", return_value=updated) as mock_set,
        ):
            result = mock_issue_manager.transition_issue_label(
                issue_number,
                "status-07:code-review",
                labels_to_clear=["status-06:implementing", "status-03:planning"],
            )

        assert result is True
        mock_set.assert_called_once()
        call_args = mock_set.call_args
        assert call_args.args[0] == issue_number
        assert set(call_args.args[1:]) == {"status-07:code-review"}

    def test_transition_empty_labels_to_clear_just_adds_new(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Empty clear set → just adds new_label to current."""
        issue_number = 1
        current = self._build_issue_data(issue_number, ["bug"])
        updated = self._build_issue_data(issue_number, ["bug", "status-07:code-review"])

        with (
            patch.object(IssueManager, "get_issue_or_raise", return_value=current),
            patch.object(IssueManager, "set_labels", return_value=updated) as mock_set,
        ):
            result = mock_issue_manager.transition_issue_label(
                issue_number, "status-07:code-review"
            )

        assert result is True
        mock_set.assert_called_once()
        call_args = mock_set.call_args
        assert call_args.args[0] == issue_number
        assert set(call_args.args[1:]) == {"bug", "status-07:code-review"}

    def test_transition_invalid_issue_number_raises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """issue_number=0 → ValueError propagates."""
        with pytest.raises(ValueError, match="Issue number must be a positive integer"):
            mock_issue_manager.transition_issue_label(0, "status-07:code-review")

    def test_transition_auth_error_reraises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """GithubException(401) from the read → re-raised by decorator."""
        with patch.object(
            IssueManager,
            "get_issue_or_raise",
            side_effect=GithubException(401, {"message": "Bad credentials"}, None),
        ):
            with pytest.raises(GithubException):
                mock_issue_manager.transition_issue_label(
                    1,
                    "status-07:code-review",
                    labels_to_clear=["status-06:implementing"],
                )

    def test_transition_set_labels_failure_returns_false(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """set_labels returns empty IssueData (number=0) → primitive returns False."""
        issue_number = 1
        current = self._build_issue_data(issue_number, ["bug"])
        empty = self._build_issue_data(0, [])

        with (
            patch.object(IssueManager, "get_issue_or_raise", return_value=current),
            patch.object(IssueManager, "set_labels", return_value=empty),
        ):
            result = mock_issue_manager.transition_issue_label(
                issue_number, "status-07:code-review"
            )

        assert result is False

    @pytest.mark.parametrize("status", [404, 500])
    def test_transition_failed_read_returns_false(
        self,
        mock_issue_manager: IssueManager,
        caplog: pytest.LogCaptureFixture,
        status: int,
    ) -> None:
        """A missing issue or a failed read → False, set_labels not called."""
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            status, {"message": "boom"}, None
        )

        with patch.object(IssueManager, "set_labels") as mock_set:
            result = mock_issue_manager.transition_issue_label(
                1, "status-07:code-review", labels_to_clear=["status-06:implementing"]
            )

        assert result is False
        mock_set.assert_not_called()
        # One from the read, one from the swallowing decorator
        errors = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert len(errors) == 2
