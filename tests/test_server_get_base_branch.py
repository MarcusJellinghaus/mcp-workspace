"""Tests for ``resolve_base_branch`` and the ``get_base_branch`` tool.

A malformed Base Branch section on the linked issue is surfaced as an
``Error: issue #N: …`` string and never falls back to PR/merge-base/default.
"""

import logging
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from github import GithubException
from requests.exceptions import ConnectionError as RequestsConnectionError

from mcp_workspace.github_operations import IssueIdentityMismatchError
from mcp_workspace.github_operations._client import (
    ConnectionSkipped,
    ConnectionStop,
    enable_connection_stop,
)
from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.pr_manager import PullRequestManager
from mcp_workspace.toolset._github_common import resolve_base_branch
from tests._fake_github_api import FakeGitHubApi
from tests.conftest import ToolMap
from tests.github_operations._issue_test_helpers import (
    make_issue_manager,
    make_untrusted_issue,
)

DETECT = "mcp_workspace.git_operations.base_branch.detect_base_branch"
MERGE_BASE = "mcp_workspace.git_operations.base_branch._detect_from_merge_base"
ISSUE_MANAGER = "mcp_workspace.github_operations.issues.IssueManager"
PR_MANAGER = "mcp_workspace.github_operations.pr_manager.PullRequestManager"
CURRENT_BRANCH = "mcp_workspace.git_operations.branch_queries.get_current_branch_name"

BRANCH = "42-some-feature"
SENTENCE = "Base Branch section has more than one branch name."

REPO_URL = "https://github.com/owner/repo"
REPO_PATH = "/repos/owner/repo"
ISSUE_PATH = f"{REPO_PATH}/issues/42"
PULLS_PATH = f"{REPO_PATH}/pulls"


def _issue(number: int = 42, **extra: Any) -> dict[str, Any]:
    """Build a minimal IssueData-like dict."""
    data: dict[str, Any] = {"number": number, "base_branch": None}
    data.update(extra)
    return data


def _repo_payload() -> dict[str, Any]:
    return {
        "id": 1,
        "name": "repo",
        "full_name": "owner/repo",
        "owner": {"login": "owner", "type": "User"},
        "url": f"https://api.github.com{REPO_PATH}",
        "html_url": REPO_URL,
        "default_branch": "main",
    }


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeGitHubApi:
    """Fake GitHub API: the repo answers, issue #42's GET fails to connect."""
    api = FakeGitHubApi()
    api.route("GET", REPO_PATH, 200, _repo_payload())
    api.route("GET", PULLS_PATH, 200, [])
    api.fail("GET", ISSUE_PATH, RequestsConnectionError("connection refused"))
    api.install(monkeypatch)
    return api


def _real_issue_manager(*_args: Any, **_kwargs: Any) -> IssueManager:
    return IssueManager(repo_url=REPO_URL, github_token="t")


def _real_pr_manager(*_args: Any, **_kwargs: Any) -> PullRequestManager:
    return PullRequestManager(repo_url=REPO_URL, github_token="t")


