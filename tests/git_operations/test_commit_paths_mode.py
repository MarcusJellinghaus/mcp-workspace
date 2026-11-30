"""Tests for commit_paths keeping a staged file mode (the temp-index route).

Under ``core.fileMode=false`` git cannot see a mode change in the working
tree, so a mode staged with ``--chmod`` exists only in the index. These tests
stage modes through git only (never ``chmod``), so they behave the same on
every platform.
"""

from pathlib import Path

import pytest
from git import Repo
from git.exc import GitCommandError

from mcp_workspace.git_operations.commits import _needs_temp_index, commit_paths
from mcp_workspace.git_operations.porcelain_parsers import DiffRawEntry
from mcp_workspace.toolset._git_write_helpers import _commit_given_paths

_SHA_A = "a" * 40
_SHA_B = "b" * 40


def _entry(status: str, src_mode: str, dst_mode: str) -> DiffRawEntry:
    """Build a diff entry for ``x.sh``."""
    return DiffRawEntry(src_mode, dst_mode, _SHA_B, status, "x.sh")


def _head_mode(repo: Repo, path: str) -> str:
    """Return the mode of ``path`` in HEAD, or "" if HEAD lacks it."""
    out = repo.git.ls_tree("HEAD", "--", path, stdout_as_string=False)
    line = out.decode("utf-8")
    return line.split(" ", 1)[0] if line else ""


def _head_files(repo: Repo) -> set[str]:
    """Return the paths changed by HEAD."""
    out = repo.git.show(
        "--name-only", "-z", "--format=", "HEAD", stdout_as_string=False
    )
    return {p for p in out.decode("utf-8").split("\0") if p}


def _staged_files(repo: Repo) -> set[str]:
    """Return paths with staged changes."""
    out = repo.git.diff("--cached", "--name-only", "-z", stdout_as_string=False)
    return {p for p in out.decode("utf-8").split("\0") if p}


def _status(repo: Repo) -> list[str]:
    """Return ``git status --porcelain -z`` entries."""
    out = repo.git.status("--porcelain", "-z", stdout_as_string=False)
    return [e for e in out.decode("utf-8").split("\0") if e]


def _commit(repo: Repo, project_dir: Path, files: dict[str, str]) -> None:
    """Write files and commit them with mode 100644."""
    for name, content in files.items():
        path = project_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        repo.git.add("--", name)
    repo.git.commit("-m", "Add files")


@pytest.fixture
def mode_repo(git_repo_with_commit: tuple[Repo, Path]) -> tuple[Repo, Path]:
    """Repo with ``core.fileMode=false`` and a committed ``x.sh`` (100644)."""
    repo, project_dir = git_repo_with_commit
    repo.git.config("core.fileMode", "false")
    repo.git.config("core.autocrlf", "false")
    _commit(repo, project_dir, {"x.sh": "echo x", "a.txt": "a"})
    return repo, project_dir


class TestNeedsTempIndex:
    """Tests for the temp-index trigger."""

    @pytest.mark.parametrize(
        ("entry", "expected"),
        [
            (_entry("M", "100644", "100644"), False),
            (_entry("M", "100644", "100755"), True),
            (_entry("A", "000000", "100644"), False),
            (_entry("A", "000000", "100755"), True),
            (_entry("T", "100644", "120000"), True),
            (_entry("D", "100755", "000000"), False),
            (_entry("U", "000000", "000000"), False),
            (_entry("M", "160000", "100644"), False),
            (_entry("M", "100644", "160000"), False),
            (_entry("A", "000000", "160000"), False),
        ],
    )
    def test_trigger(self, entry: DiffRawEntry, expected: bool) -> None:
        """Only a staged mode differing from HEAD's (or 100644) triggers."""
        assert _needs_temp_index([entry]) is expected

    def test_empty(self) -> None:
        """No staged entries never trigger."""
        assert _needs_temp_index([]) is False


