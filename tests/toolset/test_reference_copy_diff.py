"""Unit tests for the dry-run diff report of copy_reference_files."""

from typing import Any

import pytest

from mcp_workspace.toolset._reference_copy_diff import (
    cap_diffs,
    describe_difference,
    line_ending_label,
)


@pytest.mark.parametrize(
    ("data", "label"),
    [
        (b"a\r\nb\r\n", "CRLF"),
        (b"a\nb\n", "LF"),
        (b"a\rb\r", "CR"),
        (b"a\r\nb\n", "mixed"),
        (b"no newline", "none"),
        (b"", "none"),
    ],
)
def test_line_ending_label(data: bytes, label: str) -> None:
    assert line_ending_label(data) == label


def test_text_change_gives_unified_diff() -> None:
    diff, notes = describe_difference(b"one\nTWO\n", b"one\ntwo\n", "dir/f.txt")

    assert diff is not None
    assert "--- a/dir/f.txt" in diff
    assert "+++ b/dir/f.txt" in diff
    assert "-two\n" in diff
    assert "+TWO\n" in diff
    assert not notes


def test_only_line_endings_differ_gives_no_diff_and_a_note() -> None:
    diff, notes = describe_difference(b"one\r\ntwo\r\n", b"one\ntwo\n", "f.txt")

    assert diff is None
    assert notes == ["line endings: destination LF, checkout writes CRLF"]


def test_text_change_and_line_endings_gives_both() -> None:
    diff, notes = describe_difference(b"one\r\nTWO\r\n", b"one\ntwo\n", "f.txt")

    assert diff is not None
    assert "\r" not in diff
    assert "+TWO\n" in diff
    assert notes == ["line endings: destination LF, checkout writes CRLF"]


def test_no_note_when_one_side_has_no_line_endings() -> None:
    _, notes = describe_difference(b"one", b"one\ntwo\n", "f.txt")

    assert not notes


@pytest.mark.parametrize(
    ("rendered", "current"),
    [(b"a\0b\n", b"a\n"), (b"a\n", b"a\0b\n")],
)
def test_nul_byte_on_either_side_is_binary(rendered: bytes, current: bytes) -> None:
    diff, _ = describe_difference(rendered, current, "f.bin")

    assert diff == "binary, differs"


def test_undecodable_bytes_are_replaced() -> None:
    diff, _ = describe_difference(b"\xff\xfe x\n", b"y\n", "f.txt")

    assert diff is not None
    assert "�" in diff


def _item(diff: str | None) -> dict[str, Any]:
    return {"diff": diff, "warnings": []}


def _lines(count: int, tag: str) -> str:
    return "".join(f"{tag}{i}\n" for i in range(count))


def test_cap_diffs_cuts_across_items_in_order() -> None:
    items = [_item(_lines(3, "a")), _item(_lines(4, "b")), _item(_lines(2, "c"))]

    cap_diffs(items, 5)

    assert items[0]["diff"] == _lines(3, "a")
    assert not items[0]["warnings"]
    assert items[1]["diff"] == "b0\nb1\n[diff truncated]\n"
    assert items[2]["diff"] is None
    assert items[2]["warnings"] == ["diff truncated"]


def test_cap_diffs_skips_items_without_diff() -> None:
    items = [_item(None), _item(_lines(5, "a")), _item(None), _item(_lines(1, "b"))]

    cap_diffs(items, 5)

    assert items[0]["diff"] is None
    assert not items[0]["warnings"]
    assert items[1]["diff"] == _lines(5, "a")
    assert items[2]["diff"] is None
    assert not items[2]["warnings"]
    assert items[3]["diff"] is None
    assert items[3]["warnings"] == ["diff truncated"]


@pytest.mark.parametrize("max_lines", [None, 0])
def test_cap_diffs_without_cap_leaves_items_unchanged(max_lines: int | None) -> None:
    items = [_item(_lines(3, "a")), _item(_lines(4, "b"))]

    cap_diffs(items, max_lines)

    assert items == [_item(_lines(3, "a")), _item(_lines(4, "b"))]
