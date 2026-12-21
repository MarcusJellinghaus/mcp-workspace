"""Tests for search_paths result limits and truncation."""

from collections.abc import Callable

from mcp_workspace.file_tools.search import search_paths
from mcp_workspace.file_tools.search_limits import RESULT_CHAR_LIMIT, result_size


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


def _no_reader(path: str) -> list[str]:
    """Reader for glob-only searches, which never read a file.

    Raises:
        AssertionError: Always; a glob-only search must not read files.
    """
    raise AssertionError(f"unexpected read of {path}")


class TestGlobOnlyLimits:
    """Glob-only results stay within the size limit and add folder counts."""

    def test_large_listing_fitted_to_size_limit(self) -> None:
        """2,000 long paths with max_results=5000 are cut to the size limit."""
        folders = ["src/alpha", "src/beta", "src/gamma", "tests/delta"]
        # Uneven 1:2:3:4 split, so the folder counts differ and their order
        # is checked.
        slots = [0, 1, 1, 2, 2, 2, 3, 3, 3, 3]
        files = [
            f"{folders[slots[i % 10]]}/subpackage/"
            f"module_with_a_fairly_long_descriptive_name_{i:05d}.py"
            for i in range(2000)
        ]
        assert all(70 <= len(f) <= 90 for f in files)

        result = search_paths(files, _no_reader, glob="*.py", max_results=5000)

        assert result_size(result) <= RESULT_CHAR_LIMIT
        assert result["truncated"] is True
        assert result["total_files"] == 2000
        kept = result["files"]
        assert 0 < len(kept) < 2000
        assert kept == files[: len(kept)]
        counts = [f["count"] for f in result["folders"]]
        assert result["folders"]
        assert counts == sorted(counts, reverse=True)
        assert sum(counts) == 2000

    def test_cut_by_max_results_adds_folders(self) -> None:
        """A small listing cut by max_results carries folder counts."""
        files = ["a/x.py", "a/y.py", "b/z.py"]

        result = search_paths(files, _no_reader, glob="*.py", max_results=1)

        assert result["files"] == ["a/x.py"]
        assert result["truncated"] is True
        assert result["folders"] == [
            {"folder": "a/", "count": 2},
            {"folder": "b/", "count": 1},
        ]

    def test_not_truncated_has_no_folders(self) -> None:
        """An untruncated listing has no ``folders`` key."""
        files = ["a/x.py", "b/z.py"]

        result = search_paths(files, _no_reader, glob="*.py")

        assert result["files"] == files
        assert result["truncated"] is False
        assert "folders" not in result


_FILES_HINT = 'output="files" returns only the matching file paths'
_SUMMARY_KEYS = ("total_files", "matched_files", "folders", "hints")


class TestContentSummary:
    """A truncated content search adds counts, top files, folders and hints."""

    def test_one_file_many_hits(self) -> None:
        """5,000 hits in one file: one counted entry and the max_results hint."""
        lines = ["target\n"] * 5000
        reader = _failing_reader({"src/big.py": lines}, set())

        result = search_paths(["src/big.py"], reader, pattern="target")

        assert result["truncated"] is True
        assert result["total_matches"] == 5000
        assert result["matched_files"] == [{"file": "src/big.py", "count": 5000}]
        assert result["total_files"] == 1
        assert result["folders"] == []
        assert result["hints"] == [
            _FILES_HINT,
            "max_results=100 returns more results (now 50)",
        ]

    def test_many_matching_files(self) -> None:
        """100 files: top 20 by count, ties in file order, at most 10 folders."""
        files = [f"pkg{i % 12:02d}/mod_{i:03d}.py" for i in range(100)]
        hits = {f: (i * 7) % 5 + 1 for i, f in enumerate(files)}
        contents = {f: ["target\n"] * n for f, n in hits.items()}
        reader = _failing_reader(contents, set())

        result = search_paths(files, reader, pattern="target")

        expected = sorted(hits.items(), key=lambda item: -item[1])[:20]
        assert result["truncated"] is True
        assert result["total_files"] == 100
        assert result["matched_files"] == [{"file": f, "count": n} for f, n in expected]
        assert 0 < len(result["folders"]) <= 10
        counts = [f["count"] for f in result["folders"]]
        assert counts == sorted(counts, reverse=True)

    def test_max_result_lines_cut_on_short_lines(self) -> None:
        """A max_result_lines cut suggests doubling it."""
        reader = _failing_reader({"a.txt": ["target_xy\n"] * 30}, set())

        result = search_paths(["a.txt"], reader, pattern="target", max_result_lines=1)

        assert result["truncated"] is True
        assert result["hints"] == [
            _FILES_HINT,
            "max_result_lines=2 returns more match text (now 1)",
        ]

    def test_context_lines_hint_order(self) -> None:
        """With context_lines > 0 the context hint comes before the limit hint."""
        reader = _failing_reader({"a.txt": ["target_xy\n"] * 30}, set())

        result = search_paths(
            ["a.txt"],
            reader,
            pattern="target",
            context_lines=2,
            max_result_lines=1,
        )

        assert result["hints"] == [
            _FILES_HINT,
            "context_lines=0 shortens each match (now 2)",
            "max_result_lines=2 returns more match text (now 1)",
        ]

    def test_first_match_over_budget(self) -> None:
        """A first match above the budget: the hint is large enough to fit it."""
        reader = _failing_reader({"a.txt": ["t" * 400 + "\n"]}, set())

        result = search_paths(["a.txt"], reader, pattern="t", max_result_lines=1)

        assert result["details"] == []
        assert result["truncated"] is True
        assert "max_result_lines=4 returns more match text (now 1)" in result["hints"]

    def test_not_truncated_has_no_summary(self) -> None:
        """An untruncated content search carries no summary keys."""
        reader = _failing_reader({"a.txt": ["target\n"]}, set())

        result = search_paths(["a.txt"], reader, pattern="target")

        assert result["truncated"] is False
        for key in _SUMMARY_KEYS:
            assert key not in result
