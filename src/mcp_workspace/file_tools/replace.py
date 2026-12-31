"""Regex find and replace across many files, line by line."""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from mcp_workspace.file_tools.access_rules import access_rules_warning
from mcp_workspace.file_tools.file_access import (
    FileAccess,
    list_accessible_files,
    require_access,
)
from mcp_workspace.file_tools.line_endings import target_newline
from mcp_workspace.file_tools.path_utils import normalize_path
from mcp_workspace.file_tools.search import _glob_note, _match_glob

# Only these end a line; str.splitlines() would also split at form feeds and
# Unicode separators. The group keeps the breaks, so they are put back unchanged.
_LINE_BREAK = re.compile(r"(\r\n|\r|\n)")

_SAMPLE_CHARS = 200
_SAMPLE_LEAD = 40


@dataclass(frozen=True)
class Targets:
    """The files a glob reaches.

    Attributes:
        files: Project-relative paths, forward-slash separated.
        notes: The access-rules warning and the brace glob note, when they apply.
    """

    files: list[str]
    notes: list[str]


@dataclass(frozen=True)
class Sample:
    """One changed line before and after, long lines cut.

    Attributes:
        line: 1-based line number in the old content.
        old: The line as it is.
        new: The line as it would be.
    """

    line: int
    old: str
    new: str


@dataclass(frozen=True)
class FileChange:
    """A file with matches.

    Attributes:
        path: Project-relative path.
        count: Number of matched places.
        old: Current content.
        new: Content after replacing; equal to old when nothing changes.
        mode: Permission bits of the file.
        refusal: Why the file may not be written, or None.
        sample: The first changed line, or None when nothing changes.
    """

    path: str
    count: int
    old: bytes
    new: bytes
    mode: int
    refusal: str | None
    sample: Sample | None


@dataclass(frozen=True)
class Plan:
    """What a replacement would do, with all new contents in memory.

    Attributes:
        changes: Every file with matches.
        skipped: ``(path, reason)`` of the files that could not be processed.
    """

    changes: list[FileChange]
    skipped: list[tuple[str, str]]


def compile_replacement(pattern: str, replacement: str) -> re.Pattern[str]:
    """Compile the pattern and check the replacement, before any file is read.

    An invalid pattern is an error: searching it as literal text instead would
    rewrite files the caller did not mean.

    Args:
        pattern: Python regular expression.
        replacement: Replacement template; may refer to groups.

    Returns:
        The compiled pattern.

    Raises:
        ValueError: If the pattern or the replacement is invalid.
    """
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression {pattern!r}: {exc}") from exc
    try:
        # The template is parsed even though nothing is searched
        regex.sub(replacement, "")
    except (re.error, IndexError) as exc:
        raise ValueError(f"Invalid replacement {replacement!r}: {exc}") from exc
    return regex


def list_targets(project_dir: Path, glob: str) -> Targets:
    """List the files the glob matches among those that are accessible.

    Args:
        project_dir: Project root directory.
        glob: Glob pattern with gitignore/wildmatch semantics, as in search_files.

    Returns:
        The matching files and the notes about the listing.

    Raises:
        ValueError: If the glob matches nothing by construction.
    """  # noqa: DOC502 - raised by _match_glob
    listing = list_accessible_files(".", project_dir)
    files = _match_glob(glob, listing.files)
    notes = [
        access_rules_warning(listing.problems),
        None if files else _glob_note(glob),
    ]
    return Targets(files, [note for note in notes if note is not None])


def _cut(line: str, start: int) -> str:
    """Cut a line to about ``_SAMPLE_CHARS`` characters beginning at start.

    Returns:
        The piece, with ``…`` on each side that was cut.
    """
    end = start + _SAMPLE_CHARS
    head = "…" if start > 0 else ""
    tail = "…" if end < len(line) else ""
    return f"{head}{line[start:end]}{tail}"


