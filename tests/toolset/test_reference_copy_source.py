"""Tests for phase 1 of ``copy_reference_files``: ``read_sources``."""

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import git
import pytest

from mcp_workspace.git_operations.origin_fetch import FetchOutcome
from mcp_workspace.reference_projects import ReferenceProject
from mcp_workspace.toolset._context import WorkspaceContext
from mcp_workspace.toolset._reference_copy_source import (
    SourceBatch,
    SourceItem,
    read_sources,
)
from mcp_workspace.toolset._reference_freshness import FETCH_TIMEOUT_S, fallback_note

_FETCH_TARGET = "mcp_workspace.git_operations.origin_fetch.fetch_origin"
NAME = "ref"
MakeClone = Callable[[str], Path]


def _git(path: Path, *args: str) -> str:
    """Run a git command in ``path`` and return its stdout."""
    return str(git.Git(path).execute(["git", *args]))


def _ctx(tmp_path: Path, path: Path, interval: int = 15) -> WorkspaceContext:
    return WorkspaceContext(
        tmp_path / "ws",
        {NAME: ReferenceProject(name=NAME, path=path)},
        None,
        None,
        False,
        False,
        reference_fetch_interval_minutes=interval,
    )


@pytest.fixture
def fetch() -> Iterator[MagicMock]:
    """Mock ``fetch_origin`` with a successful, attempted fetch."""
    with patch(_FETCH_TARGET, return_value=FetchOutcome(True, None)) as mock:
        yield mock


@pytest.fixture
def ref_work(make_clone: MakeClone) -> Path:
    """Work clone whose ``origin/main`` holds ``run.sh`` (755), ``plain.txt`` and ``link``."""
    up = make_clone("up")
    (up / "run.sh").write_bytes(b"#!/bin/sh\necho hi\n")
    (up / "plain.txt").write_bytes(b"plain\r\n")
    _git(up, "config", "core.autocrlf", "false")
    _git(up, "add", "--", "run.sh", "plain.txt")
    _git(up, "update-index", "--chmod=+x", "run.sh")
    blob = _git(up, "hash-object", "-w", "--", "plain.txt")
    _git(up, "update-index", "--add", "--cacheinfo", f"120000,{blob},link")
    _git(up, "commit", "-q", "-m", "files")
    _git(up, "push", "-q", "origin", "HEAD:refs/heads/main")
    return make_clone("work")


def _has_tag(path: Path, tag: str) -> bool:
    """Tell whether ``refs/tags/<tag>`` exists in ``path``."""
    try:
        _git(path, "rev-parse", "--verify", "-q", f"refs/tags/{tag}")
    except git.GitCommandError:
        return False
    return True


