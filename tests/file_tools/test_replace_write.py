"""Tests for the real run of replace_in_files."""

import os
import stat
from pathlib import Path

import pytest
from git import Repo

from mcp_workspace.file_tools import replace
from mcp_workspace.file_tools.access_rules import ACCESS_RULES_FILE
from mcp_workspace.file_tools.byte_writer import write_bytes_atomically
from mcp_workspace.file_tools.replace import (
    compile_replacement,
    list_targets,
    run_replace,
)
from mcp_workspace.file_tools.search_limits import RESULT_CHAR_LIMIT

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")

_NO_REPO = "No git repository: git diff does not show these changes"


def _write(root: Path, rel: str, data: bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _run(
    root: Path,
    pattern: str = "x",
    replacement: str = "y",
    glob: str = "*.txt",
    dry_run: bool = False,
    expected_count: int | None = None,
) -> str:
    regex = compile_replacement(pattern, replacement)
    targets = list_targets(root, glob)
    return run_replace(
        root,
        targets,
        regex,
        replacement,
        dry_run=dry_run,
        expected_count=expected_count,
    )


def _two_files(root: Path) -> tuple[str, str]:
    """Create two matching files and return them in the order they are written."""
    _write(root, "a.txt", b"x\n")
    _write(root, "b.txt", b"x\n")
    first, second = list_targets(root, "*.txt").files
    return first, second


def _fail_writes(monkeypatch: pytest.MonkeyPatch, *failing: int) -> None:
    """Let the writes with these 1-based call numbers raise OSError."""
    calls = 0

    def write(
        abs_path: Path, data: bytes, executable: bool, mode: int | None = None
    ) -> None:
        nonlocal calls
        calls += 1
        if calls in failing:
            raise OSError("disk full")
        write_bytes_atomically(abs_path, data, executable, mode=mode)

    monkeypatch.setattr(replace, "write_bytes_atomically", write)


class TestWriting:
    """A real run writes the new contents and nothing else."""

    def test_bytes_exact_with_mixed_line_endings(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\r\nkeep\nx\rx")

        _run(tmp_path)

        assert (tmp_path / "a.txt").read_bytes() == b"y\r\nkeep\ny\ry"

    @posix_only
    def test_file_mode_kept(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        os.chmod(tmp_path / "a.txt", 0o700)

        _run(tmp_path)

        assert stat.S_IMODE((tmp_path / "a.txt").stat().st_mode) == 0o700

    def test_unchanged_file_is_not_rewritten(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        os.utime(tmp_path / "a.txt", ns=(0, 0))

        reply = _run(tmp_path, "x", "x")

        assert (tmp_path / "a.txt").stat().st_mtime_ns == 0
        assert reply == "Replaced 1 matches, 0 files changed\na.txt   1 (unchanged)"

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")

        reply = _run(tmp_path, dry_run=True)

        assert reply.startswith("Preview, nothing written")
        assert (tmp_path / "a.txt").read_bytes() == b"x\n"


class TestRefusedRuns:
    """A refused run writes no file at all."""

    def test_expected_count_mismatch(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x x\n")

        with pytest.raises(ValueError, match="found 2 matches"):
            _run(tmp_path, expected_count=3)

        assert (tmp_path / "a.txt").read_bytes() == b"x x\n"

    def test_expected_count_match_writes(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x x\n")

        _run(tmp_path, expected_count=2)

        assert (tmp_path / "a.txt").read_bytes() == b"y y\n"

    def test_read_only_file(self, tmp_path: Path) -> None:
        _write(tmp_path, ACCESS_RULES_FILE, b"read-only /b.txt\n")
        _write(tmp_path, "a.txt", b"x\n")
        _write(tmp_path, "b.txt", b"x\n")

        with pytest.raises(ValueError, match="b.txt: No write access"):
            _run(tmp_path)

        assert (tmp_path / "a.txt").read_bytes() == b"x\n"
        assert (tmp_path / "b.txt").read_bytes() == b"x\n"

    @posix_only
    def test_file_in_read_only_folder(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        _write(tmp_path, "locked/b.txt", b"x\n")
        folder = tmp_path / "locked"
        os.chmod(folder, 0o500)
        try:
            if os.access(folder, os.W_OK):
                pytest.skip("this user can write into a read-only folder")

            preview = _run(tmp_path, dry_run=True)
            with pytest.raises(ValueError, match="locked/b.txt: no write permission"):
                _run(tmp_path)
        finally:
            os.chmod(folder, 0o700)

        assert "The real run will be refused" in preview
        assert "  locked/b.txt: no write permission" in preview.splitlines()
        assert (tmp_path / "a.txt").read_bytes() == b"x\n"

    def test_zero_matches(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")

        assert _run(tmp_path, "zzz") == "0 matches, nothing written"

    def test_zero_matches_with_expected_count(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")

        with pytest.raises(ValueError, match="found 0 matches"):
            _run(tmp_path, "zzz", expected_count=3)


class TestFailedWrite:
    """A failing write restores what was already written."""

    def test_first_file_restored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first, second = _two_files(tmp_path)
        _fail_writes(monkeypatch, 2)

        with pytest.raises(OSError, match=f"'{second}'.*disk full") as error:
            _run(tmp_path)

        assert first not in str(error.value)
        assert (tmp_path / first).read_bytes() == b"x\n"
        assert (tmp_path / second).read_bytes() == b"x\n"

    def test_missing_file_restored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        calls = 0

        def write(
            abs_path: Path, data: bytes, executable: bool, mode: int | None = None
        ) -> None:
            nonlocal calls
            calls += 1
            if calls == 1:
                abs_path.unlink()
                raise OSError("disk full")
            write_bytes_atomically(abs_path, data, executable, mode=mode)

        monkeypatch.setattr(replace, "write_bytes_atomically", write)

        with pytest.raises(OSError, match="disk full"):
            _run(tmp_path)

        assert (tmp_path / "a.txt").read_bytes() == b"x\n"

    def test_failing_restore_is_named(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first, second = _two_files(tmp_path)
        _fail_writes(monkeypatch, 2, 3)

        with pytest.raises(OSError, match=f"Could not restore: {first}"):
            _run(tmp_path)

        assert (tmp_path / first).read_bytes() == b"y\n"
        assert (tmp_path / second).read_bytes() == b"x\n"

    def test_failing_chmod(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first, second = _two_files(tmp_path)
        real = os.chmod
        calls = 0

        def chmod(path: Path, mode: int) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("not permitted")
            real(path, mode)

        monkeypatch.setattr(os, "chmod", chmod)

        with pytest.raises(OSError, match=f"'{second}'.*not permitted"):
            _run(tmp_path)

        assert (tmp_path / first).read_bytes() == b"x\n"
        assert (tmp_path / second).read_bytes() == b"x\n"
        assert sorted(path.name for path in tmp_path.iterdir()) == ["a.txt", "b.txt"]


class TestReply:
    """Totals, per-file counts and the size limit of the real-run reply."""

    def test_full_reply(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        _write(tmp_path, "b.txt", b"x x\nx\n")

        assert _run(tmp_path).splitlines() == [
            "Replaced 4 matches, 2 files changed",
            "b.txt   3",
            "a.txt   1",
            _NO_REPO,
        ]

    def test_unchanged_file_is_marked(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        _write(tmp_path, "b.txt", b"y y\n")

        assert _run(tmp_path, "[xy]", "y").splitlines() == [
            "Replaced 3 matches, 1 files changed",
            "b.txt   2 (unchanged)",
            "a.txt   1",
            _NO_REPO,
        ]

    def test_skipped_files_listed(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        _write(tmp_path, "bin.txt", b"\xff\n")

        lines = _run(tmp_path).splitlines()

        assert lines[-3:] == ["Skipped:", "  bin.txt: not UTF-8", _NO_REPO]

    def test_many_long_paths(self, tmp_path: Path) -> None:
        total = 400
        folder = "d" * 100
        for number in range(total):
            _write(tmp_path, f"{folder}/file{number:03}.txt", b"x\n")

        reply = _run(tmp_path)

        assert len(reply) <= RESULT_CHAR_LIMIT
        lines = reply.splitlines()
        listed = [line for line in lines if line.startswith(folder)]
        assert lines[len(listed) + 1] == f"… {total - len(listed)} more files"


@pytest.mark.git_integration
class TestUntracked:
    """Changes that git diff does not show are marked."""

    def test_untracked_and_exposed_files_are_marked(self, tmp_path: Path) -> None:
        _write(tmp_path, ".gitignore", b"ignored.txt\n")
        _write(tmp_path, ACCESS_RULES_FILE, b"read-write /ignored.txt\n")
        for name in ("tracked.txt", "new.txt", "ignored.txt"):
            _write(tmp_path, name, b"x\n")
        with Repo.init(tmp_path) as repo:
            repo.index.add(["tracked.txt"])

        lines = _run(tmp_path).splitlines()

        marked = "   1 (not shown by git diff)"
        assert lines[0] == "Replaced 3 matches, 3 files changed"
        assert sorted(line.split() for line in lines[1:]) == sorted(
            line.split()
            for line in (
                f"ignored.txt{marked}",
                f"new.txt{marked}",
                "tracked.txt   1",
            )
        )

    def test_workspace_below_repository_root(self, tmp_path: Path) -> None:
        workspace = tmp_path / "sub" / "workspace"
        for name in ("tracked.txt", "new.txt"):
            _write(workspace, name, b"x\n")
        with Repo.init(tmp_path) as repo:
            repo.index.add(["sub/workspace/tracked.txt"])

        lines = _run(workspace).splitlines()

        assert lines[0] == "Replaced 2 matches, 2 files changed"
        assert sorted(line.split() for line in lines[1:]) == sorted(
            line.split()
            for line in ("new.txt   1 (not shown by git diff)", "tracked.txt   1")
        )
