"""Tests for PullRequestManager and LabelsManager against local git repos.

The GitHub API is mocked; live API coverage is in test_github_integration_smoke.py.
"""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import git
import pytest

from mcp_workspace.github_operations import LabelsManager, PullRequestManager


@pytest.mark.git_integration
class TestPullRequestManagerUnit:
    """Unit tests for PullRequestManager with mocked dependencies."""

    def test_title_validation_empty_string(self, tmp_path: Path) -> None:
        """Test that empty title returns empty dict."""
        # Setup git repo with mocked config
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = PullRequestManager(git_dir)

            # Test empty title
            result = manager.create_pull_request("", "feature-branch", "main")
            assert not result  # Should return empty dict

            # Test whitespace-only title
            result = manager.create_pull_request("   ", "feature-branch", "main")
            assert not result  # Should return empty dict

    def test_branch_validation(self, tmp_path: Path) -> None:
        """Test branch name validation."""
        # Setup git repo with mocked config
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = PullRequestManager(git_dir)

            # Test invalid head branch
            result = manager.create_pull_request(
                "Valid Title", "invalid~branch", "main"
            )
            assert not result  # Should return empty dict

            # Test invalid base branch
            result = manager.create_pull_request(
                "Valid Title", "feature", "invalid^branch"
            )
            assert not result  # Should return empty dict

    @patch("mcp_workspace.github_operations._client.Github")
    def test_create_pull_request_success(
        self, mock_github: Mock, tmp_path: Path
    ) -> None:
        """Test successful pull request creation with mocked GitHub API."""
        # Setup git repo
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        # Mock GitHub API responses
        mock_pr = MagicMock()
        mock_pr.number = 123
        mock_pr.title = "Test PR"
        mock_pr.body = "Test description"
        mock_pr.state = "open"
        mock_pr.head.ref = "feature-branch"
        mock_pr.base.ref = "main"
        mock_pr.html_url = "https://github.com/test/repo/pull/123"
        mock_pr.created_at.isoformat.return_value = "2023-01-01T00:00:00Z"
        mock_pr.updated_at.isoformat.return_value = "2023-01-01T00:00:00Z"
        mock_pr.user.login = "testuser"
        mock_pr.mergeable = True
        mock_pr.merged = False
        mock_pr.draft = False

        mock_repo = MagicMock()
        mock_repo.create_pull.return_value = mock_pr

        mock_github_client = MagicMock()
        mock_github_client.get_repo.return_value = mock_repo
        mock_github.return_value = mock_github_client

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = PullRequestManager(git_dir)

            result = manager.create_pull_request(
                "Test PR", "feature-branch", "main", "Test description"
            )

            # Verify the result
            assert result["number"] == 123
            assert result["title"] == "Test PR"
            assert result["body"] == "Test description"
            assert result["state"] == "open"
            assert result["head_branch"] == "feature-branch"
            assert result["base_branch"] == "main"
            assert result["url"] == "https://github.com/test/repo/pull/123"

            # Verify GitHub API was called correctly
            mock_repo.create_pull.assert_called_once_with(
                title="Test PR",
                body="Test description",
                head="feature-branch",
                base="main",
            )

    def test_repository_name_property(self, tmp_path: Path) -> None:
        """Test repository_name property."""
        # Setup git repo with mocked config
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/testuser/testrepo.git")

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = PullRequestManager(git_dir)

            assert manager.repository_name == "testuser/testrepo"


