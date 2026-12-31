"""Tests for the matching part of replace_in_files: patterns, targets and plan."""

import builtins
import os
from pathlib import Path
from typing import Any

import pytest

from mcp_workspace.file_tools.access_rules import (
    ACCESS_RULES_FILE,
    access_rules_warning,
    load_access_rules,
)
from mcp_workspace.file_tools.replace import (
    FileChange,
    Plan,
    Sample,
    compile_replacement,
    list_targets,
    plan_replacements,
)
from tests.conftest import requires_symlinks


def _write(root: Path, rel: str, data: bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _plan(root: Path, pattern: str, replacement: str, *files: str) -> Plan:
    regex = compile_replacement(pattern, replacement)
    return plan_replacements(root, list(files), regex, replacement)


def _change(root: Path, data: bytes, pattern: str, replacement: str) -> FileChange:
    """Plan one file holding data and return its only change."""
    _write(root, "a.txt", data)
    plan = _plan(root, pattern, replacement, "a.txt")
    assert plan.skipped == []
    (change,) = plan.changes
    return change


class TestPatterns:
    """Regex syntax, validation and counting."""

    @pytest.mark.parametrize(
        "pattern, replacement, data, expected, count",
        [
            (r"(\w+)=(\w+)", r"\2=\1", b"a=b\n", b"b=a\n", 1),
            (r"(?P<name>\w+)\(\)", r"\g<name>[]", b"f() g()\n", b"f[] g[]\n", 2),
            (r"(?i)abc", "x", b"ABC abc\n", b"x x\n", 2),
            ("o", "0", b"foo\nboo\nbar\n", b"f00\nb00\nbar\n", 4),
        ],
        ids=["numbered-group", "named-group", "inline-flag", "counts-places"],
    )
    def test_replaces_and_counts(
        self,
        tmp_path: Path,
        pattern: str,
        replacement: str,
        data: bytes,
        expected: bytes,
        count: int,
    ) -> None:
        change = _change(tmp_path, data, pattern, replacement)

        assert (change.old, change.new, change.count) == (data, expected, count)
        assert change.refusal is None

    @pytest.mark.parametrize(
        "pattern, replacement",
        [
            ("(", "x"),
            ("a", r"\1"),
            ("a", r"\g<missing>"),
            ("zzz", r"\2"),
            ("zzz", r"\g<missing>"),
            ("a", "\\"),
        ],
        ids=[
            "invalid-regex",
            "unknown-number",
            "unknown-name",
            "unknown-number-no-match",
            "unknown-name-no-match",
            "trailing-backslash",
        ],
    )
    def test_invalid_input_raises_without_files(
        self, pattern: str, replacement: str
    ) -> None:
        with pytest.raises(ValueError):
            compile_replacement(pattern, replacement)

    @pytest.mark.parametrize(
        "pattern, data",
        [
            (".*", b"abc\n"),
            ("x*", b"abc\n"),
            (r"\b", b"abc\n"),
            (r"^\s*$", b"a\n\nb\n"),
        ],
    )
    def test_empty_match_refused(
        self, tmp_path: Path, pattern: str, data: bytes
    ) -> None:
        with pytest.raises(ValueError, match="empty"):
            _change(tmp_path, data, pattern, "y")

    @pytest.mark.parametrize("data", [b"a\n", b"a\r\n", b""])
    def test_no_phantom_line_after_last_break(
        self, tmp_path: Path, data: bytes
    ) -> None:
        _write(tmp_path, "a.txt", data)

        assert _plan(tmp_path, r"^\s*$", "y", "a.txt").changes == []

    def test_surrogate_in_replacement_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="UTF-8"):
            _change(tmp_path, b"a\n", "a", "\udcff")


class TestLines:
    """Splitting into lines and keeping bytes outside the replaced text."""

    @pytest.mark.parametrize(
        "data, expected",
        [
            (b"a x\r\nb x\r\n", b"a y\r\nb y\r\n"),
            (b"a x\rb x\r", b"a y\rb y\r"),
            (b"x\r\nx\nx\rx", b"y\r\ny\ny\ry"),
            (b"x\nx", b"y\ny"),
            (b"\xef\xbb\xbfa x\r\n", b"\xef\xbb\xbfa y\r\n"),
        ],
        ids=["crlf", "cr", "mixed", "no-final-newline", "bom"],
    )
    def test_keeps_exact_bytes(
        self, tmp_path: Path, data: bytes, expected: bytes
    ) -> None:
        assert _change(tmp_path, data, "x", "y").new == expected

    @pytest.mark.parametrize("separator", ["\x0c", "\u2028"])
    def test_other_separators_do_not_split(
        self, tmp_path: Path, separator: str
    ) -> None:
        data = f"a{separator}b\n".encode()

        assert _change(tmp_path, data, "^a.b$", "z").new == b"z\n"

    def test_whitespace_does_not_match_line_break(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"foo\nfoo\r\n")

        assert _plan(tmp_path, r"foo\s", "y", "a.txt").changes == []

    @pytest.mark.parametrize(
        "data, expected",
        [
            (b"x\n", b"1\n2\n"),
            (b"x\r\n", b"1\r\n2\r\n"),
            (b"x\r", b"1\r2\r"),
            (b"x\r\nb\r\nc\n", b"1\r\n2\r\nb\r\nc\n"),
            (b"x", b"1\n2"),
        ],
        ids=["lf", "crlf", "cr", "mostly-crlf", "no-break"],
    )
    def test_break_in_replacement_takes_main_ending(
        self, tmp_path: Path, data: bytes, expected: bytes
    ) -> None:
        assert _change(tmp_path, data, "x", r"1\n2").new == expected

    def test_replacement_equal_to_original(self, tmp_path: Path) -> None:
        change = _change(tmp_path, b"x x\r\n", "x", "x")

        assert change.count == 2
        assert change.new == change.old
        assert change.sample is None


