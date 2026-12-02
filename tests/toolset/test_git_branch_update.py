"""Real-clone tests for git_branch(update=True).

No test fetches in ``origin_clone`` itself: the tool's own fetch must bring
in every change pushed from the second clone.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import git
import pytest
from git import Repo

from mcp_workspace.toolset import tool_specs


def _git_branch(project_dir: Path, **kwargs: Any) -> str:
    """Call the git_branch tool of a fresh tool set."""
    spec = {s.name: s for s in tool_specs(project_dir)}["git_branch"]
    result: str = asyncio.run(spec.fn(**kwargs))
    return result


def _push_commit(clone: Path, branch: str, path: str, content: str) -> str:
    """Commit ``path`` on ``branch`` in ``clone`` and push it to origin.

    Returns:
        The full SHA of the pushed commit.
    """
    runner = git.Git(clone)
    runner.checkout(branch)
    (clone / path).write_text(content)
    runner.add(path)
    runner.commit("-m", f"change {path} on {branch}")
    runner.push("origin", f"refs/heads/{branch}:refs/heads/{branch}")
    return str(runner.rev_parse("HEAD"))


def _local_commit(clone: Path) -> str:
    """Commit ``local.txt`` in ``clone`` without pushing.

    Returns:
        The full SHA of the new HEAD.
    """
    runner = git.Git(clone)
    (clone / "local.txt").write_text("local\n")
    runner.add("local.txt")
    runner.commit("-m", "local commit")
    return str(runner.rev_parse("HEAD"))


def _head(clone: Path) -> str:
    """Return the full SHA of HEAD."""
    return str(git.Git(clone).rev_parse("HEAD"))


def _current(clone: Path) -> str:
    """Return the checked-out branch name."""
    return Repo(clone).active_branch.name


def _push_tracking_branch(clone: Path, branch: str, commit: bool) -> None:
    """Create ``branch`` in ``clone``, push it with -u, then return to main."""
    runner = git.Git(clone)
    runner.checkout("-b", branch)
    if commit:
        (clone / f"{branch}.txt").write_text(f"{branch}\n")
        runner.add(f"{branch}.txt")
        runner.commit("-m", f"start {branch}")
    runner.push("-u", "origin", branch)
    runner.checkout("main")


@pytest.mark.git_integration
class TestGitBranchUpdate:
    """git_branch(update=True) switching and fast-forwarding."""

    def test_branch_only_on_origin(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """A branch pushed elsewhere is fetched and checked out with tracking."""
        git.Git(make_clone("other")).push("origin", "main:refs/heads/remote-only")

        result = _git_branch(origin_clone, name="remote-only", update=True)

        assert result == "Switched to remote-only; already up to date"
        tracking = Repo(origin_clone).branches["remote-only"].tracking_branch()
        assert tracking is not None
        assert tracking.name == "origin/remote-only"

    def test_already_on_branch_updated(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """The current branch is fast-forwarded to the pushed commit."""
        old = _head(origin_clone)
        pushed = _push_commit(make_clone("other"), "main", "other.txt", "x\n")

        result = _git_branch(origin_clone, name="main", update=True)

        assert result == f"Already on main; updated {old[:7]}..{pushed[:7]} (1 commit)"
        assert _head(origin_clone) == pushed

    def test_switch_and_update(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """Switching to a stale tracking branch fast-forwards it."""
        _push_tracking_branch(origin_clone, "feature", commit=True)
        old = str(git.Git(origin_clone).rev_parse("refs/heads/feature"))
        other = make_clone("other")
        _push_commit(other, "feature", "a.txt", "a\n")
        pushed = _push_commit(other, "feature", "b.txt", "b\n")

        result = _git_branch(origin_clone, name="feature", update=True)

        assert result == (
            f"Switched to feature; updated {old[:7]}..{pushed[:7]} (2 commits)"
        )
        assert _current(origin_clone) == "feature"
        assert _head(origin_clone) == pushed

    def test_nothing_new(self, origin_clone: Path) -> None:
        """Nothing new on either side is reported as up to date."""
        old = _head(origin_clone)

        result = _git_branch(origin_clone, name="main", update=True)

        assert result == "Already on main; already up to date"
        assert _head(origin_clone) == old

    def test_local_commits_only(self, origin_clone: Path) -> None:
        """Local-only commits are counted and left alone."""
        local = _local_commit(origin_clone)

        result = _git_branch(origin_clone, name="main", update=True)

        assert result == (
            "Already on main; already up to date (1 local commit not on origin)"
        )
        assert _head(origin_clone) == local

    def test_diverged(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """Commits on both sides are refused, HEAD unchanged."""
        local = _local_commit(origin_clone)
        _push_commit(make_clone("other"), "main", "other.txt", "x\n")

        result = _git_branch(origin_clone, name="main", update=True)

        assert result == (
            "Error: already on main, but not updated: diverged (1 local, 1 on origin)"
        )
        assert _head(origin_clone) == local

    def test_dirty_file_blocks_fast_forward(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """A local change to a file origin changed refuses the merge."""
        old = _head(origin_clone)
        _push_commit(make_clone("other"), "main", "README.md", "theirs\n")
        (origin_clone / "README.md").write_text("dirty\n")

        result = _git_branch(origin_clone, name="main", update=True)

        assert result.startswith(
            "Error: already on main, but not updated: fast-forward refused"
        )
        assert _head(origin_clone) == old
        assert (origin_clone / "README.md").read_text() == "dirty\n"

    def test_dirty_unrelated_file(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """A local change to a file origin did not touch survives the update."""
        old = _head(origin_clone)
        pushed = _push_commit(make_clone("other"), "main", "other.txt", "x\n")
        (origin_clone / "README.md").write_text("dirty\n")

        result = _git_branch(origin_clone, name="main", update=True)

        assert result == f"Already on main; updated {old[:7]}..{pushed[:7]} (1 commit)"
        assert _head(origin_clone) == pushed
        assert (origin_clone / "README.md").read_text() == "dirty\n"

    def test_autostash_config_ignored(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """merge.autoStash cannot turn the refusal into a stash and conflict."""
        git.Git(origin_clone).config("merge.autoStash", "true")
        old = _head(origin_clone)
        _push_commit(make_clone("other"), "main", "README.md", "theirs\n")
        (origin_clone / "README.md").write_text("dirty\n")

        result = _git_branch(origin_clone, name="main", update=True)

        assert result.startswith(
            "Error: already on main, but not updated: fast-forward refused"
        )
        assert _head(origin_clone) == old
        assert git.Git(origin_clone).stash("list") == ""
        content = (origin_clone / "README.md").read_text()
        assert "<<<<<<<" not in content
        assert content == "dirty\n"

    def test_branch_deleted_on_origin(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """The pruning fetch drops origin/<name>, so nothing is updated."""
        _push_tracking_branch(origin_clone, "gone", commit=False)
        git.Git(make_clone("other")).push("origin", "--delete", "gone")

        result = _git_branch(origin_clone, name="gone", update=True)

        assert result == "Switched to gone; no origin/gone, not updated"
        assert _current(origin_clone) == "gone"
        remote_refs = git.Git(origin_clone).for_each_ref("refs/remotes/origin/gone")
        assert remote_refs == ""

    def test_tag_named_like_remote_ref(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """A local tag ``origin/main`` does not shadow the remote-tracking ref."""
        old = _head(origin_clone)
        git.Git(origin_clone).tag("origin/main", "HEAD")
        pushed = _push_commit(make_clone("other"), "main", "other.txt", "x\n")

        result = _git_branch(origin_clone, name="main", update=True)

        assert result == f"Already on main; updated {old[:7]}..{pushed[:7]} (1 commit)"
        assert _head(origin_clone) == pushed

    def test_switch_blocked_by_dirty_file(self, origin_clone: Path) -> None:
        """A dirty file the checkout would overwrite fails the switch."""
        runner = git.Git(origin_clone)
        runner.checkout("-b", "other")
        (origin_clone / "README.md").write_text("other\n")
        runner.commit("-am", "change on other")
        runner.checkout("main")
        (origin_clone / "README.md").write_text("dirty\n")

        result = _git_branch(origin_clone, name="other", update=True)

        assert result.startswith("Error: git checkout failed")
        assert _current(origin_clone) == "main"

    def test_name_on_neither_side(self, origin_clone: Path) -> None:
        """An unknown name is refused after the fetch, without the fetch hint."""
        result = _git_branch(origin_clone, name="no-such-branch", update=True)

        assert result == (
            "Error: branch 'no-such-branch' not found locally or as "
            "origin/no-such-branch after fetching origin"
        )
        assert _current(origin_clone) == "main"
        assert "no-such-branch" not in [b.name for b in Repo(origin_clone).branches]


@pytest.mark.git_integration
class TestGitBranchUpdateCreate:
    """git_branch(update=True) fetch failures and create=True."""

    def test_no_origin_remote(self, origin_clone: Path) -> None:
        """Without origin the fetch fails and nothing changes."""
        git.Git(origin_clone).remote("remove", "origin")
        old = _head(origin_clone)

        result = _git_branch(origin_clone, name="main", update=True)

        assert result.startswith("Error: git fetch")
        assert _current(origin_clone) == "main"
        assert _head(origin_clone) == old

    def test_create_from_fetched_base(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """create=True starts from the freshly fetched origin/main."""
        pushed = _push_commit(make_clone("other"), "main", "other.txt", "x\n")

        result = _git_branch(
            origin_clone, name="feature", create=True, base="origin/main", update=True
        )

        assert result == f"Created feature from origin/main ({pushed[:7]})"
        assert _current(origin_clone) == "feature"
        assert _head(origin_clone) == pushed

    def test_create_name_just_pushed(
        self, origin_clone: Path, make_clone: Callable[[str], Path]
    ) -> None:
        """The fetch reveals origin/<name>, so create=True is refused."""
        git.Git(make_clone("other")).push("origin", "main:refs/heads/feature")

        result = _git_branch(origin_clone, name="feature", create=True, update=True)

        assert result.startswith("Error: origin/feature already exists; ")
        assert _current(origin_clone) == "main"