@pytest.mark.git_integration
class TestGitReference:
    """A git reference is read at one commit with modes and blob ids."""

    def test_modes_blobs_commit_alternates(
        self, tmp_path: Path, ref_work: Path, fetch: MagicMock
    ) -> None:
        """Both files carry their mode and blob id; the batch names the commit."""
        batch = read_sources(
            _ctx(tmp_path, ref_work), NAME, ref_work, ["run.sh", "plain.txt"], None
        )
        sha = _git(ref_work, "rev-parse", "origin/main")
        assert (batch.ref, batch.commit, batch.notes) == ("origin/main", sha, [])
        assert len(batch.commit or "") == 40
        assert batch.object_format == "sha1"
        assert batch.alternates is not None
        assert batch.alternates.endswith("objects")
        assert (
            Path(batch.alternates).resolve()
            == (ref_work / ".git" / "objects").resolve()
        )
        assert batch.items == [
            SourceItem(
                data=b"#!/bin/sh\necho hi\n",
                mode="100755",
                blob=_git(ref_work, "rev-parse", f"{sha}:run.sh"),
            ),
            SourceItem(
                data=b"plain\r\n",
                mode="100644",
                blob=_git(ref_work, "rev-parse", f"{sha}:plain.txt"),
            ),
        ]
        fetch.assert_called_once_with(ref_work, timeout=FETCH_TIMEOUT_S)

    def test_per_item_refusals_do_not_abort(
        self, tmp_path: Path, ref_work: Path, fetch: MagicMock
    ) -> None:
        """A missing source and a symlink are refused; the valid one is read."""
        batch = read_sources(
            _ctx(tmp_path, ref_work),
            NAME,
            ref_work,
            ["missing.txt", "link", "../outside.txt", "plain.txt"],
            None,
        )
        missing, link, outside, plain = batch.items
        assert missing.data is None and missing.failed is None
        assert missing.refused is not None and "missing.txt" in missing.refused
        assert link.data is None and link.failed is None
        assert link.refused is not None and "symlink (120000)" in link.refused
        assert outside.refused is not None and "'..'" in outside.refused
        assert plain.data == b"plain\r\n"
        assert plain.refused is None and plain.failed is None

    def test_git_failure_is_a_failed_item(
        self, tmp_path: Path, ref_work: Path, fetch: MagicMock
    ) -> None:
        """A git error reading one entry fails that item only."""
        with patch(
            "mcp_workspace.git_operations.ref_snapshot.RefSnapshot.read_entry",
            side_effect=ValueError("Git error reading reference 'ref': boom"),
        ):
            batch = read_sources(
                _ctx(tmp_path, ref_work), NAME, ref_work, ["plain.txt"], None
            )
        assert batch.items == [
            SourceItem(failed="Git error reading reference 'ref': boom")
        ]

    def test_unresolved_ref_forces_one_fetch(
        self, tmp_path: Path, ref_work: Path, fetch: MagicMock
    ) -> None:
        """An unresolved ref fetches once more (forced), then raises."""
        with pytest.raises(ValueError, match="^Ref 'nope' is not in the clone") as info:
            read_sources(
                _ctx(tmp_path, ref_work), NAME, ref_work, ["plain.txt"], "nope"
            )
        assert "auto-fetch is off" not in str(info.value)
        assert fetch.call_count == 2

    def test_unresolved_ref_with_auto_fetch_off(
        self, tmp_path: Path, ref_work: Path, fetch: MagicMock
    ) -> None:
        """With interval 0 nothing is fetched and the message says why."""
        with pytest.raises(ValueError) as info:
            read_sources(
                _ctx(tmp_path, ref_work, interval=0),
                NAME,
                ref_work,
                ["plain.txt"],
                "nope",
            )
        assert str(info.value) == (
            f"Ref 'nope' is not in the clone of reference '{NAME}'; "
            "auto-fetch is off (reference_fetch_interval_minutes=0)"
        )
        fetch.assert_not_called()

    def test_ref_appears_after_forced_fetch(
        self, tmp_path: Path, ref_work: Path
    ) -> None:
        """The forced fetch is the one that makes the ref resolve."""
        existed_before_second_call: list[bool] = []

        def fake_fetch(path: Path, timeout: float) -> FetchOutcome:
            if mock.call_count == 2:
                existed_before_second_call.append(_has_tag(path, "v9"))
                _git(path, "tag", "v9", "origin/main")
            return FetchOutcome(True, None)

        with patch(_FETCH_TARGET, side_effect=fake_fetch) as mock:
            batch = read_sources(
                _ctx(tmp_path, ref_work), NAME, ref_work, ["plain.txt"], "v9"
            )
        assert mock.call_count == 2
        assert existed_before_second_call == [False]
        assert batch.ref == "v9"
        assert batch.commit == _git(ref_work, "rev-parse", "origin/main")
        assert batch.items[0].data == b"plain\r\n"

    def test_fetch_failure_note_on_whole_call_error(
        self, tmp_path: Path, ref_work: Path
    ) -> None:
        """A whole-call error carries the fetch-failure note."""
        with patch(_FETCH_TARGET, return_value=FetchOutcome(True, "boom")):
            with pytest.raises(ValueError) as info:
                read_sources(
                    _ctx(tmp_path, ref_work), NAME, ref_work, ["plain.txt"], "nope"
                )
        assert str(info.value).splitlines() == [
            f"Ref 'nope' is not in the clone of reference '{NAME}'",
            f"[reference {NAME}: fetch failed (boom)]",
        ]

    def test_repo_without_origin_reads_local_folder(
        self, tmp_path: Path, fetch: MagicMock
    ) -> None:
        """A git repo without origin is read from disk, with the fallback note."""
        repo = tmp_path / "local"
        repo.mkdir()
        git.Git(repo).init()
        (repo / "a.txt").write_bytes(b"a\r\n")
        batch = read_sources(_ctx(tmp_path, repo), NAME, repo, ["a.txt"], None)
        assert batch == SourceBatch(
            ref="local folder",
            commit=None,
            notes=[fallback_note(NAME)],
            alternates=None,
            object_format=None,
            items=[SourceItem(data=b"a\r\n")],
        )


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """A plain folder with a CRLF file, a gitignored file and a subfolder."""
    folder = tmp_path / "plain"
    (folder / "sub").mkdir(parents=True)
    (folder / "crlf.txt").write_bytes(b"one\r\ntwo\r\n")
    (folder / ".gitignore").write_text("secret.txt\n")
    (folder / "secret.txt").write_text("secret\n")
    return folder


