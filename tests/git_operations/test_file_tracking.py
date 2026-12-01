"""Minimal tests for git file tracking operations."""

from pathlib import Path

import pytest
from git import Repo

from mcp_workspace.git_operations.file_tracking import (
    git_move,
    is_file_tracked,
)
from mcp_workspace.git_operations.workflows import commit_all_changes


def _setup_special_names(repo: Repo, project_dir: Path) -> None:
    """Commit a.txt, ü.txt, -a.txt; stage ö.txt only; leave [ab].txt, -c.txt untracked."""
    # Pin quotepath so a global quotePath=false cannot mask quoting issues.
    with repo.config_writer() as config:
        config.set_value("core", "quotepath", "true")
    for name in ("a.txt", "ü.txt", "-a.txt", "ö.txt", "[ab].txt", "-c.txt"):
        (project_dir / name).write_text(f"content of {name}", encoding="utf-8")
    # git add, not repo.index.add: the latter can write mis-encoded index paths.
    repo.git.add("--", "a.txt", "ü.txt", "-a.txt")
    repo.index.commit("Add tracked files")
    repo.git.add("--", "ö.txt")


@pytest.mark.git_integration
class TestFileTrackingOperations:
    """Minimal tests for file tracking operations - one test per function."""

    def test_is_file_tracked(self, git_repo_with_commit: tuple[Repo, Path]) -> None:
        """Test is_file_tracked detects tracked files."""
        _repo, project_dir = git_repo_with_commit

        # README.md is tracked (from initial commit)
        readme = project_dir / "README.md"
        assert is_file_tracked(readme, project_dir) is True

        # New file is not tracked
        new_file = project_dir / "new.py"
        new_file.write_text("# New file")
        assert is_file_tracked(new_file, project_dir) is False

        # After committing, file is tracked
        commit_all_changes("Add new file", project_dir)
        assert is_file_tracked(new_file, project_dir) is True

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("a.txt", True),
            ("ü.txt", True),  # committed, non-ASCII
            ("ö.txt", True),  # staged only, non-ASCII
            ("-a.txt", True),  # tracked, leading dash
            ("[ab].txt", False),  # untracked; must not glob-match a.txt
            ("-c.txt", False),  # untracked, leading dash
        ],
    )
    def test_is_file_tracked_special_names(
        self, git_repo_with_commit: tuple[Repo, Path], name: str, expected: bool
    ) -> None:
        """is_file_tracked handles non-ASCII, leading-dash and glob-like names."""
        repo, project_dir = git_repo_with_commit
        _setup_special_names(repo, project_dir)

        assert is_file_tracked(project_dir / name, project_dir) is expected

    def test_git_move(self, git_repo_with_commit: tuple[Repo, Path]) -> None:
        """Test git_move renames/moves tracked files."""
        _repo, project_dir = git_repo_with_commit

        # Move README.md to docs/README.md
        docs_dir = project_dir / "docs"
        docs_dir.mkdir()

        source = project_dir / "README.md"
        dest = project_dir / "docs" / "README.md"
        result = git_move(source, dest, project_dir)

        assert result is True

        # Old path should not exist
        assert not source.exists()

        # New path should exist
        assert dest.exists()

        # New file should be tracked
        assert is_file_tracked(dest, project_dir) is True
