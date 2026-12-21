"""Tests for the narrowing hints of a truncated search_paths result."""

import re
from collections.abc import Callable
from typing import Any

from mcp_workspace.file_tools.search import search_paths
from mcp_workspace.file_tools.search_limits import (
    FALLBACK_HINT,
    RESULT_CHAR_LIMIT,
    result_size,
)

_GLOB_HINT = re.compile(r'^glob="(?P<glob>.*)" limits the search to (?P<folder>.*)$')


def _reader(contents: dict[str, list[str]]) -> Callable[[str], list[str]]:
    """Build an in-memory reader over ``contents``.

    Returns:
        A ``read_lines`` callable returning the lines of one path.
    """

    def read_lines(path: str) -> list[str]:
        return contents[path]

    return read_lines


def _glob_hint(result: dict[str, Any]) -> tuple[str, str] | None:
    """Return the (glob, folder) of the result's glob hint, if any.

    Returns:
        The pasteable glob and the folder it names, or ``None``.
    """
    for hint in result["hints"]:
        found = _GLOB_HINT.match(hint)
        if found:
            return found["glob"], found["folder"]
    return None


def _files_for(files: list[str], glob: str) -> list[str]:
    """Run a glob-only search_paths and return the matched files.

    Returns:
        The ``files`` of the glob-only result.
    """
    result = search_paths(files, _reader({}), glob=glob, max_results=1000)
    files_found: list[str] = result["files"]
    return files_found


class TestGlobHint:
    """A truncated content search suggests a glob for the largest folder."""

    def test_no_caller_glob(self) -> None:
        """Without a caller glob the hint is /<folder>/**/* and matches that folder."""
        contents = {
            "src/a/one.py": ["target\n", "target\n"],
            "src/b/two.py": ["target\n"],
            "src/c/none.py": ["other\n"],
            "lib/x.py": ["target\n"],
        }
        files = list(contents)

        result = search_paths(files, _reader(contents), pattern="target", max_results=1)

        hint = _glob_hint(result)
        assert hint == ("/src/**/*", "src/")
        assert _files_for(files, hint[0]) == [
            "src/a/one.py",
            "src/b/two.py",
            "src/c/none.py",
        ]

    def test_hint_order(self) -> None:
        """The glob hint follows the context_lines hint and precedes the limit hint."""
        contents = {
            "src/a.py": ["target\n", "target\n"],
            "lib/b.py": ["target\n"],
        }

        result = search_paths(
            list(contents),
            _reader(contents),
            pattern="target",
            context_lines=1,
            max_results=1,
        )

        assert result["hints"] == [
            'output="files" returns only the matching file paths',
            "context_lines=0 shortens each match (now 1)",
            'glob="/src/**/*" limits the search to src/',
            "max_results=2 returns more results (now 1)",
        ]

    def test_caller_glob_last_segment_kept(self) -> None:
        """Caller glob *.py gives /<folder>/**/*.py, which skips the folder's .txt."""
        contents = {
            "pkg/a.py": ["target\n"],
            "pkg/b.py": ["target\n"],
            "pkg/notes.txt": ["target\n"],
            "other/c.py": ["target\n"],
        }
        files = list(contents)

        result = search_paths(
            files, _reader(contents), glob="*.py", pattern="target", max_results=1
        )

        hint = _glob_hint(result)
        assert hint is not None
        glob, folder = hint
        assert folder == "pkg/"
        assert glob.endswith("/**/*.py")
        assert _files_for(files, glob) == ["pkg/a.py", "pkg/b.py"]

    def test_caller_glob_double_star(self) -> None:
        """Caller glob src/** gives /<folder>/**/*, matching files at any depth."""
        contents = {
            "src/pkg/a.py": ["target\n"],
            "src/pkg/sub/deep/b.py": ["target\n"],
            "src/other/c.py": ["target\n"],
            "README.md": ["target\n"],
        }
        files = list(contents)

        result = search_paths(
            files, _reader(contents), glob="src/**", pattern="target", max_results=1
        )

        hint = _glob_hint(result)
        assert hint == ("/src/pkg/**/*", "src/pkg/")
        assert _files_for(files, hint[0]) == ["src/pkg/a.py", "src/pkg/sub/deep/b.py"]

    def test_caller_glob_not_narrowable(self) -> None:
        """No glob hint when the candidate would also match a deeper file."""
        contents = {
            "src/a/x.py": ["target\n", "target\n"],
            "src/a/deep/x.py": ["target\n"],
            "src/b/x.py": ["target\n"],
        }

        result = search_paths(
            list(contents),
            _reader(contents),
            glob="src/*/x.py",
            pattern="target",
            max_results=1,
        )

        assert result["folders"][0]["folder"] == "src/a/"
        assert _glob_hint(result) is None
        assert 'output="files" returns only the matching file paths' in result["hints"]

    def test_bracket_folder_escaped(self) -> None:
        """A folder named a[1] gets an escaped glob matching exactly its files."""
        contents = {
            "a[1]/x.py": ["target\n"],
            "a[1]/y.py": ["target\n"],
            "a1/z.py": ["target\n"],
            "b/w.py": ["target\n"],
        }
        files = list(contents)

        result = search_paths(files, _reader(contents), pattern="target", max_results=1)

        hint = _glob_hint(result)
        assert hint is not None
        glob, folder = hint
        assert folder == "a[1]/"
        assert _files_for(files, glob) == ["a[1]/x.py", "a[1]/y.py"]

    def test_single_file_no_glob_hint(self) -> None:
        """All matches in one file: no folders, so no glob hint."""
        contents = {"src/pkg/a.py": ["target\n", "target\n", "target\n"]}

        result = search_paths(
            list(contents), _reader(contents), pattern="target", max_results=1
        )

        assert result["truncated"] is True
        assert result["folders"] == []
        assert _glob_hint(result) is None