class TestPlainFolder:
    """A folder that is not a git repository is read from disk."""

    def test_raw_bytes_and_refusals(
        self, tmp_path: Path, plain: Path, fetch: MagicMock
    ) -> None:
        """Raw bytes are kept; gitignored, missing and directory sources are refused."""
        batch = read_sources(
            _ctx(tmp_path, plain),
            NAME,
            plain,
            ["crlf.txt", "secret.txt", "missing.txt", "sub", "../x.txt"],
            None,
        )
        assert (batch.ref, batch.commit, batch.notes) == ("local folder", None, [])
        assert (batch.alternates, batch.object_format) == (None, None)
        crlf, secret, missing, sub, outside = batch.items
        assert crlf == SourceItem(data=b"one\r\ntwo\r\n")
        for item in (secret, missing, sub, outside):
            assert item.data is None and item.failed is None
            assert item.refused is not None
        assert secret.refused is not None and "secret.txt" in secret.refused
        assert missing.refused == (
            f"File 'missing.txt' is not in the local folder of reference '{NAME}'"
        )
        assert sub.refused == "Path 'sub' is not a file"

    def test_symlink_is_refused(
        self, tmp_path: Path, plain: Path, fetch: MagicMock
    ) -> None:
        """A real symlink is never followed."""
        try:
            os.symlink(plain / "crlf.txt", plain / "link.txt")
        except (OSError, NotImplementedError):
            pytest.skip("symlinks cannot be created here")
        batch = read_sources(_ctx(tmp_path, plain), NAME, plain, ["link.txt"], None)
        assert batch.items == [
            SourceItem(
                refused=f"Source 'link.txt' of reference '{NAME}' is a symlink; "
                "not copied"
            )
        ]

    def test_os_error_is_a_failed_item(
        self, tmp_path: Path, plain: Path, fetch: MagicMock
    ) -> None:
        """An OS error reading the file fails that item only."""
        with patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
            batch = read_sources(_ctx(tmp_path, plain), NAME, plain, ["crlf.txt"], None)
        assert batch.items == [SourceItem(failed="Could not read 'crlf.txt': denied")]

    def test_ref_on_plain_folder(
        self, tmp_path: Path, plain: Path, fetch: MagicMock
    ) -> None:
        """A ref needs a git repository."""
        with pytest.raises(ValueError) as info:
            read_sources(_ctx(tmp_path, plain), NAME, plain, ["crlf.txt"], "main")
        assert str(info.value) == (
            f"ref given, but reference '{NAME}' is not a git repository"
        )

    @pytest.mark.parametrize("ref", ["-x", "--all"])
    def test_option_like_ref(
        self, tmp_path: Path, plain: Path, fetch: MagicMock, ref: str
    ) -> None:
        """An option-like ref is a whole-call error."""
        with pytest.raises(ValueError, match="^Invalid ref: "):
            read_sources(_ctx(tmp_path, plain), NAME, plain, ["crlf.txt"], ref)