class TestResolveBaseBranch:
    """Tests for the ``resolve_base_branch`` helper."""

    def test_malformed_issue_returns_error_without_detection(
        self, tmp_path: Path
    ) -> None:
        """A malformed section yields an error and skips detection."""
        pr_manager = MagicMock()
        with (
            patch(ISSUE_MANAGER) as mock_im_cls,
            patch(DETECT) as mock_detect,
        ):
            mock_im_cls.return_value.find_issue.return_value = _issue(
                base_branch_error=SENTENCE
            )
            result = resolve_base_branch(tmp_path, BRANCH, pr_manager)

        assert result == (None, f"Error: issue #42: {SENTENCE}")
        mock_detect.assert_not_called()
        mock_im_cls.return_value.find_issue.assert_called_once_with(42)

    def test_valid_issue_passes_issue_data_to_detection(self, tmp_path: Path) -> None:
        """A valid issue is handed to detect_base_branch once."""
        pr_manager = MagicMock()
        fetched = _issue(base_branch="develop")
        with (
            patch(ISSUE_MANAGER) as mock_im_cls,
            patch(DETECT, return_value="develop") as mock_detect,
        ):
            mock_im_cls.return_value.find_issue.return_value = fetched
            result = resolve_base_branch(tmp_path, BRANCH, pr_manager)

        assert result == ("develop", None)
        mock_detect.assert_called_once_with(
            tmp_path, current_branch=BRANCH, issue_data=fetched, pr_manager=pr_manager
        )
        mock_im_cls.return_value.find_issue.assert_called_once_with(42)

    def test_branch_without_issue_number_skips_issue_fetch(
        self, tmp_path: Path
    ) -> None:
        """No issue number → no IssueManager, issue_data=None."""
        pr_manager = MagicMock()
        with (
            patch(ISSUE_MANAGER) as mock_im_cls,
            patch(DETECT, return_value="main") as mock_detect,
        ):
            result = resolve_base_branch(tmp_path, "feature-branch", pr_manager)

        assert result == ("main", None)
        mock_im_cls.assert_not_called()
        mock_detect.assert_called_once_with(
            tmp_path,
            current_branch="feature-branch",
            issue_data=None,
            pr_manager=pr_manager,
        )

    def test_issue_manager_init_failure_falls_through(self, tmp_path: Path) -> None:
        """IssueManager construction failure → detection with issue_data=None."""
        with (
            patch(ISSUE_MANAGER, side_effect=RuntimeError("no token")),
            patch(DETECT, return_value="main") as mock_detect,
        ):
            result = resolve_base_branch(tmp_path, BRANCH, None)

        assert result == ("main", None)
        assert mock_detect.call_args.kwargs["issue_data"] is None

    def test_identity_mismatch_logs_warning_and_falls_through(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """IssueIdentityMismatchError is logged at WARNING; detection continues."""
        with (
            patch(ISSUE_MANAGER) as mock_im_cls,
            patch(DETECT, return_value="main") as mock_detect,
            caplog.at_level(
                logging.WARNING, logger="mcp_workspace.toolset._github_common"
            ),
        ):
            mock_im_cls.return_value.find_issue.side_effect = (
                IssueIdentityMismatchError("issue #42 was transferred")
            )
            result = resolve_base_branch(tmp_path, BRANCH, None)

        assert result == ("main", None)
        assert mock_detect.call_args.kwargs["issue_data"] is None
        mock_im_cls.return_value.find_issue.assert_called_once_with(42)
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert any("issue #42 was transferred" in r.getMessage() for r in warnings)

    def test_generic_fetch_failure_falls_through(self, tmp_path: Path) -> None:
        """Any other find_issue failure → detection with issue_data=None."""
        with (
            patch(ISSUE_MANAGER) as mock_im_cls,
            patch(DETECT, return_value="main") as mock_detect,
        ):
            mock_im_cls.return_value.find_issue.side_effect = RuntimeError("boom")
            result = resolve_base_branch(tmp_path, BRANCH, None)

        assert result == ("main", None)
        assert mock_detect.call_args.kwargs["issue_data"] is None
        mock_im_cls.return_value.find_issue.assert_called_once_with(42)

    def test_missing_issue_falls_through(self, tmp_path: Path) -> None:
        """find_issue returning None → detection with issue_data=None."""
        with (
            patch(ISSUE_MANAGER) as mock_im_cls,
            patch(DETECT, return_value="main") as mock_detect,
        ):
            mock_im_cls.return_value.find_issue.return_value = None
            result = resolve_base_branch(tmp_path, BRANCH, None)

        assert result == ("main", None)
        assert mock_detect.call_args.kwargs["issue_data"] is None
        mock_im_cls.return_value.find_issue.assert_called_once_with(42)

    @pytest.mark.parametrize(("status", "read_failed"), [(404, False), (500, True)])
    def test_unreadable_issue_falls_through(
        self,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
        status: int,
        read_failed: bool,
    ) -> None:
        """Through a real IssueManager, only a failed read counts as a failure."""
        manager = make_issue_manager()
        manager._repository.get_issue.side_effect = GithubException(status, {})
        with (
            patch(ISSUE_MANAGER, return_value=manager),
            patch(DETECT, return_value="main") as mock_detect,
            caplog.at_level(
                logging.DEBUG, logger="mcp_workspace.toolset._github_common"
            ),
        ):
            result = resolve_base_branch(tmp_path, BRANCH, None)

        assert result == ("main", None)
        assert mock_detect.call_args.kwargs["issue_data"] is None
        manager._repository.get_issue.assert_called_once_with(42)
        assert ("Issue fetch for base branch failed" in caplog.messages) is read_failed


class TestGetBaseBranch:
    """Tests for the ``get_base_branch`` MCP tool."""

    def test_malformed_returns_error_string(self, tools: ToolMap) -> None:
        """A malformed Base Branch section is returned as an error string."""
        with (
            patch(PR_MANAGER),
            patch(CURRENT_BRANCH, return_value=BRANCH),
            patch(ISSUE_MANAGER) as mock_im_cls,
            patch(DETECT) as mock_detect,
        ):
            mock_im_cls.return_value.find_issue.return_value = _issue(
                base_branch_error=SENTENCE
            )
            result = tools["get_base_branch"]()

        assert result == f"Error: issue #42: {SENTENCE}"
        mock_detect.assert_not_called()

    def test_valid_returns_detected_branch(self, tools: ToolMap) -> None:
        """The detected base branch is returned as-is."""
        with (
            patch(PR_MANAGER),
            patch(CURRENT_BRANCH, return_value=BRANCH),
            patch(ISSUE_MANAGER) as mock_im_cls,
            patch(DETECT, return_value="develop"),
        ):
            mock_im_cls.return_value.find_issue.return_value = _issue(
                base_branch="develop"
            )
            result = tools["get_base_branch"]()

        assert result == "develop"

    def test_detection_none_returns_main(self, tools: ToolMap) -> None:
        """Nothing detected → "main"."""
        with (
            patch(PR_MANAGER),
            patch(CURRENT_BRANCH, return_value="feature-branch"),
            patch(DETECT, return_value=None),
        ):
            result = tools["get_base_branch"]()

        assert result == "main"

    def test_no_current_branch_returns_main(self, tools: ToolMap) -> None:
        """Detached HEAD → "main" without detection."""
        with (
            patch(PR_MANAGER),
            patch(CURRENT_BRANCH, return_value=None),
            patch(DETECT) as mock_detect,
        ):
            result = tools["get_base_branch"]()

        assert result == "main"
        mock_detect.assert_not_called()

    def test_untrusted_malformed_section_is_not_an_error(self, tools: ToolMap) -> None:
        """A real IssueManager ignores an untrusted malformed section."""
        editor = (
            "mcp_workspace.github_operations.issues.base_branch_trust.fetch_body_editor"
        )
        manager = make_issue_manager()
        with (
            patch(editor, return_value=None),
            patch(PR_MANAGER),
            patch(CURRENT_BRANCH, return_value=BRANCH),
            patch(ISSUE_MANAGER, return_value=manager),
            patch(DETECT, return_value="main") as mock_detect,
        ):
            manager._repository.get_issue.return_value = make_untrusted_issue(
                42, "### Base Branch\n\nepic/x\nmore\n"
            )
            result = tools["get_base_branch"]()

        assert not result.startswith("Error:")
        assert result == "main"
        issue_data = mock_detect.call_args.kwargs["issue_data"]
        assert issue_data["number"] == 42
        assert issue_data["base_branch"] is None
        assert issue_data["base_branch_error"] is None


class TestConnectionStop:
    """A connection failure on the issue fetch stops the PR lookup's requests."""

    def test_shared_stop_skips_pr_client_and_still_detects(
        self,
        fake: FakeGitHubApi,  # pylint: disable=redefined-outer-name
        tmp_path: Path,
    ) -> None:
        """The issue manager joins the stop; the PR manager's client then skips."""
        stop = ConnectionStop()
        pr_manager = _real_pr_manager()
        enable_connection_stop(pr_manager._github_client, stop)
        with (
            patch(ISSUE_MANAGER, side_effect=_real_issue_manager),
            patch(DETECT, return_value="develop") as mock_detect,
        ):
            result = resolve_base_branch(tmp_path, BRANCH, pr_manager, stop=stop)

        assert result == ("develop", None)
        assert mock_detect.call_args.kwargs["issue_data"] is None
        assert mock_detect.call_args.kwargs["pr_manager"] is pr_manager
        assert stop.failed is True
        sent = len(fake.calls)
        with pytest.raises(ConnectionSkipped):
            pr_manager._github_client.get_repo("owner/repo")
        assert len(fake.calls) == sent

    def test_tool_sends_no_pr_request_after_issue_failure(
        self,
        fake: FakeGitHubApi,  # pylint: disable=redefined-outer-name
        tools: ToolMap,
    ) -> None:
        """get_base_branch: no PR request after the failed issue GET; local result."""
        with (
            patch(PR_MANAGER, side_effect=_real_pr_manager),
            patch(ISSUE_MANAGER, side_effect=_real_issue_manager),
            patch(CURRENT_BRANCH, return_value=BRANCH),
            patch(MERGE_BASE, return_value="develop") as mock_merge_base,
        ):
            result = tools["get_base_branch"]()

        assert result == "develop"
        mock_merge_base.assert_called_once()
        assert fake.count("GET", ISSUE_PATH) == 1
        assert fake.count("GET", PULLS_PATH) == 0
        assert fake.calls[-1][1].endswith(ISSUE_PATH)

    def test_without_stop_pr_lookup_still_sends(
        self,
        fake: FakeGitHubApi,  # pylint: disable=redefined-outer-name
        tmp_path: Path,
    ) -> None:
        """No stop (github_pr_create's call): the PR lookup is sent as before."""
        with (
            patch(ISSUE_MANAGER, side_effect=_real_issue_manager),
            patch(MERGE_BASE, return_value="develop"),
        ):
            result = resolve_base_branch(tmp_path, BRANCH, _real_pr_manager())

        assert result == ("develop", None)
        assert fake.count("GET", ISSUE_PATH) == 1
        assert fake.count("GET", PULLS_PATH) == 1
