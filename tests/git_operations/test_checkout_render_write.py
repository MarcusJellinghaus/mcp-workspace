"""Tests for ``CheckoutRepo.render``, ``hash_bytes_at``, ``hash_worktree``, ``stage_mode``."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import pytest
from git import Repo

from mcp_workspace.git_operations.checkout_render import CheckoutRepo, open_checkout

pytestmark = pytest.mark.git_integration

_RUN_GIT_RAW = "mcp_workspace.git_operations.checkout_render.run_git_raw"

_LF = b"one\ntwo\n"
_CRLF = b"one\r\ntwo\r\n"


@dataclass(frozen=True)
class Pair:
    """An opened workspace checkout with the reference blobs it can read."""

    checkout: CheckoutRepo
    ws: Path
    lf_blob: str
    crlf_blob: str


def _init(path: Path) -> Repo:
    """Create a repository with byte-exact line endings."""
    path.mkdir()
    repo = Repo.init(path)
    with repo.config_writer() as config:
        config.set_value("user", "name", "Test User")
        config.set_value("user", "email", "test@example.com")
        config.set_value("commit", "gpgsign", "false")
        config.set_value("core", "autocrlf", "false")
    return repo


def _object_files(ws: Path) -> list[Path]:
    """Every file under the workspace's object store."""
    return sorted(p for p in (ws / ".git" / "objects").rglob("*") if p.is_file())


@pytest.fixture
def pair(tmp_path: Path) -> Iterator[Pair]:
    """A reference repo with an LF and a CRLF blob, and a workspace reading them.

    The workspace has ``core.fileMode=false``, ``core.safecrlf=warn``, ``*.bat``
    as ``text eol=crlf``, ``*.unix`` as ``text eol=lf`` and ``ignored.sh`` ignored.
    """
    ref = _init(tmp_path / "ref")
    root = Path(ref.working_dir)
    (root / "lf.txt").write_bytes(_LF)
    (root / "crlf.txt").write_bytes(_CRLF)
    ref.git.add("--", "lf.txt", "crlf.txt")
    ref.git.commit("-q", "-m", "blobs")
    lf_blob = ref.git.rev_parse("HEAD:lf.txt")
    crlf_blob = ref.git.rev_parse("HEAD:crlf.txt")
    ref.close()

    ws_repo = _init(tmp_path / "ws")
    with ws_repo.config_writer() as config:
        config.set_value("core", "fileMode", "false")
        config.set_value("core", "safecrlf", "warn")
    ws = Path(ws_repo.working_dir)
    ws_repo.close()
    (ws / ".gitattributes").write_bytes(b"*.bat text eol=crlf\n*.unix text eol=lf\n")
    (ws / ".gitignore").write_bytes(b"ignored.sh\n")

    with open_checkout(ws, str(root / ".git" / "objects")) as opened:
        assert opened is not None
        yield Pair(opened, ws, lf_blob, crlf_blob)


class TestRender:
    """Rendering a reference blob as checkout would write it."""

    def test_eol_crlf_path(self, pair: Pair) -> None:
        """An LF blob at an ``eol=crlf`` path renders with CRLF."""
        assert pair.checkout.render(pair.lf_blob, "a.bat") == _CRLF

    def test_path_without_attributes(self, pair: Pair) -> None:
        """At a path without attributes the bytes are unchanged."""
        assert pair.checkout.render(pair.lf_blob, "a.txt") == _LF

    def test_trailing_newline_kept(self, pair: Pair) -> None:
        """The final newline of the blob is not stripped."""
        assert pair.checkout.render(pair.crlf_blob, "a.txt").endswith(b"\r\n")

    def test_unknown_blob(self, pair: Pair) -> None:
        """A blob git cannot find is a ``ValueError`` naming the path."""
        with pytest.raises(ValueError, match="a.txt"):
            pair.checkout.render("0" * 40, "a.txt")

    def test_without_alternates(self, pair: Pair) -> None:
        """Without the reference's objects the blob is not found."""
        bare = CheckoutRepo(
            repo=pair.checkout.repo,
            file_mode=pair.checkout.file_mode,
            object_format=pair.checkout.object_format,
            alternates=None,
        )
        with pytest.raises(ValueError):
            bare.render(pair.lf_blob, "a.txt")


