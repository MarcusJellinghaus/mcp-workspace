"""Unit tests for DependenciesMixin.write_blocked_by with mocked GitHub calls."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.issues.dependencies_mixin import BlockedByLink
from mcp_workspace.github_operations.issues.types import DependencyRef

_URL = "https://github.com/owner/repo/issues/5"
_RATE_LIMIT_HEADERS = {"X-RateLimit-Remaining": "0", "X-RateLimit-Resource": "core"}


def _manager(full_name: str) -> Any:
    """Real IssueManager whose repository, issue fetch and link list are mocked."""
    manager = IssueManager(repo_url=f"https://github.com/{full_name}", github_token="t")
    repo = Mock()
    repo.full_name = full_name
    manager._get_repository = Mock(return_value=repo)  # type: ignore[method-assign]
    manager._get_issue_checked = Mock()  # type: ignore[method-assign]
    manager.list_dependencies = Mock(return_value=[])  # type: ignore[method-assign]
    return manager


def _issue(
    number: int, repo_full_name: str = "owner/repo", state: str = "open"
) -> MagicMock:
    """Mock issue that passes the pull-request guard."""
    issue = MagicMock()
    issue.number = number
    issue.state = state
    issue.pull_request = None
    issue.repository_url = f"https://api.github.com/repos/{repo_full_name}"
    issue.html_url = f"https://github.com/{repo_full_name}/issues/{number}"
    issue.issue_dependencies_summary = SimpleNamespace(blocked_by=0)
    return issue


def _set_summary_on_write(issue: MagicMock, method: str, summary: Any) -> None:
    """Make the mocked write update the summary attribute, as PyGithub does."""

    def _write(_blocker: Any) -> None:
        issue.issue_dependencies_summary = summary

    getattr(issue, method).side_effect = _write


def _rate_limit() -> GithubException:
    return GithubException(
        403, {"message": "API rate limit exceeded"}, _RATE_LIMIT_HEADERS
    )


class TestWriteBlockedBy:
    """Tests for DependenciesMixin.write_blocked_by."""

    def test_add_writes_and_reports_post_write_count(self) -> None:
        """The blocker object is linked; the count is read after the write."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        blocker = _issue(7, state="closed")
        manager._get_issue_checked.side_effect = [blocked, blocker]
        _set_summary_on_write(blocked, "add_blocked_by", SimpleNamespace(blocked_by=2))

        result = manager.write_blocked_by(5, manager, 7, remove=False)

        blocked.add_blocked_by.assert_called_once_with(blocker)
        blocked.remove_blocked_by.assert_not_called()
        assert result == BlockedByLink(
            _URL, "owner/repo", DependencyRef("owner/repo", 7, "closed"), 2
        )
        manager.list_dependencies.assert_called_once_with("owner/repo", 5, "blocked_by")

    def test_remove_writes_remove(self) -> None:
        """remove=True unlinks an existing link."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        blocker = _issue(7)
        manager._get_issue_checked.side_effect = [blocked, blocker]
        manager.list_dependencies.return_value = [
            DependencyRef("Owner/Repo", 7, "open")
        ]
        _set_summary_on_write(
            blocked, "remove_blocked_by", SimpleNamespace(blocked_by=0)
        )

        result = manager.write_blocked_by(5, manager, 7, remove=True)

        blocked.remove_blocked_by.assert_called_once_with(blocker)
        blocked.add_blocked_by.assert_not_called()
        assert result is not None
        assert result.open_blockers == 0

    def test_null_summary_after_write_yields_none(self) -> None:
        """A JSON-null summary after the write leaves the count unknown."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked, _issue(7)]
        _set_summary_on_write(blocked, "add_blocked_by", None)

        result = manager.write_blocked_by(5, manager, 7, remove=False)

        assert result is not None
        assert result.open_blockers is None

    def test_cross_repo_blocker(self) -> None:
        """A blocker from another repo is fetched through its own manager."""
        manager = _manager("owner/repo")
        other = _manager("owner/other")
        blocked = _issue(5)
        blocker = _issue(7, "owner/other")
        manager._get_issue_checked.side_effect = [blocked]
        other._get_issue_checked.side_effect = [blocker]

        result = manager.write_blocked_by(5, other, 7, remove=False)

        blocked.add_blocked_by.assert_called_once_with(blocker)
        assert result is not None
        assert result.blocker == DependencyRef("owner/other", 7, "open")

    def test_add_when_already_linked_raises(self) -> None:
        """An existing link is reported before any write."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked, _issue(7)]
        manager.list_dependencies.return_value = [
            DependencyRef("owner/repo", 7, "open")
        ]

        with pytest.raises(ValueError, match=r"^#5 is already blocked by #7$"):
            manager.write_blocked_by(5, manager, 7, remove=False)

        blocked.add_blocked_by.assert_not_called()

    def test_remove_when_not_linked_raises(self) -> None:
        """Removing a missing link is reported before any write."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked, _issue(7)]
        manager.list_dependencies.return_value = [
            DependencyRef("owner/other", 7, "open")
        ]

        with pytest.raises(ValueError, match=r"^#5 is not blocked by #7$"):
            manager.write_blocked_by(5, manager, 7, remove=True)

        blocked.remove_blocked_by.assert_not_called()

    def test_cross_repo_existing_link_renders_full_ref(self) -> None:
        """A cross-repo blocker is named owner/repo#N in the pre-check error."""
        manager = _manager("owner/repo")
        other = _manager("owner/other")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked]
        other._get_issue_checked.side_effect = [_issue(7, "owner/other")]
        manager.list_dependencies.return_value = [
            DependencyRef("owner/other", 7, "open")
        ]

        with pytest.raises(
            ValueError, match=r"^#5 is already blocked by owner/other#7$"
        ):
            manager.write_blocked_by(5, other, 7, remove=False)

        blocked.add_blocked_by.assert_not_called()

    def test_blocked_issue_404(self) -> None:
        """A missing blocked issue is named as the issue."""
        manager = _manager("owner/repo")
        manager._get_issue_checked.side_effect = GithubException(
            404, {"message": "Not Found"}, None
        )

        with pytest.raises(
            ValueError, match=r"^issue #5 not found or not readable$"
        ) as info:
            manager.write_blocked_by(5, manager, 7, remove=False)

        assert isinstance(info.value.__cause__, GithubException)

    def test_blocker_404(self) -> None:
        """A missing blocker is named with its repo."""
        manager = _manager("owner/repo")
        other = _manager("owner/other")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked]
        other._get_issue_checked.side_effect = GithubException(
            404, {"message": "Not Found"}, None
        )

        with pytest.raises(
            ValueError, match=r"^blocker owner/other#7 not found or not readable$"
        ):
            manager.write_blocked_by(5, other, 7, remove=False)

        blocked.add_blocked_by.assert_not_called()

    def test_other_fetch_error_is_labelled(self) -> None:
        """A non-404 fetch error carries the label and GitHub's message."""
        manager = _manager("owner/repo")
        manager._get_issue_checked.side_effect = GithubException(
            410, {"message": "Gone"}, None
        )

        with pytest.raises(ValueError, match=r"^issue #5: Gone$"):
            manager.write_blocked_by(5, manager, 7, remove=False)

    def test_pre_check_error_is_labelled(self) -> None:
        """A failed blocker listing names the blocked issue; nothing is written."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked, _issue(7)]
        manager.list_dependencies.side_effect = GithubException(
            404, {"message": "Not Found"}, None
        )

        with pytest.raises(ValueError, match=r"^issue #5: Not Found$") as info:
            manager.write_blocked_by(5, manager, 7, remove=False)

        assert isinstance(info.value.__cause__, GithubException)
        blocked.add_blocked_by.assert_not_called()

    def test_rate_limit_on_pre_check_propagates(self) -> None:
        """A rate limit from the blocker listing is re-raised unchanged."""
        manager = _manager("owner/repo")
        manager._get_issue_checked.side_effect = [_issue(5), _issue(7)]
        error = _rate_limit()
        manager.list_dependencies.side_effect = error

        with pytest.raises(GithubException) as info:
            manager.write_blocked_by(5, manager, 7, remove=False)

        assert info.value is error

    def test_blocker_repo_unavailable(self) -> None:
        """An unreadable blocker repo is reported by name."""
        manager = _manager("owner/repo")
        other = _manager("owner/other")
        other._get_repository.return_value = None

        with pytest.raises(
            ValueError, match=r"^blocker repo owner/other not found or not readable$"
        ):
            manager.write_blocked_by(5, other, 7, remove=False)

        manager._get_issue_checked.assert_not_called()

    def test_blocked_is_pull_request(self) -> None:
        """A pull request as the blocked side is named and not written."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        blocked.pull_request = Mock()
        manager._get_issue_checked.side_effect = [blocked]

        with pytest.raises(
            ValueError, match=r"^issue #5: #5 is a pull request, not an issue$"
        ):
            manager.write_blocked_by(5, manager, 7, remove=False)

        blocked.add_blocked_by.assert_not_called()

    def test_blocker_is_pull_request(self) -> None:
        """A pull request as the blocker is named and not written."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        blocker = _issue(7)
        blocker.pull_request = Mock()
        manager._get_issue_checked.side_effect = [blocked, blocker]

        with pytest.raises(
            ValueError,
            match=r"^blocker owner/repo#7: #7 is a pull request, not an issue$",
        ):
            manager.write_blocked_by(5, manager, 7, remove=False)

        blocked.add_blocked_by.assert_not_called()

    def test_transferred_issue_is_labelled(self) -> None:
        """An identity mismatch becomes a labelled ValueError."""
        manager = _manager("owner/repo")
        manager._get_issue_checked.side_effect = IssueIdentityMismatchError(
            "Issue #5 was transferred"
        )

        with pytest.raises(ValueError, match=r"^issue #5: Issue #5 was transferred$"):
            manager.write_blocked_by(5, manager, 7, remove=False)

    def test_write_422_message_and_errors(self) -> None:
        """A rejected write surfaces GitHub's message and error details."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked, _issue(7)]
        blocked.add_blocked_by.side_effect = GithubException(
            422,
            {"message": "Validation Failed", "errors": [{"message": "limit 50"}]},
            None,
        )

        with pytest.raises(ValueError, match=r"^Validation Failed: limit 50$") as info:
            manager.write_blocked_by(5, manager, 7, remove=False)

        assert isinstance(info.value.__cause__, GithubException)

    def test_write_error_without_message_falls_back(self) -> None:
        """A write error without a usable payload falls back to str(exc)."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked, _issue(7)]
        exc = GithubException(500, None, None)
        blocked.add_blocked_by.side_effect = exc

        with pytest.raises(ValueError) as info:
            manager.write_blocked_by(5, manager, 7, remove=False)

        assert str(info.value) == str(exc)

    def test_rate_limit_on_fetch_propagates(self) -> None:
        """A rate limit while fetching stays a GithubException."""
        manager = _manager("owner/repo")
        original = _rate_limit()
        manager._get_issue_checked.side_effect = original

        with pytest.raises(GithubException) as info:
            manager.write_blocked_by(5, manager, 7, remove=False)

        assert info.value is original

    def test_rate_limit_on_write_propagates(self) -> None:
        """A rate limit on the write stays a GithubException."""
        manager = _manager("owner/repo")
        blocked = _issue(5)
        manager._get_issue_checked.side_effect = [blocked, _issue(7)]
        original = _rate_limit()
        blocked.add_blocked_by.side_effect = original

        with pytest.raises(GithubException) as info:
            manager.write_blocked_by(5, manager, 7, remove=False)

        assert info.value is original

    def test_blocked_repo_unavailable_returns_none(self) -> None:
        """No blocked repo → None, so the toolset renders its repo error."""
        manager = _manager("owner/repo")
        manager._get_repository.return_value = None

        assert manager.write_blocked_by(5, manager, 7, remove=False) is None
        manager._get_issue_checked.assert_not_called()

    @pytest.mark.parametrize(("number", "blocker"), [(0, 7), (5, -1)])
    def test_invalid_numbers_raise(self, number: int, blocker: int) -> None:
        """Non-positive numbers are rejected before any request."""
        manager = _manager("owner/repo")

        with pytest.raises(ValueError):
            manager.write_blocked_by(number, manager, blocker, remove=False)

        manager._get_repository.assert_not_called()
