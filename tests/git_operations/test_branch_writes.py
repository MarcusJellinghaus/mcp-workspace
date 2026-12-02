"""Tests for the GitResult branch create/switch/delete functions."""

from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import git
import pytest
from git import Repo

from mcp_workspace.git_operations.branches import (
    create_and_switch_branch,
    delete_local_branch_force,
    fast_forward_current_branch,
    switch_branch,
)


def _upstream(repo: Repo, name: str) -> str | None:
    """Return the upstream of a local branch as ``origin/<b>``, or None."""
    tracking = repo.branches[name].tracking_branch()
    return tracking.name if tracking is not None else None


def _current(repo: Repo) -> str:
    """Return the checked-out branch name."""
    return repo.active_branch.name


def _commit_on_new_branch(project_dir: Path, name: str, content: str) -> None:
    """Commit ``README.md`` with ``content`` on a new branch, then return to main."""
    runner = git.Git(project_dir)
    runner.checkout("-b", name)
    (project_dir / "README.md").write_text(content)
    runner.commit("-am", f"change on {name}")
    runner.checkout("main")


@pytest.mark.git_integration
class TestCreateAndSwitchBranch:
    """create_and_switch_branch against a real clone."""

    def test_from_head(self, origin_clone: Path) -> None:
        """Without a start ref the branch starts at HEAD and has no upstream."""
        result = create_and_switch_branch(origin_clone, "feature")

        repo = Repo(origin_clone)
        assert result["success"] is True
        assert result["error"] is None
        assert _current(repo) == "feature"
        assert _upstream(repo, "feature") is None

    def test_from_local_ref(self, origin_clone: Path) -> None:
        """A local start ref puts the new branch at that ref's tip."""
        _commit_on_new_branch(origin_clone, "other", "other\n")
        repo = Repo(origin_clone)
        repo.git.checkout("other")
        main_sha = repo.git.rev_parse("refs/heads/main")

        result = create_and_switch_branch(origin_clone, "feature", "refs/heads/main")

        assert result["success"] is True
        assert _current(repo) == "feature"
        assert repo.git.rev_parse("HEAD") == main_sha

    def test_from_remote_ref_no_track(self, origin_clone: Path) -> None:
        """``no_track`` leaves a branch started from origin without upstream."""
        result = create_and_switch_branch(
            origin_clone, "feature", "refs/remotes/origin/main", no_track=True
        )

        repo = Repo(origin_clone)
        assert result["success"] is True
        assert _current(repo) == "feature"
        assert _upstream(repo, "feature") is None

    def test_existing_name(self, origin_clone: Path) -> None:
        """Creating an existing branch fails with git's message."""
        result = create_and_switch_branch(origin_clone, "main")

        assert result["success"] is False
        assert result["error"] is not None
        assert result["returncode"] not in (None, 0)
        assert "already exists" in (result["stderr"] or "")


@pytest.mark.git_integration
class TestSwitchBranch:
    """switch_branch against a real clone."""

    def test_local_branch(self, origin_clone: Path) -> None:
        """An existing local branch is checked out."""
        repo = Repo(origin_clone)
        repo.git.branch("other")

        result = switch_branch(origin_clone, "other")

        assert result["success"] is True
        assert result["error"] is None
        assert _current(repo) == "other"

    def test_remote_only_branch(self, origin_clone: Path) -> None:
        """A name present only as origin/<name> becomes a tracking branch."""
        repo = Repo(origin_clone)
        repo.git.branch("remote-only")
        repo.git.push("origin", "refs/heads/remote-only:refs/heads/remote-only")
        repo.git.branch("-D", "remote-only")
        repo.git.fetch("origin")

        result = switch_branch(origin_clone, "remote-only")

        assert result["success"] is True
        assert _current(repo) == "remote-only"
        assert _upstream(repo, "remote-only") == "origin/remote-only"

    def test_unknown_branch(self, origin_clone: Path) -> None:
        """An unknown name is an error and creates nothing."""
        result = switch_branch(origin_clone, "no-such-branch")

        repo = Repo(origin_clone)
        assert result["success"] is False
        assert "git_branch(update=True) fetches first" in (result["error"] or "")
        assert "no-such-branch" not in [b.name for b in repo.branches]
        assert _current(repo) == "main"

    def test_blocked_by_dirty_file(self, origin_clone: Path) -> None:
        """A conflicting uncommitted change blocks the switch."""
        _commit_on_new_branch(origin_clone, "other", "other\n")
        (origin_clone / "README.md").write_text("dirty\n")

        result = switch_branch(origin_clone, "other")

        assert result["success"] is False
        assert result["error"] is not None
        assert "overwritten" in (result["stderr"] or "")
        assert _current(Repo(origin_clone)) == "main"


