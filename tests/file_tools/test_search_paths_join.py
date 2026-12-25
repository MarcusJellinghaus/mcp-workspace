"""Tests for search_paths: joining overlapping context blocks of one file."""

from collections.abc import Callable

from mcp_workspace.file_tools.search import _trim_block, search_paths
from mcp_workspace.file_tools.search_limits import RESULT_CHAR_LIMIT, result_size


def _reader(contents: dict[str, list[str]]) -> Callable[[str], list[str]]:
    """Build an in-memory reader over a ``{path: lines}`` mapping.

    Returns:
        A ``read_lines`` callable returning the stored lines for a path.
    """

    def read_lines(path: str) -> list[str]:
        return contents[path]

    return read_lines


def _lines(texts: list[str]) -> list[str]:
    """Return the texts as file lines with newlines kept."""
    return [t + "\n" for t in texts]


class TestJoinBlocks:
    """Blocks of one file that overlap or touch are joined."""

    def test_no_context_keeps_one_entry_per_match(self) -> None:
        """context_lines=0 returns adjacent matches as separate entries."""
        contents = {"a.py": _lines(["hit", "hit", "hit"])}
        result = search_paths(["a.py"], _reader(contents), pattern="hit")

        assert result["details"] == [
            {"file": "a.py", "line": 1, "text": "hit"},
            {"file": "a.py", "line": 2, "text": "hit"},
            {"file": "a.py", "line": 3, "text": "hit"},
        ]

    def test_touching_windows_join(self) -> None:
        """Windows 1-3 and 4-6 share no line but touch, so they join."""
        contents = {"a.py": _lines(["l1", "hit2", "l3", "l4", "hit5", "l6", "l7"])}
        result = search_paths(
            ["a.py"], _reader(contents), pattern="hit", context_lines=1
        )

        assert result["details"] == [
            {
                "file": "a.py",
                "line": 2,
                "lines": [2, 5],
                "text": "l1\nhit2\nl3\nl4\nhit5\nl6",
            }
        ]
        assert result["total_matches"] == 2

    def test_overlapping_windows_share_lines_once(self) -> None:
        """Overlapping windows list each shared line once."""
        contents = {"a.py": _lines(["l1", "hit2", "hit3", "l4", "l5"])}
        result = search_paths(
            ["a.py"], _reader(contents), pattern="hit", context_lines=1
        )

        assert result["details"] == [
            {"file": "a.py", "line": 2, "lines": [2, 3], "text": "l1\nhit2\nhit3\nl4"}
        ]

    def test_gap_keeps_separate_entries(self) -> None:
        """Windows with a line between them stay separate entries."""
        contents = {"a.py": _lines(["l1", "hit2", "l3", "l4", "l5", "hit6", "l7"])}
        result = search_paths(
            ["a.py"], _reader(contents), pattern="hit", context_lines=1
        )

        assert result["details"] == [
            {"file": "a.py", "line": 2, "text": "l1\nhit2\nl3"},
            {"file": "a.py", "line": 6, "text": "l5\nhit6\nl7"},
        ]

    def test_never_joined_across_files(self) -> None:
        """The last block of one file and the first of the next stay apart."""
        contents = {"a.py": _lines(["l1", "hit"]), "b.py": _lines(["hit", "l2"])}
        result = search_paths(
            ["a.py", "b.py"], _reader(contents), pattern="hit", context_lines=1
        )

        assert result["details"] == [
            {"file": "a.py", "line": 2, "text": "l1\nhit"},
            {"file": "b.py", "line": 1, "text": "hit\nl2"},
        ]


class TestJoinLimits:
    """Limits count matches, budgets count added lines only."""

    def test_max_results_counts_matches_in_block(self) -> None:
        """max_results=2 cuts a block of three matches after its second."""
        contents = {"a.py": _lines(["hit1", "hit2", "hit3", "l4"])}
        result = search_paths(
            ["a.py"],
            _reader(contents),
            pattern="hit",
            context_lines=1,
            max_results=2,
        )

        assert result["details"] == [
            {"file": "a.py", "line": 1, "lines": [1, 2], "text": "hit1\nhit2\nhit3"}
        ]
        assert result["truncated"] is True
        assert result["total_matches"] == 3

    def test_char_budget_counts_shared_lines_once(self) -> None:
        """A block fitting only because shared lines count once is returned whole."""
        line = "x" * 100
        texts = [line, "hit" + line, "hit" + line, line]
        contents = {"a.py": _lines(texts)}
        # Joined text: 4 lines (~409 chars); separate windows would need
        # 6 lines (~613 chars). A budget of 4 lines × 120 = 480 fits only
        # the joined block.
        result = search_paths(
            ["a.py"],
            _reader(contents),
            pattern="hit",
            context_lines=1,
            max_result_lines=4,
        )

        assert result["truncated"] is False
        assert result["details"] == [
            {"file": "a.py", "line": 2, "lines": [2, 3], "text": "\n".join(texts)}
        ]

    def test_char_budget_cut_shortens_block(self) -> None:
        """A character-budget cut inside a block keeps its first matches."""
        line = "y" * 100
        texts = ["hit" + line for _ in range(6)]
        contents = {"a.py": _lines(texts)}
        result = search_paths(
            ["a.py"],
            _reader(contents),
            pattern="hit",
            max_result_lines=3,
            context_lines=1,
        )

        assert result["truncated"] is True
        assert len(result["details"]) == 1
        block = result["details"][0]
        assert block["line"] == 1
        assert block["lines"] == [1, 2]
        assert block["text"] == "\n".join(texts[:3])

    def test_final_size_fit_trims_block(self) -> None:
        """A joined block too large for the result returns fewer matches."""
        texts = ["hit" + "z" * 400 for _ in range(200)]
        contents = {"a.py": _lines(texts)}
        result = search_paths(
            ["a.py"],
            _reader(contents),
            pattern="hit",
            context_lines=1,
            max_results=200,
            max_result_lines=1000,
        )

        assert result["truncated"] is True
        assert len(result["details"]) == 1
        block = result["details"][0]
        assert block["line"] == 1
        assert 1 < len(block["lines"]) < 200
        assert block["lines"] == list(range(1, len(block["lines"]) + 1))
        assert block["text"].split("\n") == texts[: len(block["lines"]) + 1]
        assert result_size(result) <= RESULT_CHAR_LIMIT


class TestTrimBlock:
    """_trim_block cuts a joined block after its first matches."""

    def test_keep_one_drops_lines(self) -> None:
        """keep=1 returns a single-match entry without ``lines``."""
        block = {
            "file": "a.py",
            "line": 3,
            "lines": [3, 5],
            "text": "l2\nhit3\nl4\nhit5\nl6",
        }

        assert _trim_block(block, 1, 1) == {
            "file": "a.py",
            "line": 3,
            "text": "l2\nhit3\nl4",
        }

    def test_block_at_file_start(self) -> None:
        """A block starting at line 1 clamps its window start to 0."""
        block = {
            "file": "a.py",
            "line": 1,
            "lines": [1, 2, 3],
            "text": "hit1\nhit2\nhit3\nl4\nl5",
        }

        assert _trim_block(block, 2, 2) == {
            "file": "a.py",
            "line": 1,
            "lines": [1, 2],
            "text": "hit1\nhit2\nhit3\nl4",
        }