class TestHash:
    """Hashing content and workspace files with their attributes."""

    def test_round_trip(self, pair: Pair) -> None:
        """An LF blob rendered at ``eol=crlf`` hashes back to itself."""
        rendered = pair.checkout.render(pair.lf_blob, "a.bat")
        assert pair.checkout.hash_bytes_at(rendered, "a.bat") == pair.lf_blob

    def test_not_round_trippable(self, pair: Pair) -> None:
        """A CRLF blob at a ``text eol=lf`` path hashes to a different blob."""
        rendered = pair.checkout.render(pair.crlf_blob, "a.unix")
        assert pair.checkout.hash_bytes_at(rendered, "a.unix") != pair.crlf_blob

    def test_hash_worktree_applies_attributes(self, pair: Pair) -> None:
        """A CRLF file at an ``eol=crlf`` path hashes to the LF blob."""
        (pair.ws / "w.bat").write_bytes(_CRLF)
        assert pair.checkout.hash_worktree("w.bat") == pair.lf_blob

    def test_hash_worktree_missing_file(self, pair: Pair) -> None:
        """A missing file is a ``ValueError`` naming the path."""
        with pytest.raises(ValueError, match="missing.txt"):
            pair.checkout.hash_worktree("missing.txt")

    def test_hash_bytes_at_failure_removes_temp(self, pair: Pair) -> None:
        """A failing ``hash-object`` raises and still removes the temp file."""
        seen: list[str] = []

        def fail(*args: str, **_: object) -> tuple[int, bytes, str]:
            seen.append(args[-1])
            return 128, b"", "fatal: cannot hash"

        with patch(_RUN_GIT_RAW, side_effect=fail):
            with pytest.raises(ValueError, match="fatal: cannot hash"):
                pair.checkout.hash_bytes_at(_LF, "a.txt")
        assert len(seen) == 1
        assert not Path(seen[0]).exists()

    def test_temp_file_outside_repo(self, pair: Pair) -> None:
        """The temp file is hashed outside the repository and then removed."""
        seen: list[str] = []

        def record(*args: str, **_: object) -> tuple[int, bytes, str]:
            seen.append(args[-1])
            return 0, b"abc\n", ""

        with patch(_RUN_GIT_RAW, side_effect=record):
            assert pair.checkout.hash_bytes_at(_LF, "a.txt") == "abc"
        tmp = Path(seen[0])
        assert not tmp.resolve().is_relative_to(pair.ws.resolve())
        assert not tmp.exists()

    def test_no_objects_written(self, pair: Pair) -> None:
        """Rendering and hashing leave the workspace's object store unchanged."""
        (pair.ws / "w.bat").write_bytes(_CRLF)
        before = _object_files(pair.ws)
        rendered = pair.checkout.render(pair.lf_blob, "a.bat")
        pair.checkout.hash_bytes_at(rendered, "a.bat")
        pair.checkout.hash_worktree("w.bat")
        assert _object_files(pair.ws) == before


class TestStageMode:
    """Staging a file with an explicit executable bit."""

    def test_executable(self, pair: Pair) -> None:
        """``+x`` stages an untracked file as ``100755`` despite fileMode false."""
        (pair.ws / "untracked.sh").write_bytes(_LF)
        ok, _ = pair.checkout.stage_mode("untracked.sh", True)
        assert ok
        assert pair.checkout.read_index()["untracked.sh"].mode == "100755"

    def test_not_executable(self, pair: Pair) -> None:
        """``-x`` stages a file as ``100644``."""
        (pair.ws / "plain.sh").write_bytes(_LF)
        assert pair.checkout.stage_mode("plain.sh", True)[0]
        assert pair.checkout.stage_mode("plain.sh", False)[0]
        assert pair.checkout.read_index()["plain.sh"].mode == "100644"

    def test_ignored_path_refused(self, pair: Pair) -> None:
        """An ignored untracked path is not forced: False, stderr, no entry."""
        (pair.ws / "ignored.sh").write_bytes(_LF)
        ok, err = pair.checkout.stage_mode("ignored.sh", True)
        assert not ok
        assert err.strip()
        assert "ignored.sh" not in pair.checkout.read_index()

    def test_safecrlf_warning_in_stderr(self, pair: Pair) -> None:
        """A non-round-trippable file stages with the ``core.safecrlf`` warning."""
        (pair.ws / "w.unix").write_bytes(_CRLF)
        ok, err = pair.checkout.stage_mode("w.unix", False)
        assert ok
        assert "CRLF" in err