@pytest.mark.git_integration
class TestPullRequestManagerValidation:
    """PullRequestManager construction and input validation; no GitHub API calls."""

    def test_direct_instantiation(self, tmp_path: Path) -> None:
        """Test direct PullRequestManager instantiation."""
        # Setup git repo
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        # Test that direct instantiation creates instance
        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="test-token",
        ):
            direct_manager = PullRequestManager(git_dir)
            assert isinstance(direct_manager, PullRequestManager)
            assert direct_manager._repo_identifier.full_name == "test/repo"
            assert direct_manager._repo_identifier.hostname == "github.com"
            assert direct_manager.github_token == "test-token"

    def test_validation_failures(self, tmp_path: Path) -> None:
        """Test validation failures for invalid inputs."""
        # Test with None project_dir
        with pytest.raises(
            ValueError, match="Exactly one of project_dir or repo_url must be provided"
        ):
            PullRequestManager(None)

        # Test with non-existent directory
        nonexistent = tmp_path / "does_not_exist"
        with pytest.raises(ValueError, match="Directory does not exist"):
            PullRequestManager(nonexistent)

        # Test with file instead of directory
        file_path = tmp_path / "test_file.txt"
        file_path.write_text("test")
        with pytest.raises(ValueError, match="Path is not a directory"):
            PullRequestManager(file_path)

        # Test with non-git directory
        regular_dir = tmp_path / "regular_dir"
        regular_dir.mkdir()
        with pytest.raises(ValueError, match="Directory is not a git repository"):
            PullRequestManager(regular_dir)

        # Setup git repo for remaining tests
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        # Create manager with mocked token for validation tests
        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = PullRequestManager(git_dir)

        # Test invalid PR numbers
        assert manager._validate_pr_number(0) is False
        assert manager._validate_pr_number(-1) is False
        assert manager._validate_pr_number(1) is True
        # Note: Testing with wrong types (like strings) is skipped as it's a type error

        # Test invalid branch names
        assert manager._validate_branch_name("") is False
        assert manager._validate_branch_name("   ") is False
        assert manager._validate_branch_name("branch~name") is False
        assert manager._validate_branch_name("branch^name") is False
        assert manager._validate_branch_name("branch:name") is False
        assert manager._validate_branch_name(".branch") is False
        assert manager._validate_branch_name("branch.") is False
        assert manager._validate_branch_name("branch.lock") is False
        assert manager._validate_branch_name("valid-branch") is True
        assert manager._validate_branch_name("feature/new-feature") is True

        # Test methods with invalid inputs return empty dict/list
        # Note: These return cast TypedDict instances, so we check for empty/falsy values
        invalid_pr_result = manager.get_pull_request(-1)
        assert not invalid_pr_result

        invalid_close_result = manager.close_pull_request(0)
        assert not invalid_close_result

        invalid_create_result = manager.create_pull_request(
            "title", "invalid~branch", "main"
        )
        assert not invalid_create_result

        invalid_list_result = manager.list_pull_requests(base_branch="invalid~branch")
        expected_empty_list: list[dict[str, Any]] = []
        assert invalid_list_result == expected_empty_list


@pytest.mark.git_integration
class TestLabelsManagerUnit:
    """Unit tests for LabelsManager with mocked dependencies."""

    def test_initialization_requires_project_dir(self) -> None:
        """Test that None project_dir raises ValueError."""
        with pytest.raises(
            ValueError, match="Exactly one of project_dir or repo_url must be provided"
        ):
            LabelsManager(None)

    def test_initialization_requires_git_repository(self, tmp_path: Path) -> None:
        """Test that non-git directory raises ValueError."""
        # Create regular directory (not a git repo)
        regular_dir = tmp_path / "regular_dir"
        regular_dir.mkdir()

        with pytest.raises(ValueError, match="Directory is not a git repository"):
            LabelsManager(regular_dir)

    def test_initialization_requires_github_token(self, tmp_path: Path) -> None:
        """Test that missing GitHub token raises ValueError."""
        # Setup git repo
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        # Mock config to return None (no token)
        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value=None,
        ):
            with pytest.raises(ValueError, match="GitHub token not found"):
                LabelsManager(git_dir)

    def test_label_name_validation(self, tmp_path: Path) -> None:
        """Test label name validation rules."""
        # Setup git repo with mocked config
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = LabelsManager(git_dir)

            # Valid names - should pass validation
            assert manager._validate_label_name("bug") is True
            assert manager._validate_label_name("feature-request") is True
            assert manager._validate_label_name("high priority") is True
            assert manager._validate_label_name("bug :bug:") is True
            assert manager._validate_label_name("type/enhancement") is True

            # Invalid names - should fail validation
            assert manager._validate_label_name("") is False
            assert manager._validate_label_name("   ") is False
            assert manager._validate_label_name("  leading") is False
            assert manager._validate_label_name("trailing  ") is False

    def test_color_validation_and_normalization(self, tmp_path: Path) -> None:
        """Test color validation and normalization."""
        # Setup git repo with mocked config
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = LabelsManager(git_dir)

            # Valid colors - should pass validation
            assert manager._validate_color("FF0000") is True
            assert manager._validate_color("#FF0000") is True
            assert manager._validate_color("00ff00") is True
            assert manager._validate_color("#00FF00") is True

            # Invalid colors - should fail validation
            assert manager._validate_color("red") is False
            assert manager._validate_color("12345") is False
            assert manager._validate_color("GGGGGG") is False
            assert manager._validate_color("#12345") is False

            # Test normalization (removing '#' prefix)
            assert manager._normalize_color("#FF0000") == "FF0000"
            assert manager._normalize_color("FF0000") == "FF0000"
            assert manager._normalize_color("#00ff00") == "00ff00"
            assert manager._normalize_color("00FF00") == "00FF00"
