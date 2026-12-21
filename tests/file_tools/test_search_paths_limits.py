"""Tests for search_paths result limits and truncation."""

import re
from collections.abc import Callable
from typing import Any

from mcp_workspace.file_tools.search import _scan, search_paths
from mcp_workspace.file_tools.search_limits import (
    MATCH_OVERHEAD,
    RESULT_CHAR_LIMIT,
    result_size,
)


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


_LIMIT_PREFIXES = ("max_results=", "max_result_lines=")


def _within_limit(result: dict[str, Any]) -> None:
    """Assert the whole result fits the size limit."""
    assert result_size(result) <= RESULT_CHAR_LIMIT


def _limit_hints(result: dict[str, Any]) -> list[str]:
    """Return the hints that name a liftable limit.

    Returns:
        Hints starting with ``max_results=`` or ``max_result_lines=``.
    """
    return [h for h in result["hints"] if h.startswith(_LIMIT_PREFIXES)]


def _many_files(
    n_files: int, lines_per_file: int
) -> tuple[list[str], dict[str, list[str]]]:
    """Build files of matching 110-character lines across a few folders.

    Returns:
        The paths in file order and their contents.
    """
    files = [f"pkg{i % 4}/mod_{i:04d}.py" for i in range(n_files)]
    line = "target " + "x" * 103 + "\n"
    assert len(line) == 111
    return files, {f: [line] * lines_per_file for f in files}


class TestContentSizeLimit:
    """A content search result never exceeds RESULT_CHAR_LIMIT."""

    def test_large_match_set_default_settings(self) -> None:
        """400 files x 3 matches at defaults: truncated, details in file order."""
        files, contents = _many_files(400, 3)
        reader = _failing_reader(contents, set())

        result = search_paths(files, reader, pattern="target")

        _within_limit(result)
        assert result["truncated"] is True
        assert result["total_matches"] == 1200
        assert result["hints"]
        expected = [(f, n) for f in files for n in (1, 2, 3)]
        got = [(m["file"], m["line"]) for m in result["details"]]
        assert got == expected[: len(got)]

    def test_raised_limits_cut_by_size(self) -> None:
        """Raised limits: the size limit cuts, and no limit hint is offered."""
        files, contents = _many_files(400, 3)
        reader = _failing_reader(contents, set())

        result = search_paths(
            files,
            reader,
            pattern="target",
            max_results=100_000,
            max_result_lines=100_000,
        )

        _within_limit(result)
        assert result["truncated"] is True
        assert 0 < len(result["details"]) < 1200
        assert _limit_hints(result) == []

    def test_first_match_too_large(self) -> None:
        """A huge context: no match fits, context hint present, no line hint."""
        lines = ["target " + "y" * 390 + "\n"] * 400
        reader = _failing_reader({"a.txt": lines}, set())

        result = search_paths(["a.txt"], reader, pattern="target", context_lines=200)

        _within_limit(result)
        assert result["details"] == []
        assert result["truncated"] is True
        assert "context_lines=0 shortens each match (now 200)" in result["hints"]
        assert not any(h.startswith("max_result_lines=") for h in result["hints"])

    def test_heavy_json_escaping(self) -> None:
        """Escape-heavy and non-ASCII text is measured escaped and still fits."""
        line = '"\\"\t\x01' * 50 + "äöü€漢字" * 10 + " target\n"
        files = [f"esc/f_{i:03d}.txt" for i in range(200)]
        reader = _failing_reader({f: [line] for f in files}, set())

        result = search_paths(files, reader, pattern="target")

        _within_limit(result)
        assert result["truncated"] is True
        assert len(result["details"]) >= 1

    def test_max_results_cut_that_fits_keeps_hint(self) -> None:
        """A max_results cut within the size limit keeps its hint."""
        reader = _failing_reader({"a.txt": ["target\n"] * 10}, set())

        result = search_paths(["a.txt"], reader, pattern="target", max_results=5)

        _within_limit(result)
        assert len(result["details"]) == 5
        assert "max_results=10 returns more results (now 5)" in result["hints"]

    def test_max_results_cut_over_size_drops_hint(self) -> None:
        """A max_results cut whose matches exceed the size limit drops its hint."""
        # Each control character escapes to six characters, so the scan's
        # lower-bound tally fits while the JSON text does not.
        reader = _failing_reader({"a.txt": ["\x01" * 400 + "t\n"] * 60}, set())

        result = search_paths(["a.txt"], reader, pattern="t", max_results=40)

        _within_limit(result)
        assert result["truncated"] is True
        assert len(result["details"]) < 40
        assert _limit_hints(result) == []

    def test_small_search_unchanged(self) -> None:
        """A small search is returned whole, without summary keys."""
        reader = _failing_reader({"a.txt": ["target\n", "other\n"]}, set())

        result = search_paths(["a.txt"], reader, pattern="target")

        _within_limit(result)
        assert result == {
            "mode": "content_search",
            "details": [{"file": "a.txt", "line": 1, "text": "target"}],
            "total_matches": 1,
            "truncated": False,
        }


class TestEmptyMatchingLines:
    """Empty matching lines still cost MATCH_OVERHEAD each, so the scan stops."""

    _LINES = ["\n"] * 20_000

    def test_scan_stops_at_size(self) -> None:
        """The scan cuts by size long before max_results, and keeps counting."""
        scan = _scan(
            ["e.txt"],
            re.compile("^$"),
            _failing_reader({"e.txt": self._LINES}, set()),
            0,
            100_000,
            100_000,
        )

        assert scan.cut_by == "size"
        assert scan.total == 20_000
        assert len(scan.matches) <= RESULT_CHAR_LIMIT // MATCH_OVERHEAD

    def test_search_paths_within_limit(self) -> None:
        """Through search_paths: within the limit, no max_results hint."""
        reader = _failing_reader({"e.txt": self._LINES}, set())

        result = search_paths(
            ["e.txt"],
            reader,
            pattern="^$",
            max_results=100_000,
            max_result_lines=100_000,
        )

        _within_limit(result)
        assert result["truncated"] is True
        assert not any(h.startswith("max_results=") for h in result["hints"])
