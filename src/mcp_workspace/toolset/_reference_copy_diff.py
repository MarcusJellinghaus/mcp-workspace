"""Dry-run diff text for copy_reference_files, and the cap across items."""

from typing import Any

from mcp_coder_utils.fs import count_line_endings, normalize_line_endings

from mcp_workspace.file_tools.edit_file import create_diff

_BINARY_DIFF = "binary, differs"
_TRUNCATED_MARKER = "[diff truncated]\n"
_TRUNCATED_WARNING = "diff truncated"


def line_ending_label(data: bytes) -> str:
    """Name the line-ending style of ``data``.

    Returns:
        "CRLF", "LF" or "CR" when only that style occurs, "mixed" when several
        do, "none" when the data has no line break.
    """
    crlf, lone_lf, lone_cr = count_line_endings(data)
    present = [
        label
        for label, count in (("CRLF", crlf), ("LF", lone_lf), ("CR", lone_cr))
        if count
    ]
    if not present:
        return "none"
    if len(present) > 1:
        return "mixed"
    return present[0]


def describe_difference(
    rendered: bytes, current: bytes, dest: str
) -> tuple[str | None, list[str]]:
    """Describe how the destination differs from what checkout writes.

    Args:
        rendered: The bytes a checkout writes.
        current: The destination's bytes.
        dest: Destination path, used in the diff headers.

    Returns:
        ``(diff, notes)``. ``diff`` is a unified diff of current → rendered with
        line endings normalised, "binary, differs" when either side is
        binary, or None when only line endings differ. ``notes`` holds a
        line-endings note when both sides have line breaks in different styles.
    """
    # Imported here: conflicts imports GitPython, which building the tools must not.
    from mcp_workspace.git_operations.conflicts import (  # pylint: disable=import-outside-toplevel
        is_binary,
    )

    notes: list[str] = []
    current_label = line_ending_label(current)
    rendered_label = line_ending_label(rendered)
    if current_label != rendered_label and "none" not in (
        current_label,
        rendered_label,
    ):
        notes.append(
            f"line endings: destination {current_label}, "
            f"checkout writes {rendered_label}"
        )

    if is_binary(current) or is_binary(rendered):
        return _BINARY_DIFF, notes

    diff = create_diff(_normalised_text(current), _normalised_text(rendered), dest)
    return (diff or None), notes


def _normalised_text(data: bytes) -> str:
    """Decode ``data`` for diffing.

    Returns:
        The text, undecodable bytes replaced, with LF line endings.
    """
    return normalize_line_endings(data.decode("utf-8", errors="replace"))


def cap_diffs(items: list[dict[str, Any]], max_lines: int | None) -> None:
    """Cap the combined ``"diff"`` text across items, in order, in place.

    The item that crosses the budget is cut there and ends with a
    "[diff truncated]" line; each later item with a diff gets ``diff`` None and
    a "diff truncated" warning. ``max_lines`` None or 0 means no cap.

    Args:
        items: Result items with ``"diff"`` (``str | None``) and
            ``"warnings"`` (``list[str]``).
        max_lines: Total diff lines allowed across all items.
    """
    if not max_lines:
        return
    budget = max_lines
    for item in items:
        diff = item.get("diff")
        if not diff:
            continue
        if budget <= 0:
            item["diff"] = None
            item["warnings"].append(_TRUNCATED_WARNING)
            continue
        lines = diff.splitlines(keepends=True)
        if len(lines) > budget:
            kept = "".join(lines[:budget])
            if not kept.endswith("\n"):
                kept += "\n"
            item["diff"] = kept + _TRUNCATED_MARKER
        budget -= len(lines)
