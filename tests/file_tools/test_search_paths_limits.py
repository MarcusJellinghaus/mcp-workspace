"""Tests for search_paths result limits and truncation."""

from collections.abc import Callable

from mcp_workspace.file_tools.search import search_paths


def _failing_reader(
    contents: dict[str, list[str]], failures: set[str]
) -> Callable[[str], list[str]]:
    """Build an in-memory reader that raises ``OSError`` for selected paths.

    Returns:
        A ``read_lines`` callable raising ``OSError`` for paths in ``failures``.
    """

    def read_lines(path: str) -> list[str]:
        if path in failures:
            raise OSError(f"cannot read {path}")
        return contents[path]

    return read_lines


class TestSkippedFilesCap:
    """``skipped_files`` lists at most 20 paths; ``total_skipped_files`` counts all."""

    def test_many_unreadable_files_capped(self) -> None:
        """3,000 unreadable files: first 20 in file order, total 3000, not truncated."""
        bad = [f"bad_{i:04d}.py" for i in range(3000)]
        files = [*bad, "good.py"]
        reader = _failing_reader({"good.py": ["def target():\n"]}, set(bad))

        result = search_paths(files, reader, pattern="target")

        assert result["skipped_files"] == bad[:20]
        assert result["total_skipped_files"] == 3000
        assert result["truncated"] is False
        assert [m["file"] for m in result["details"]] == ["good.py"]

    def test_one_unreadable_file(self) -> None:
        """One unreadable file is listed with a total of 1."""
        files = ["good.py", "bad.py"]
        reader = _failing_reader({"good.py": ["def target():\n"]}, {"bad.py"})

        result = search_paths(files, reader, pattern="target")

        assert result["skipped_files"] == ["bad.py"]
        assert result["total_skipped_files"] == 1

    def test_no_unreadable_file(self) -> None:
        """Without unreadable files neither key is present."""
        reader = _failing_reader({"good.py": ["def target():\n"]}, set())

        result = search_paths(["good.py"], reader, pattern="target")

        assert "skipped_files" not in result
        assert "total_skipped_files" not in result