@pytest.mark.git_integration
class TestCommitPathsMode:
    """Tests for commit_paths with a staged mode change."""

    def test_mode_only_change(self, mode_repo: tuple[Repo, Path]) -> None:
        """A staged mode-only change is committed and leaves nothing staged."""
        repo, project_dir = mode_repo
        repo.git.update_index("--chmod=+x", "--", "x.sh")

        result = commit_paths("Make x executable", [Path("x.sh")], project_dir)

        assert result["success"] is True, result
        assert _head_mode(repo, "x.sh") == "100755"
        assert _head_files(repo) == {"x.sh"}
        assert not _staged_files(repo)

    def test_mode_and_content_change(self, mode_repo: tuple[Repo, Path]) -> None:
        """A mode and a content change on the same path are both committed."""
        repo, project_dir = mode_repo
        (project_dir / "x.sh").write_text("echo changed", encoding="utf-8")
        repo.git.update_index("--chmod=+x", "--", "x.sh")

        result = commit_paths("Change x", [Path("x.sh")], project_dir)

        assert result["success"] is True, result
        assert _head_mode(repo, "x.sh") == "100755"
        assert repo.git.show("HEAD:x.sh") == "echo changed"
        assert not _staged_files(repo)

    def test_other_staged_path_stays_staged(self, mode_repo: tuple[Repo, Path]) -> None:
        """A path staged outside ``paths`` is neither committed nor unstaged."""
        repo, project_dir = mode_repo
        repo.git.update_index("--chmod=+x", "--", "x.sh")
        (project_dir / "y.txt").write_text("y", encoding="utf-8")
        repo.git.add("--", "y.txt")

        result = commit_paths("Mode", [Path("x.sh")], project_dir)

        assert result["success"] is True, result
        assert _head_files(repo) == {"x.sh"}
        assert _head_mode(repo, "y.txt") == ""
        assert _staged_files(repo) == {"y.txt"}

    def test_mode_change_with_unstaged_content_change(
        self, mode_repo: tuple[Repo, Path]
    ) -> None:
        """An unstaged change on another given path is committed too."""
        repo, project_dir = mode_repo
        repo.git.update_index("--chmod=+x", "--", "x.sh")
        (project_dir / "a.txt").write_text("a2", encoding="utf-8")

        result = commit_paths("Both", [Path("x.sh"), Path("a.txt")], project_dir)

        assert result["success"] is True, result
        assert _head_files(repo) == {"x.sh", "a.txt"}
        assert _head_mode(repo, "x.sh") == "100755"
        assert repo.git.show("HEAD:a.txt") == "a2"
        assert not _staged_files(repo)
        assert not _status(repo)

    def test_index_only_mode_with_filemode_true_is_nothing_to_commit(
        self, mode_repo: tuple[Repo, Path]
    ) -> None:
        """With ``core.fileMode=true`` the worktree mode wins: nothing to commit."""
        repo, project_dir = mode_repo
        repo.git.config("core.fileMode", "true")
        repo.git.update_index("--chmod=+x", "--", "x.sh")
        head_before = repo.head.commit.hexsha

        result = commit_paths("Mode", [Path("x.sh")], project_dir)

        assert result["success"] is False
        assert result["error_category"] == "nothing_to_commit"
        assert repo.head.commit.hexsha == head_before

    def test_intent_to_add_with_mode_change(self, mode_repo: tuple[Repo, Path]) -> None:
        """An intent-to-add path is committed with its content."""
        repo, project_dir = mode_repo
        (project_dir / "new.txt").write_text("new", encoding="utf-8")
        repo.git.add("-N", "--", "new.txt")
        repo.git.update_index("--chmod=+x", "--", "x.sh")

        result = commit_paths("ITA", [Path("new.txt"), Path("x.sh")], project_dir)

        assert result["success"] is True, result
        assert _head_files(repo) == {"new.txt", "x.sh"}
        assert repo.git.show("HEAD:new.txt") == "new"
        assert _head_mode(repo, "x.sh") == "100755"
        assert not _status(repo)

    @pytest.mark.parametrize("fixture", ["git_repo_with_commit", "git_repo"])
    def test_new_executable_file(
        self, request: pytest.FixtureRequest, fixture: str
    ) -> None:
        """A new file staged ``+x`` is committed as 100755, born or unborn HEAD."""
        repo, project_dir = request.getfixturevalue(fixture)
        repo.git.config("core.fileMode", "false")
        (project_dir / "new.sh").write_text("echo new", encoding="utf-8")
        repo.git.add("--chmod=+x", "--", "new.sh")

        result = commit_paths("Add new.sh", [Path("new.sh")], project_dir)

        assert result["success"] is True, result
        assert _head_mode(repo, "new.sh") == "100755"
        assert not any(e.endswith("new.sh") for e in _status(repo))

    def test_remove_executable_bit(self, mode_repo: tuple[Repo, Path]) -> None:
        """A staged ``-x`` on a 100755 file is committed as 100644."""
        repo, project_dir = mode_repo
        repo.git.update_index("--chmod=+x", "--", "x.sh")
        repo.git.commit("-m", "Make executable")
        assert _head_mode(repo, "x.sh") == "100755"
        repo.git.update_index("--chmod=-x", "--", "x.sh")

        result = commit_paths("Not executable", [Path("x.sh")], project_dir)

        assert result["success"] is True, result
        assert _head_mode(repo, "x.sh") == "100644"
        assert not _staged_files(repo)

    def test_directory_path_with_untracked_file(
        self, mode_repo: tuple[Repo, Path]
    ) -> None:
        """The tool helper commits a directory's mode change and new file."""
        repo, project_dir = mode_repo
        _commit(repo, project_dir, {"tools/x.sh": "echo t"})
        repo.git.update_index("--chmod=+x", "--", "tools/x.sh")
        (project_dir / "tools" / "new.sh").write_text("echo n", encoding="utf-8")

        result = _commit_given_paths(project_dir, "Tools", ["tools"])

        assert not isinstance(result, str), result
        assert result["success"] is True, result
        assert _head_files(repo) == {"tools/x.sh", "tools/new.sh"}
        assert _head_mode(repo, "tools/x.sh") == "100755"
        assert not any(e.startswith("??") for e in _status(repo))

    def test_untracked_file_under_directory_is_validation_failed(
        self, mode_repo: tuple[Repo, Path]
    ) -> None:
        """``commit_paths`` itself rejects an untracked file under a directory."""
        repo, project_dir = mode_repo
        _commit(repo, project_dir, {"tools/x.sh": "echo t"})
        repo.git.update_index("--chmod=+x", "--", "tools/x.sh")
        (project_dir / "tools" / "new.sh").write_text("echo n", encoding="utf-8")

        result = commit_paths("Tools", [Path("tools")], project_dir)

        assert result["success"] is False
        assert result["error_category"] == "validation_failed"

    def test_non_ascii_path(self, mode_repo: tuple[Repo, Path]) -> None:
        """A non-ASCII path keeps its staged mode."""
        repo, project_dir = mode_repo
        name = "skript_ü_日本.sh"
        _commit(repo, project_dir, {name: "echo u"})
        repo.git.update_index("--chmod=+x", "--", name)

        result = commit_paths("Non-ASCII", [Path(name)], project_dir)

        assert result["success"] is True, result
        assert _head_mode(repo, name) == "100755"
        assert _head_files(repo) == {name}

    def test_ghost_path_is_commit_failed(self, mode_repo: tuple[Repo, Path]) -> None:
        """A path git doesn't know fails the temp-index route and keeps the index."""
        repo, project_dir = mode_repo
        repo.git.update_index("--chmod=+x", "--", "x.sh")
        head_before = repo.head.commit.hexsha

        result = commit_paths("Ghost", [Path("x.sh"), Path("ghost.txt")], project_dir)

        assert result["success"] is False
        assert result["error_category"] == "commit_failed"
        assert repo.head.commit.hexsha == head_before
        assert _staged_files(repo) == {"x.sh"}
        assert repo.git.ls_files("-s", "--", "x.sh").startswith("100755")

    def test_merge_in_progress_is_commit_failed(
        self, mode_repo: tuple[Repo, Path]
    ) -> None:
        """A partial commit during a merge is refused with git's wording."""
        repo, project_dir = mode_repo
        main = repo.active_branch.name
        repo.git.checkout("-b", "other")
        _commit(repo, project_dir, {"b.txt": "b"})
        repo.git.checkout(main)
        repo.git.merge("--no-commit", "--no-ff", "other")
        repo.git.update_index("--chmod=+x", "--", "x.sh")
        head_before = repo.head.commit.hexsha

        result = commit_paths("Mode", [Path("x.sh")], project_dir)

        assert result["success"] is False
        assert result["error_category"] == "commit_failed"
        assert "cannot do a partial commit during a merge." in (result["error"] or "")
        assert result["returncode"] is None
        assert repo.head.commit.hexsha == head_before
        assert (Path(repo.git_dir) / "MERGE_HEAD").exists()

    def test_cherry_pick_in_progress_is_commit_failed(
        self, mode_repo: tuple[Repo, Path]
    ) -> None:
        """A partial commit during a cherry-pick is refused with git's wording."""
        repo, project_dir = mode_repo
        main = repo.active_branch.name
        _commit(repo, project_dir, {"c.txt": "base"})
        repo.git.checkout("-b", "other")
        _commit(repo, project_dir, {"c.txt": "other"})
        picked = repo.head.commit.hexsha
        repo.git.checkout(main)
        _commit(repo, project_dir, {"c.txt": "main"})
        with pytest.raises(GitCommandError):
            repo.git.cherry_pick(picked)
        repo.git.update_index("--chmod=+x", "--", "x.sh")
        head_before = repo.head.commit.hexsha

        result = commit_paths("Mode", [Path("x.sh")], project_dir)

        assert result["success"] is False
        assert result["error_category"] == "commit_failed"
        assert "cannot do a partial commit during a cherry-pick." in (
            result["error"] or ""
        )
        assert result["returncode"] is None
        assert repo.head.commit.hexsha == head_before
        assert (Path(repo.git_dir) / "CHERRY_PICK_HEAD").exists()
