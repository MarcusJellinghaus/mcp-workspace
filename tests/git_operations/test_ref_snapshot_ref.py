"""Tests for ``open_ref_snapshot(..., ref=)``: resolving a caller-supplied ref."""

# pylint cannot narrow open_ref_snapshot's RefSnapshot | RefFallback through
# _snapshot's isinstance check, so it reports every snapshot attribute.
# pylint: disable=no-member

from collections.abc import Callable
from pathlib import Path

import git
import pytest

from mcp_workspace.git_operations.ref_snapshot import (
    RefFallback,
    RefNotFoundError,
    RefSnapshot,
    open_ref_snapshot,
)

pytestmark = pytest.mark.git_integration

NAME = "proj"
MakeClone = Callable[[str], Path]


def _git(path: Path, *args: str) -> str:
    """Run a git command in ``path`` and return its stdout."""
    return str(git.Git(path).execute(["git", *args]))


def _commit(clone: Path, rel: str, data: bytes) -> str:
    """Write one file, commit it, and return the new HEAD SHA."""
    (clone / rel).write_bytes(data)
    _git(clone, "add", "--", rel)
    _git(clone, "commit", "-q", "-m", f"change {rel}")
    return _git(clone, "rev-parse", "HEAD")


def _snapshot(result: RefSnapshot | RefFallback) -> RefSnapshot:
    """Narrow an ``open_ref_snapshot`` result to a snapshot."""
    assert isinstance(result, RefSnapshot), result
    return result


class Refs:
    """A work clone and the SHAs of the refs it can resolve."""

    def __init__(self, work: Path, main: str, feature: str, tagged: str) -> None:
        self.work = work
        self.main = main
        self.feature = feature
        self.tagged = tagged


@pytest.fixture
def refs(make_clone: MakeClone) -> Refs:
    """Work clone with ``origin/main``, ``origin/feature`` and tags ``v1``/``v2``.

    The work clone also holds a local branch ``feature`` that points at main,
    not at ``origin/feature``.
    """
    up = make_clone("up")
    main = _commit(up, "main.txt", b"main\n")
    _git(up, "push", "-q", "origin", "HEAD:refs/heads/main")
    tagged = _commit(up, "tagged.txt", b"tagged\n")
    _git(up, "tag", "v1")
    _git(up, "tag", "-a", "v2", "-m", "annotated")
    _git(up, "push", "-q", "origin", "v1", "v2")
    feature = _commit(up, "feature.txt", b"feature\n")
    _git(up, "push", "-q", "origin", "HEAD:refs/heads/feature")
    work = make_clone("work")
    _git(work, "branch", "feature", main)
    return Refs(work=work, main=main, feature=feature, tagged=tagged)


class TestDefaultRef:
    """Without ``ref`` the origin default branch is read, as before."""

    def test_none_reads_default(self, refs: Refs) -> None:
        """``ref=None`` yields ``origin/main``."""
        with open_ref_snapshot(refs.work, NAME, ref=None) as result:
            snap = _snapshot(result)
            assert (snap.ref, snap.sha) == ("origin/main", refs.main)


class TestResolvedRefs:
    """Refs that resolve to a commit."""

    @pytest.mark.parametrize("ref", ["origin/feature", "feature"])
    def test_remote_tracking_branch_wins(self, refs: Refs, ref: str) -> None:
        """Both spellings read ``origin/feature``, not the local ``feature``."""
        with open_ref_snapshot(refs.work, NAME, ref=ref) as result:
            snap = _snapshot(result)
            assert (snap.ref, snap.sha) == ("origin/feature", refs.feature)

    @pytest.mark.parametrize("ref", ["v1", "v2"])
    def test_tags_peel_to_commit(self, refs: Refs, ref: str) -> None:
        """A lightweight and an annotated tag both yield the commit SHA."""
        with open_ref_snapshot(refs.work, NAME, ref=ref) as result:
            snap = _snapshot(result)
            assert (snap.ref, snap.sha) == (ref, refs.tagged)

    def test_full_sha(self, refs: Refs) -> None:
        """A full commit SHA resolves to itself, labelled as given."""
        with open_ref_snapshot(refs.work, NAME, ref=refs.tagged) as result:
            snap = _snapshot(result)
            assert (snap.ref, snap.sha) == (refs.tagged, refs.tagged)

    def test_short_sha(self, refs: Refs) -> None:
        """A short commit SHA resolves to the full SHA."""
        short = refs.tagged[:10]
        with open_ref_snapshot(refs.work, NAME, ref=short) as result:
            snap = _snapshot(result)
            assert (snap.ref, snap.sha) == (short, refs.tagged)

    def test_repo_without_origin(self, tmp_path: Path) -> None:
        """A repository without ``origin`` still resolves ``ref``."""
        repo = tmp_path / "local"
        repo.mkdir()
        git.Git(repo).init()
        _git(repo, "config", "user.name", "Test User")
        _git(repo, "config", "user.email", "test@example.com")
        _git(repo, "config", "commit.gpgsign", "false")
        sha = _commit(repo, "local.txt", b"local\n")
        _git(repo, "tag", "v1")
        with open_ref_snapshot(repo, NAME) as result:
            assert result is RefFallback.NO_DEFAULT
        with open_ref_snapshot(repo, NAME, ref="v1") as result:
            snap = _snapshot(result)
            assert (snap.ref, snap.sha) == ("v1", sha)


class TestUnresolvedRefs:
    """Refs that do not name a commit raise ``RefNotFoundError``."""

    def _assert_not_found(self, work: Path, ref: str) -> None:
        with pytest.raises(RefNotFoundError) as info:
            with open_ref_snapshot(work, NAME, ref=ref):
                pass
        assert str(info.value) == (
            f"Ref '{ref}' is not in the clone of reference '{NAME}'"
        )

    def test_missing_ref(self, refs: Refs) -> None:
        """An unknown name is not found."""
        self._assert_not_found(refs.work, "no-such-branch")

    def test_stripped_name_not_reused(self, refs: Refs) -> None:
        """``origin/v1`` does not fall back to the tag ``v1``."""
        self._assert_not_found(refs.work, "origin/v1")

    @pytest.mark.parametrize("suffix", ["^{tree}", ":main.txt"])
    def test_non_commit_object(self, refs: Refs, suffix: str) -> None:
        """A tree or a blob SHA is not a commit."""
        sha = _git(refs.work, "rev-parse", f"{refs.main}{suffix}")
        self._assert_not_found(refs.work, sha)

    def test_is_a_value_error(self) -> None:
        """Callers catching ``ValueError`` also catch ``RefNotFoundError``."""
        assert issubclass(RefNotFoundError, ValueError)


class TestRejectedRefs:
    """Option-like refs and folders that are not repositories."""

    @pytest.mark.parametrize("ref", ["-x", "--all"])
    def test_option_like(self, tmp_path: Path, ref: str) -> None:
        """An option-like ref is refused before the folder is opened."""
        with pytest.raises(ValueError, match=r"^Invalid ref: ") as info:
            with open_ref_snapshot(tmp_path / "missing", NAME, ref=ref):
                pass
        assert not isinstance(info.value, RefNotFoundError)

    def test_plain_folder(self, tmp_path: Path) -> None:
        """A plain folder yields ``NOT_A_REPO`` even with ``ref``."""
        folder = tmp_path / "plain"
        folder.mkdir()
        with open_ref_snapshot(folder, NAME, ref="v1") as result:
            assert result is RefFallback.NOT_A_REPO