@pytest.mark.git_integration
class TestDeleteLocalBranchForce:
    """delete_local_branch_force against a real clone."""

    def test_unmerged_branch(self, origin_clone: Path) -> None:
        """An unmerged branch is deleted."""
        _commit_on_new_branch(origin_clone, "other", "other\n")

        result = delete_local_branch_force(origin_clone, "other")

        assert result["success"] is True
        assert "other" not in [b.name for b in Repo(origin_clone).branches]

    def test_current_branch(self, origin_clone: Path) -> None:
        """The checked-out branch cannot be deleted."""
        result = delete_local_branch_force(origin_clone, "main")

        assert result["success"] is False
        assert result["error"] is not None
        assert "main" in [b.name for b in Repo(origin_clone).branches]


def _push_from_other_clone(
    make_clone: Callable[[str], Path], filename: str = "other.txt"
) -> None:
    """Commit ``filename`` in a second clone and push it to origin's ``main``."""
    other = make_clone("other")
    (other / filename).write_text("from other clone\n")
    runner = git.Git(other)
    runner.add(filename)
    runner.commit("-m", f"other clone changes {filename}")
    runner.push("origin", "main")


def _local_commit(project_dir: Path) -> None:
    """Commit a new file on the checked-out branch, without pushing."""
    (project_dir / "local.txt").write_text("local\n")
    runner = git.Git(project_dir)
    runner.add("local.txt")
    runner.commit("-m", "local commit")


def _setup_up_to_date_local_only(
    clone: Path, _make_clone: Callable[[str], Path]
) -> None:
    _local_commit(clone)


def _setup_diverged(clone: Path, make_clone: Callable[[str], Path]) -> None:
    _local_commit(clone)
    _push_from_other_clone(make_clone)
    git.Git(clone).fetch("origin")


def _setup_blocked(clone: Path, make_clone: Callable[[str], Path]) -> None:
    _push_from_other_clone(make_clone, "README.md")
    git.Git(clone).fetch("origin")
    (clone / "README.md").write_text("dirty\n")


def _setup_no_origin_branch(clone: Path, _make_clone: Callable[[str], Path]) -> None:
    git.Git(clone).checkout("-b", "local-only")


def _setup_tag_not_used(clone: Path, make_clone: Callable[[str], Path]) -> None:
    _push_from_other_clone(make_clone)
    runner = git.Git(clone)
    runner.fetch("origin")
    runner.tag("origin/main", "HEAD")