def _read(project_dir: Path, rel: str) -> tuple[Path, bytes, str, int] | str:
    """Read one target.

    A link is not followed: link and target would both be changed, applying the
    replacement twice.

    Returns:
        Absolute path, raw bytes, decoded text and permission bits, or the
        reason why the file is skipped.
    """
    try:
        if (project_dir / rel).is_symlink():
            return "symbolic link"
        path, _ = normalize_path(rel, project_dir)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            return "not a regular file"
        with open(path, "rb") as handle:
            raw = handle.read()
        return path, raw, raw.decode("utf-8"), stat.S_IMODE(info.st_mode)
    except UnicodeDecodeError:
        return "not UTF-8"
    except (OSError, ValueError) as exc:
        return f"cannot be read: {exc}"


def _refusal(project_dir: Path, rel: str, path: Path) -> str | None:
    """Tell why a file may not be written.

    Returns:
        The reason, or None when writing is allowed.
    """
    try:
        require_access(rel, project_dir, FileAccess.READ_WRITE)
    except ValueError as exc:
        return str(exc)
    return None if os.access(path, os.W_OK) else "no write permission"


def _plan_file(
    project_dir: Path,
    rel: str,
    regex: re.Pattern[str],
    replacement: str,
    content: tuple[Path, bytes, str, int],
) -> FileChange | None:
    """Replace the matches of one file in memory, line by line.

    Returns:
        The change, or None when nothing matches.

    Raises:
        ValueError: If a match is empty, or the new text cannot be encoded.
    """
    path, raw, text, mode = content
    newline: str | None = None
    first_match = 0

    def expand(match: re.Match[str]) -> str:
        nonlocal newline, first_match
        if match.start() == match.end():
            # Text would be inserted at places nobody asked to change
            raise ValueError(
                f"Pattern {regex.pattern!r} has an empty match in '{rel}'; "
                "nothing was replaced. Use a pattern that always matches text."
            )
        first_match = min(first_match, match.start())
        result = match.expand(replacement)
        if "\n" not in result and "\r" not in result:
            return result
        if newline is None:
            newline = target_newline(raw, rel, project_dir)
        return _LINE_BREAK.sub(newline, result)

    parts = _LINE_BREAK.split(text)
    count = 0
    sample: Sample | None = None
    # Lines are at the even indices, their breaks between them. An empty last
    # part is the end of the text, not a line.
    line_count = len(parts) if parts[-1] else len(parts) - 1
    for index in range(0, line_count, 2):
        old_line = parts[index]
        first_match = len(old_line)
        parts[index], found = regex.subn(expand, old_line)
        count += found
        if sample is None and parts[index] != old_line:
            start = max(0, first_match - _SAMPLE_LEAD)
            sample = Sample(
                index // 2 + 1, _cut(old_line, start), _cut(parts[index], start)
            )
    if not count:
        return None

    try:
        new = "".join(parts).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(
            f"Replacement {replacement!r} cannot be written as UTF-8: {exc}"
        ) from exc
    return FileChange(
        rel, count, raw, new, mode, _refusal(project_dir, rel, path), sample
    )


def plan_replacements(
    project_dir: Path, files: list[str], regex: re.Pattern[str], replacement: str
) -> Plan:
    """Compute every new content without writing anything.

    Args:
        project_dir: Project root directory.
        files: Project-relative paths, as listed by ``list_targets``.
        regex: Pattern from ``compile_replacement``.
        replacement: The replacement it was checked with.

    Returns:
        The files with matches and the skipped files, both in the given order.

    Raises:
        ValueError: If any match is empty, or a new text cannot be encoded.
    """  # noqa: DOC502 - raised by _plan_file
    changes: list[FileChange] = []
    skipped: list[tuple[str, str]] = []
    for rel in files:
        content = _read(project_dir, rel)
        if isinstance(content, str):
            skipped.append((rel, content))
            continue
        change = _plan_file(project_dir, rel, regex, replacement, content)
        if change is not None:
            changes.append(change)
    return Plan(changes, skipped)
