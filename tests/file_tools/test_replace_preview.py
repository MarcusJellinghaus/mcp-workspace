"""Tests for the preview reply of replace_in_files."""

import os
from pathlib import Path

from mcp_workspace.file_tools.access_rules import ACCESS_RULES_FILE
from mcp_workspace.file_tools.replace import (
    compile_replacement,
    format_preview,
    list_targets,
    plan_replacements,
)
from mcp_workspace.file_tools.search_limits import RESULT_CHAR_LIMIT, SKIPPED_LIMIT


def _write(root: Path, rel: str, data: bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _preview(
    root: Path,
    pattern: str,
    replacement: str,
    glob: str = "*.txt",
    expected_count: int | None = None,
) -> str:
    regex = compile_replacement(pattern, replacement)
    targets = list_targets(root, glob)
    plan = plan_replacements(root, targets.files, regex, replacement)
    return format_preview(targets, plan, expected_count)


class TestPreview:
    """Totals, per-file counts, samples and the inputs of the real run."""

    def test_full_reply(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        _write(tmp_path, "b.txt", b"one\nx x\nx\n")

        assert _preview(tmp_path, "x", "y").splitlines() == [
            "Preview, nothing written: 4 matches in 2 files",
            "b.txt   3",
            "a.txt   1",
            "Samples:",
            "  b.txt:2",
            "  - x x",
            "  + y y",
            "  a.txt:1",
            "  - x",
            "  + y",
            "To write: dry_run=false, expected_count=4",
        ]

    def test_ties_keep_file_order(self, tmp_path: Path) -> None:
        for name in ("c.txt", "a.txt", "b.txt"):
            _write(tmp_path, name, b"x\n")
        order = list_targets(tmp_path, "*.txt").files

        lines = _preview(tmp_path, "x", "y").splitlines()

        assert [line.split()[0] for line in lines[1:4]] == order

    def test_unchanged_file_is_marked_and_not_sampled(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")

        reply = _preview(tmp_path, "x", "x")

        assert "a.txt   1 (unchanged)" in reply.splitlines()
        assert "Samples:" not in reply

    def test_samples_from_five_files_with_most_matches(self, tmp_path: Path) -> None:
        for number in range(1, 8):
            _write(tmp_path, f"f{number}.txt", b"x\n" * number)

        lines = _preview(tmp_path, "x", "y").splitlines()

        sampled = [line.strip() for line in lines if line.endswith(":1")]
        assert sampled == [f"f{number}.txt:1" for number in (7, 6, 5, 4, 3)]

    def test_writes_nothing(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\r\n")
        os.utime(tmp_path / "a.txt", ns=(0, 0))

        _preview(tmp_path, "x", "y")

        assert [path.name for path in tmp_path.iterdir()] == ["a.txt"]
        assert (tmp_path / "a.txt").read_bytes() == b"x\r\n"
        assert (tmp_path / "a.txt").stat().st_mtime_ns == 0


class TestNoMatches:
    """Zero matches give a short reply without a "To write" line."""

    def test_first_line_only(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")

        assert _preview(tmp_path, "zzz", "y") == "0 matches, nothing written"

    def test_followed_by_notes_and_skipped(self, tmp_path: Path) -> None:
        _write(tmp_path, "bin.txt", b"\xff\n")
        _write(tmp_path, ACCESS_RULES_FILE, b"readonly /a.txt\n")

        lines = _preview(tmp_path, "zzz", "y").splitlines()

        assert lines[0] == "0 matches, nothing written"
        assert lines[1].startswith("WARNING:")
        assert lines[2:] == ["Skipped:", "  bin.txt: not UTF-8"]


class TestExpectedCount:
    """A preview reports a differing expected_count and is not refused."""

    def test_mismatch_is_reported(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x x\n")

        lines = _preview(tmp_path, "x", "y", expected_count=5).splitlines()

        assert "expected_count=5 differs: found 2 matches" in lines
        assert lines[-1] == "To write: dry_run=false, expected_count=2"

    def test_match_is_silent(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x x\n")

        assert "differs" not in _preview(tmp_path, "x", "y", expected_count=2)

    def test_mismatch_without_matches(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")

        reply = _preview(tmp_path, "zzz", "y", expected_count=3)

        assert "expected_count=3 differs: found 0 matches" in reply


class TestRefusalsAndSkips:
    """Refused and skipped files are listed."""

    def test_read_only_file_blocks_real_run(self, tmp_path: Path) -> None:
        _write(tmp_path, ACCESS_RULES_FILE, b"read-only /a.txt\n")
        _write(tmp_path, "a.txt", b"x\n")

        reply = _preview(tmp_path, "x", "y")

        lines = reply.splitlines()
        header = lines.index("The real run will be refused, no write access:")
        assert lines[header + 1].startswith("  a.txt: No write access to 'a.txt'")
        assert "To write" not in reply

    def test_skipped_files_capped(self, tmp_path: Path) -> None:
        total = SKIPPED_LIMIT + 3
        for number in range(total):
            _write(tmp_path, f"bin{number:02}.txt", b"\xff\n")

        lines = _preview(tmp_path, "x", "y").splitlines()

        assert len([line for line in lines if line.endswith(": not UTF-8")]) == (
            SKIPPED_LIMIT
        )
        assert lines[-1] == f"… {total} files skipped in total"


class TestSizeLimit:
    """The reply stays within the limit of search results."""

    def test_many_long_paths_and_lines(self, tmp_path: Path) -> None:
        total = 400
        folder = "d" * 100
        data = b"a" * 1000 + b"x" + b"b" * 1000 + b"\n"
        for number in range(total):
            _write(tmp_path, f"{folder}/file{number:03}.txt", data)

        reply = _preview(tmp_path, "x", "y")

        assert len(reply) <= RESULT_CHAR_LIMIT
        lines = reply.splitlines()
        samples = lines.index("Samples:")
        listed = [line for line in lines[1:samples] if line.startswith(folder)]
        assert lines[samples - 1] == f"… {total - len(listed)} more files"
        assert all(len(line) <= 206 for line in lines if line.startswith("  - "))
        assert lines[-1] == f"To write: dry_run=false, expected_count={total}"

    def test_many_refusals(self, tmp_path: Path) -> None:
        folder = "d" * 100
        _write(tmp_path, ACCESS_RULES_FILE, f"read-only /{folder}/\n".encode())
        for number in range(200):
            _write(tmp_path, f"{folder}/file{number:03}.txt", b"x\n")

        reply = _preview(tmp_path, "x", "y")

        assert len(reply) <= RESULT_CHAR_LIMIT
        refused = reply.split("The real run will be refused, no write access:\n")[1]
        assert refused.splitlines()[-1].endswith("more files")

    def test_long_rules_warning(self, tmp_path: Path) -> None:
        _write(tmp_path, ACCESS_RULES_FILE, b"readonly /a.txt\n" * 2000)
        _write(tmp_path, "a.txt", b"x\n")

        assert len(_preview(tmp_path, "x", "y")) <= RESULT_CHAR_LIMIT