@pytest.mark.git_integration
class TestFastForwardCurrentBranch:
    """fast_forward_current_branch against a real clone."""

    def test_updated(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """New commits on origin/<branch> are fast-forwarded into the branch."""
        repo = Repo(origin_clone)
        old_head = repo.git.rev_parse("HEAD")
        _push_from_other_clone(make_clone)
        repo.git.fetch("origin")
        origin_tip = repo.git.rev_parse("refs/remotes/origin/main")

        result = fast_forward_current_branch(origin_clone)

        assert result["success"] is True
        assert result["error"] is None
        assert result["status"] == "updated"
        assert result["old_sha"] == old_head
        assert result["new_sha"] == origin_tip
        assert result["local_only"] == 0
        assert result["origin_only"] == 1
        assert repo.git.rev_parse("HEAD") == origin_tip

    @pytest.mark.parametrize(
        ("setup", "expected"),
        [
            pytest.param(
                _setup_up_to_date_local_only,
                ("up_to_date", True, 1, 0),
                id="up_to_date_local_only",
            ),
            pytest.param(_setup_diverged, ("diverged", False, 1, 1), id="diverged"),
            pytest.param(_setup_blocked, ("blocked", False, 0, 1), id="blocked"),
            pytest.param(
                _setup_no_origin_branch,
                ("no_origin_branch", False, 0, 0),
                id="no_origin_branch",
            ),
            pytest.param(
                _setup_tag_not_used, ("updated", True, 0, 1), id="tag_not_used"
            ),
        ],
    )
    def test_outcome(
        self,
        request: pytest.FixtureRequest,
        origin_clone: Path,
        make_clone: Callable[[str], Path],
        setup: Callable[[Path, Callable[[str], Path]], None],
        expected: tuple[str, bool, int, int],
    ) -> None:
        """Each repository state maps to its status, success flag and counts."""
        setup(origin_clone, make_clone)
        repo = Repo(origin_clone)
        head_before = repo.git.rev_parse("HEAD")
        case = request.node.callspec.id

        result = fast_forward_current_branch(origin_clone)

        status, success, local_only, origin_only = expected
        assert result["status"] == status
        assert result["success"] is success
        assert result["local_only"] == local_only
        assert result["origin_only"] == origin_only
        assert result["error"] is None
        assert result["old_sha"] == head_before
        if case == "tag_not_used":
            assert result["new_sha"] == repo.git.rev_parse("refs/remotes/origin/main")
            assert repo.git.rev_parse("HEAD") == result["new_sha"]
        else:
            assert result["new_sha"] == result["old_sha"]
            assert repo.git.rev_parse("HEAD") == head_before
        if case == "blocked":
            assert result["stderr"]
            assert (origin_clone / "README.md").read_text() == "dirty\n"

    def test_detached_head(self, origin_clone: Path) -> None:
        """A detached HEAD is an error and leaves HEAD where it was."""
        repo = Repo(origin_clone)
        repo.git.checkout("--detach")
        head_before = repo.git.rev_parse("HEAD")

        result = fast_forward_current_branch(origin_clone)

        assert result["success"] is False
        assert result["status"] == "error"
        assert "detached" in (result["error"] or "")
        assert repo.git.rev_parse("HEAD") == head_before

    def test_non_repository(self, tmp_path: Path) -> None:
        """A directory that is not a repository is an error result."""
        result = fast_forward_current_branch(tmp_path)

        assert result["success"] is False
        assert result["status"] == "error"
        assert "Not a git repository" in (result["error"] or "")


@pytest.mark.parametrize(
    "call",
    [
        lambda d: create_and_switch_branch(d, "-x"),
        lambda d: create_and_switch_branch(d, "feature", "--orphan"),
        lambda d: switch_branch(d, "-x"),
        lambda d: delete_local_branch_force(d, "-x"),
    ],
)
def test_option_like_argument(tmp_path: Path, call: Callable[[Path], object]) -> None:
    """An option-like name or start ref is rejected without running git."""
    with patch("mcp_workspace.git_operations.branches.run_git_raw") as run:
        result = call(tmp_path)

    run.assert_not_called()
    assert isinstance(result, dict)
    assert result["success"] is False
    assert result["returncode"] is None
    assert "must not start with '-'" in (result["error"] or "")


def test_non_repository(tmp_path: Path) -> None:
    """A directory that is not a repository is an error result."""
    result = switch_branch(tmp_path, "main")

    assert result["success"] is False
    assert "Not a git repository" in (result["error"] or "")
    assert result["returncode"] is None
