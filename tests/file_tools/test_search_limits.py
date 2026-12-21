"""Tests for the pure size and summary helpers in search_limits."""

from typing import Any

from mcp_workspace.file_tools.search_limits import (
    MATCH_OVERHEAD,
    MAX_USEFUL_RESULT_LINES,
    SUMMARY_CHAR_LIMIT,
    TOP_FOLDERS,
    build_hints,
    drop_limit_hints,
    fit_prefix,
    folder_counts,
    result_size,
    summarize,
)


class TestMatchOverhead:
    """``MATCH_OVERHEAD`` never overstates the JSON cost of a details entry."""

    def test_lower_bound_of_minimal_entry(self) -> None:
        """A minimal entry adds at least its path plus MATCH_OVERHEAD."""
        entry = {"file": "a", "line": 1, "text": ""}

        added = result_size({"details": [entry]}) - result_size({"details": []})

        assert added >= len("a") + MATCH_OVERHEAD

    def test_lower_bound_of_later_entry(self) -> None:
        """An entry after the first also adds at least path plus MATCH_OVERHEAD."""
        entry = {"file": "a", "line": 1, "text": ""}

        added = result_size({"details": [entry, entry]}) - result_size(
            {"details": [entry]}
        )

        assert added >= len("a") + MATCH_OVERHEAD


class TestDropLimitHints:
    """Hints naming a liftable limit are removed by prefix."""

    def test_removes_limit_hints_only(self) -> None:
        """``max_results=`` and ``max_result_lines=`` hints go; others stay."""
        hints = [
            'output="files" returns only the matching file paths',
            "context_lines=0 shortens each match (now 2)",
            "max_results=100 returns more results (now 50)",
            "max_result_lines=400 returns more match text (now 200)",
        ]

        assert drop_limit_hints(hints) == hints[:2]


def _line_hints(max_result_lines: int, needed_chars: int) -> list[str]:
    """Return the ``max_result_lines=`` hints of a max_result_lines cut.

    Returns:
        Hints starting with ``max_result_lines=``.
    """
    hints = build_hints(
        output="matches",
        context_lines=0,
        cut_by="max_result_lines",
        max_results=50,
        max_result_lines=max_result_lines,
        needed_chars=needed_chars,
        glob=None,
        folder=None,
    )
    return [h for h in hints if h.startswith("max_result_lines=")]


class TestMaxResultLinesHint:
    """The suggested ``max_result_lines`` stops where the size limit takes over."""

    def test_default_suggests_at_most_cap(self) -> None:
        """At the default 200 the suggestion is capped at 250, not 400."""
        assert MAX_USEFUL_RESULT_LINES == 250

        assert _line_hints(200, 24_100) == [
            "max_result_lines=250 returns more match text (now 200)"
        ]

    def test_large_needed_chars_capped(self) -> None:
        """A cut match needing more than the result limit still suggests 250."""
        assert _line_hints(10, 50_000) == [
            "max_result_lines=250 returns more match text (now 10)"
        ]

    def test_at_or_above_cap_no_hint(self) -> None:
        """At or above 250 raising the value returns nothing more: no hint."""
        assert _line_hints(MAX_USEFUL_RESULT_LINES, 40_000) == []
        assert _line_hints(1_000, 130_000) == []


class TestSummarize:
    """The summary keys together stay within SUMMARY_CHAR_LIMIT."""

    def test_long_paths_capped(self) -> None:
        """30 files with 400-character paths are fitted to the summary limit."""
        counts = {
            f"dir_{i:02d}/" + "p" * 300 + f"/{i:02d}_" + "f" * 89: i + 1
            for i in range(30)
        }
        assert all(len(path) == 400 for path in counts)

        summary = summarize(
            counts,
            output="matches",
            context_lines=0,
            cut_by="max_results",
            max_results=50,
            max_result_lines=200,
            needed_chars=0,
            glob_for=lambda _folder: None,
        )

        assert result_size(summary) <= SUMMARY_CHAR_LIMIT
        assert summary["total_files"] == 30
        assert 0 < len(summary["matched_files"]) < 20
        assert summary["hints"]


class TestFolderCounts:
    """Folders are grouped one level below the common parent of the paths."""

    def test_groups_below_common_parent(self) -> None:
        """Paths under ``src/a`` and ``src/b`` give ``src/a/`` and ``src/b/``."""
        counts = {
            "src/a/x.py": 1,
            "src/a/deep/y.py": 2,
            "src/b/z.py": 4,
        }

        assert folder_counts(counts) == [
            {"folder": "src/b/", "count": 4},
            {"folder": "src/a/", "count": 3},
        ]

    def test_flat_list_gives_empty(self) -> None:
        """Files all in one folder have no subfolder to group by."""
        assert folder_counts({"a.py": 1, "b.py": 2}) == []
        assert folder_counts({"src/a.py": 1, "src/b.py": 2}) == []

    def test_files_in_parent_not_grouped(self) -> None:
        """A file directly in the common parent is left out of the counts."""
        counts = {"README.md": 5, "src/a.py": 1, "tests/t.py": 2}

        assert folder_counts(counts) == [
            {"folder": "tests/", "count": 2},
            {"folder": "src/", "count": 1},
        ]

    def test_ties_keep_first_seen_order(self) -> None:
        """Equal counts keep the order the folders first appear in."""
        counts = {"b/x.py": 1, "a/y.py": 1, "c/z.py": 1}

        assert [f["folder"] for f in folder_counts(counts)] == ["b/", "a/", "c/"]

    def test_capped_at_top_folders(self) -> None:
        """At most TOP_FOLDERS folders are returned, the largest first."""
        counts = {f"d{i:02d}/f.py": i for i in range(TOP_FOLDERS + 5)}

        result = folder_counts(counts)

        assert len(result) == TOP_FOLDERS
        assert result[0] == {"folder": f"d{TOP_FOLDERS + 4:02d}/", "count": 14}

    def test_empty_counts(self) -> None:
        """No paths give no folders."""
        assert folder_counts({}) == []


class TestFitPrefix:
    """``fit_prefix`` keeps the longest leading slice within the limit."""

    def test_escape_heavy_list(self) -> None:
        """Escaped characters are counted; one more entry would not fit."""
        items = ['"\\' * 10 for _ in range(500)]
        result: dict[str, Any] = {"mode": "file_search", "files": items}
        limit = 5_000

        dropped = fit_prefix(result, "files", limit)

        assert dropped is True
        kept = len(result["files"])
        assert result["files"] == items[:kept]
        assert result_size(result) <= limit
        assert result_size({**result, "files": items[: kept + 1]}) > limit

    def test_fits_unchanged(self) -> None:
        """A result within the limit is left as is."""
        items = ["a", "b"]
        result: dict[str, Any] = {"files": items}

        assert fit_prefix(result, "files", 1_000) is False
        assert result["files"] == ["a", "b"]

    def test_nothing_fits(self) -> None:
        """When even one entry is too large, the list is emptied."""
        result: dict[str, Any] = {"files": ["x" * 200]}

        assert fit_prefix(result, "files", 50) is True
        assert result["files"] == []


class TestResultSize:
    """``result_size`` measures the indent=2 JSON text."""

    def test_counts_escapes(self) -> None:
        """Non-ASCII text is measured in its escaped form."""
        assert result_size({"t": "ä"}) > result_size({"t": "a"})