class TestSample:
    """The sample is the first changed line, cut around the first match."""

    def test_first_changed_line(self, tmp_path: Path) -> None:
        change = _change(tmp_path, b"a\r\nb x\r\nc x\r\n", "x", "y")

        assert change.sample == Sample(line=2, old="b x", new="b y")

    def test_long_line_is_cut(self, tmp_path: Path) -> None:
        data = b"a" * 1000 + b"NEEDLE" + b"b" * 1000 + b"\n"

        sample = _change(tmp_path, data, "NEEDLE", "THREAD").sample

        assert sample is not None
        for side, word in ((sample.old, "NEEDLE"), (sample.new, "THREAD")):
            assert side.startswith("…a")
            assert side.endswith("b…")
            assert word in side
            assert len(side) <= 202


class TestTargets:
    """Which files the glob reaches."""

    def test_glob_limits_files(self, tmp_path: Path) -> None:
        for rel in ("a.py", "sub/b.py", "c.txt"):
            _write(tmp_path, rel, b"x\n")

        targets = list_targets(tmp_path, "*.py")

        assert sorted(targets.files) == ["a.py", "sub/b.py"]
        assert targets.notes == []

    def test_brace_note(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.py", b"x\n")

        targets = list_targets(tmp_path, "*.{py,txt}")

        assert targets.files == []
        assert len(targets.notes) == 1
        assert "Brace expansion" in targets.notes[0]

    @pytest.mark.parametrize("glob", ["", "# comment", "!a.py", "["])
    def test_glob_matching_nothing_by_construction(
        self, tmp_path: Path, glob: str
    ) -> None:
        with pytest.raises(ValueError, match="matches nothing by construction"):
            list_targets(tmp_path, glob)

    def test_hidden_absent_and_exposed_included(self, tmp_path: Path) -> None:
        _write(tmp_path, ".gitignore", b"*.log\n")
        _write(tmp_path, ACCESS_RULES_FILE, b"read-write /open.log\n")
        _write(tmp_path, "open.log", b"x\n")
        _write(tmp_path, "hidden.log", b"x\n")

        targets = list_targets(tmp_path, "*.log")

        assert targets.files == ["open.log"]
        plan = _plan(tmp_path, "x", "y", *targets.files)
        assert plan.changes[0].refusal is None

    def test_invalid_rules_file_note_and_refusal(self, tmp_path: Path) -> None:
        _write(tmp_path, ACCESS_RULES_FILE, b"readonly /a.txt\n")
        _write(tmp_path, "a.txt", b"x\n")

        targets = list_targets(tmp_path, "a.txt")

        expected = access_rules_warning(load_access_rules(tmp_path).problems)
        assert targets.notes == [expected]
        plan = _plan(tmp_path, "x", "y", "a.txt")
        assert plan.changes[0].refusal is not None


class TestRefusalsAndSkips:
    """Files that would block a real run, and files that are left alone."""

    def test_read_only_rule(self, tmp_path: Path) -> None:
        _write(tmp_path, ACCESS_RULES_FILE, b"read-only /a.txt\n")

        change = _change(tmp_path, b"x\n", "x", "y")

        assert change.refusal is not None
        assert change.refusal.startswith("No write access to 'a.txt'")

    def test_no_write_permission(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(os, "access", lambda *_args, **_kwargs: False)

        assert _change(tmp_path, b"x\n", "x", "y").refusal == "no write permission"

    def test_mode_is_kept(self, tmp_path: Path) -> None:
        change = _change(tmp_path, b"x\n", "x", "y")

        assert change.mode == (tmp_path / "a.txt").stat().st_mode & 0o7777

    def test_non_utf8_and_missing_files_skipped(self, tmp_path: Path) -> None:
        _write(tmp_path, "bin.dat", b"\xff\xfex\n")
        (tmp_path / "folder").mkdir()

        plan = _plan(tmp_path, "x", "y", "bin.dat", "folder", "gone.txt")

        assert plan.changes == []
        assert [path for path, _ in plan.skipped] == ["bin.dat", "folder", "gone.txt"]
        assert all(reason for _, reason in plan.skipped)

    def test_unreadable_file_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        real_open = builtins.open

        def fail_open(file: Any, *args: Any, **kwargs: Any) -> Any:
            if str(file).endswith("a.txt"):
                raise PermissionError("denied")
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", fail_open)

        plan = _plan(tmp_path, "x", "y", "a.txt")

        assert plan.changes == []
        assert [path for path, _ in plan.skipped] == ["a.txt"]

    @requires_symlinks
    def test_symlink_skipped(self, tmp_path: Path) -> None:
        _write(tmp_path, "a.txt", b"x\n")
        (tmp_path / "link.txt").symlink_to(tmp_path / "a.txt")

        plan = _plan(tmp_path, "x", "y", "a.txt", "link.txt")

        assert [change.path for change in plan.changes] == ["a.txt"]
        assert plan.skipped == [("link.txt", "symbolic link")]