class TestOutputFiles:
    """output="files" returns the matching paths instead of the matches."""

    def test_small_search(self) -> None:
        """Paths in file order with totals; no match details or top files."""
        contents = {
            "b/x.py": ["target\n", "target\n"],
            "a/none.py": ["other\n"],
            "a/y.py": ["target\n"],
        }

        result = search_paths(
            list(contents), _reader(contents), pattern="target", output="files"
        )

        assert result == {
            "mode": "content_search",
            "files": ["b/x.py", "a/y.py"],
            "total_files": 2,
            "total_matches": 3,
            "truncated": False,
        }

    def test_cut_by_max_results(self) -> None:
        """A max_results cut adds folders and a max_results= hint, no files hint."""
        contents = {
            "a/1.py": ["target\n"],
            "a/2.py": ["target\n"],
            "b/1.py": ["target\n"],
        }

        result = search_paths(
            list(contents),
            _reader(contents),
            pattern="target",
            max_results=2,
            output="files",
        )

        assert result["truncated"] is True
        assert result["files"] == ["a/1.py", "a/2.py"]
        assert result["total_files"] == 3
        assert "matched_files" not in result
        assert "details" not in result
        assert result["folders"]
        assert "max_results=4 returns more results (now 2)" in result["hints"]
        assert not any(h.startswith('output="files"') for h in result["hints"])

    def test_folder_counts_are_file_counts(self) -> None:
        """Folders count matching files, not matches."""
        contents = {
            "a/1.py": ["target\n"] * 5,
            "a/2.py": ["target\n"] * 5,
            "b/1.py": ["target\n"],
        }

        result = search_paths(
            list(contents),
            _reader(contents),
            pattern="target",
            max_results=1,
            output="files",
        )

        assert result["folders"] == [
            {"folder": "a/", "count": 2},
            {"folder": "b/", "count": 1},
        ]

    def test_size_cut(self) -> None:
        """2,000 long paths are fitted to the limit; no max_results= hint."""
        contents = {
            f"dir_{i % 5}/" + "p" * 120 + f"/{i:04d}.py": ["target\n"]
            for i in range(2000)
        }

        result = search_paths(
            list(contents),
            _reader(contents),
            pattern="target",
            max_results=5000,
            output="files",
        )

        assert result_size(result) <= RESULT_CHAR_LIMIT
        assert result["truncated"] is True
        assert result["total_files"] == 2000
        assert 0 < len(result["files"]) < 2000
        assert result["hints"]
        assert not any(h.startswith("max_results=") for h in result["hints"])

    def test_size_cut_flat_folder_fallback_hint(self) -> None:
        """All files in one folder: no glob can narrow, so only the fallback hint."""
        contents = {
            "flat/" + "f" * 120 + f"_{i:04d}.py": ["target\n"] for i in range(2000)
        }

        result = search_paths(
            list(contents),
            _reader(contents),
            pattern="target",
            max_results=5000,
            output="files",
        )

        assert result_size(result) <= RESULT_CHAR_LIMIT
        assert result["hints"] == [FALLBACK_HINT]

    def test_context_and_line_budget_ignored(self) -> None:
        """context_lines and max_result_lines do not change a files result."""
        contents = {
            "a/x.py": ["before\n", "target\n", "after\n"],
            "b/y.py": ["target\n", "x" * 400 + " target\n"],
        }
        files = list(contents)

        default = search_paths(
            files, _reader(contents), pattern="target", output="files"
        )
        lifted = search_paths(
            files,
            _reader(contents),
            pattern="target",
            context_lines=50,
            max_result_lines=1,
            output="files",
        )

        assert lifted == default

    def test_glob_only_unaffected(self) -> None:
        """Without a pattern, output="files" gives the same file_search result."""
        files = [f"d{i % 3}/f{i}.py" for i in range(10)]

        as_files = search_paths(
            files, _reader({}), glob="*.py", max_results=4, output="files"
        )
        as_matches = search_paths(files, _reader({}), glob="*.py", max_results=4)

        assert as_files == as_matches
        assert as_files["mode"] == "file_search"
