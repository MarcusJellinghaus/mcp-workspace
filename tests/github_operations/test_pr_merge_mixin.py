"""Tests for PullRequestManager.merge_pull_request() and update_branch().

Tests merging a pull request and updating its branch using a mocked GitHub
API. A module-level ``merge_env``
fixture builds a repo_url-mode manager and patches the Github client so the
per-test boilerplate copied into sibling tests is not repeated here.
"""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.pr_manager import PullRequestManager

from ._pr_test_helpers import create_mock_pr


@pytest.fixture
def merge_env() -> Iterator[tuple[PullRequestManager, MagicMock]]:
    """Build a patched repo_url-mode manager, yielding (manager, mock_repo)."""
    mock_repo = MagicMock()
    mock_github_client = MagicMock()
    mock_github_client.get_repo.return_value = mock_repo

    with patch(
        "mcp_workspace.github_operations._client.Github",
        return_value=mock_github_client,
    ):
        manager = PullRequestManager(
            repo_url="https://github.com/testowner/testrepo.git",
            github_token="dummy-token",
        )
        yield manager, mock_repo


class TestMergePullRequest:
    """Tests for merge_pull_request() method."""

    def test_merge_success_squash(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """200 — outcome='merged', sha set, only merge_method kwarg forwarded."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr()
        merge_status = MagicMock()
        merge_status.sha = "abc123"
        merge_status.message = "Pull Request successfully merged"
        mock_pr.merge.return_value = merge_status
        mock_repo.get_pull.return_value = mock_pr

        result = manager.merge_pull_request(123)

        assert result["merged"] is True
        assert result["outcome"] == "merged"
        assert result["sha"] == "abc123"
        assert result["status"] == 200
        mock_pr.merge.assert_called_once_with(merge_method="squash")

    def test_merge_refused_405_not_merged(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """405, re-fetched pr.merged is False -> outcome='refused', status=405."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr(merged=False)
        mock_pr.merge.side_effect = GithubException(
            405, {"message": "not mergeable"}, None
        )
        refetched = create_mock_pr(merged=False)
        mock_repo.get_pull.side_effect = [mock_pr, refetched]

        result = manager.merge_pull_request(123)

        assert result["outcome"] == "refused"
        assert result["merged"] is False
        assert result["status"] == 405
        assert mock_repo.get_pull.call_count == 2

    def test_merge_405_refetch_merged_true(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """405, re-fetched pr.merged is True -> outcome='merged', merge_commit_sha."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr(merged=False)
        mock_pr.merge.side_effect = GithubException(
            405, {"message": "not mergeable"}, None
        )
        refetched = create_mock_pr(merged=True)
        refetched.merge_commit_sha = "deadbeef"
        mock_repo.get_pull.side_effect = [mock_pr, refetched]

        result = manager.merge_pull_request(123)

        assert result["outcome"] == "merged"
        assert result["merged"] is True
        assert result["sha"] == "deadbeef"
        assert result["status"] == 405

    def test_merge_405_refetch_fails(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """405, second get_pull raises GithubException -> outcome='refused'."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr(merged=False)
        mock_pr.merge.side_effect = GithubException(
            405, {"message": "not mergeable"}, None
        )
        mock_repo.get_pull.side_effect = [
            mock_pr,
            GithubException(500, {"message": "boom"}, None),
        ]

        result = manager.merge_pull_request(123)

        assert result["outcome"] == "refused"
        assert result["merged"] is False
        assert result["status"] == 405

    def test_merge_sha_mismatch_409(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """409 (head moved) -> outcome='refused', status=409."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr()
        mock_pr.merge.side_effect = GithubException(
            409, {"message": "head changed"}, None
        )
        mock_repo.get_pull.return_value = mock_pr

        result = manager.merge_pull_request(123, sha="oldsha")

        assert result["outcome"] == "refused"
        assert result["merged"] is False
        assert result["status"] == 409

    def test_merge_server_error_500(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """500 -> outcome='error' (NOT refused)."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr()
        mock_pr.merge.side_effect = GithubException(500, {"message": "boom"}, None)
        mock_repo.get_pull.return_value = mock_pr

        result = manager.merge_pull_request(123)

        assert result["outcome"] == "error"
        assert result["merged"] is False
        assert result["status"] == 500

    def test_merge_invalid_pr_number(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """pr_number=0 -> outcome='error', get_pull not called."""
        manager, mock_repo = merge_env

        result = manager.merge_pull_request(0)

        assert result["outcome"] == "error"
        assert result["merged"] is False
        mock_repo.get_pull.assert_not_called()

    def test_merge_invalid_merge_method(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """Invalid merge_method -> ValueError; get_pull not called."""
        manager, mock_repo = merge_env

        with pytest.raises(ValueError):
            manager.merge_pull_request(123, merge_method="fast-forward")

        mock_repo.get_pull.assert_not_called()

    def test_merge_auth_401_reraised(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """401 -> GithubException bubbles up (config error, not an outcome)."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr()
        mock_pr.merge.side_effect = GithubException(401, {"message": "bad creds"}, None)
        mock_repo.get_pull.return_value = mock_pr

        with pytest.raises(GithubException):
            manager.merge_pull_request(123)

    def test_merge_auth_403_reraised(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """403 -> GithubException bubbles up (config error, not an outcome)."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr()
        mock_pr.merge.side_effect = GithubException(403, {"message": "forbidden"}, None)
        mock_repo.get_pull.return_value = mock_pr

        with pytest.raises(GithubException):
            manager.merge_pull_request(123)

    def test_merge_passes_optional_kwargs(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """Non-None sha/title/message are forwarded to pr.merge()."""
        manager, mock_repo = merge_env
        mock_pr = create_mock_pr()
        merge_status = MagicMock()
        merge_status.sha = "abc"
        merge_status.message = "merged"
        mock_pr.merge.return_value = merge_status
        mock_repo.get_pull.return_value = mock_pr

        result = manager.merge_pull_request(
            123,
            merge_method="merge",
            sha="s",
            commit_title="t",
            commit_message="m",
        )

        mock_pr.merge.assert_called_once_with(
            merge_method="merge",
            sha="s",
            commit_title="t",
            commit_message="m",
        )
        assert result["outcome"] == "merged"


_REPO_API_URL = "https://api.github.com/repos/testowner/testrepo"


class TestUpdateBranch:
    """Tests for update_branch() method."""

    def test_accepted_with_sha(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """202 with SHA -> outcome='accepted', GitHub's message, SHA forwarded."""
        manager, mock_repo = merge_env
        mock_repo.url = _REPO_API_URL
        mock_repo.requester.requestJsonAndCheck.return_value = (
            {},
            {"message": "Updating pull request branch."},
        )

        result = manager.update_branch(123, expected_head_sha="abc")

        assert result["outcome"] == "accepted"
        assert result["status"] == 202
        assert result["message"] == "Updating pull request branch."
        mock_repo.requester.requestJsonAndCheck.assert_called_once_with(
            "PUT",
            f"{_REPO_API_URL}/pulls/123/update-branch",
            input={"expected_head_sha": "abc"},
        )

    def test_accepted_fallback_message_without_sha(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """202 without a message -> fallback message; empty body sent."""
        manager, mock_repo = merge_env
        mock_repo.url = _REPO_API_URL
        mock_repo.requester.requestJsonAndCheck.return_value = ({}, {})

        result = manager.update_branch(123)

        assert result["outcome"] == "accepted"
        assert result["message"]
        mock_repo.requester.requestJsonAndCheck.assert_called_once_with(
            "PUT",
            f"{_REPO_API_URL}/pulls/123/update-branch",
            input={},
        )

    @pytest.mark.parametrize(
        ("status", "data", "outcome", "expected_in_message"),
        [
            (422, {"message": "merge conflict"}, "refused", "merge conflict"),
            (409, {"message": "head moved"}, "refused", "head moved"),
            (422, "plain text", "refused", "plain text"),
            (404, {"message": "Not Found"}, "error", "Not Found"),
            (500, {"message": "boom"}, "error", "boom"),
        ],
    )
    def test_failure_outcomes(
        self,
        merge_env: tuple[PullRequestManager, MagicMock],
        status: int,
        data: object,
        outcome: str,
        expected_in_message: str,
    ) -> None:
        """409/422 -> refused; other GitHub errors -> error; GitHub's text kept."""
        manager, mock_repo = merge_env
        mock_repo.url = _REPO_API_URL
        mock_repo.requester.requestJsonAndCheck.side_effect = GithubException(
            status, data, None
        )

        result = manager.update_branch(123)

        assert result["outcome"] == outcome
        assert result["status"] == status
        assert expected_in_message in result["message"]
        if isinstance(data, dict):
            assert "{" not in result["message"]

    @pytest.mark.parametrize("status", [403, 429])
    def test_reraised(
        self, merge_env: tuple[PullRequestManager, MagicMock], status: int
    ) -> None:
        """403 / 429 -> GithubException reaches the caller."""
        manager, mock_repo = merge_env
        mock_repo.url = _REPO_API_URL
        mock_repo.requester.requestJsonAndCheck.side_effect = GithubException(
            status, {"message": "x"}, None
        )

        with pytest.raises(GithubException):
            manager.update_branch(123)

    def test_invalid_pr_number(
        self, merge_env: tuple[PullRequestManager, MagicMock]
    ) -> None:
        """pr_number=0 -> outcome='error', no request sent."""
        manager, mock_repo = merge_env

        result = manager.update_branch(0)

        assert result["outcome"] == "error"
        mock_repo.requester.requestJsonAndCheck.assert_not_called()
