"""Regex find and replace across many files, line by line."""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from mcp_workspace.file_tools.access_rules import access_rules_warning
from mcp_workspace.file_tools.byte_writer import write_bytes_atomically
from mcp_workspace.file_tools.file_access import (
    FileAccess,
    list_accessible_files,
    require_access,
)
from mcp_workspace.file_tools.line_endings import target_newline
from mcp_workspace.file_tools.path_utils import normalize_path
from mcp_workspace.file_tools.search import _glob_note, _match_glob
from mcp_workspace.file_tools.search_limits import RESULT_CHAR_LIMIT, SKIPPED_LIMIT
from mcp_workspace.utils.git_paths import fold_path

# Only these end a line; str.splitlines() would also split at form feeds and
# Unicode separators. The group keeps the breaks, so they are put back unchanged.
_LINE_BREAK = re.compile(r"(\r\n|\r|\n)")

_SAMPLE_CHARS = 200
_SAMPLE_LEAD = 40
_SAMPLE_FILES = 5
# Shares of RESULT_CHAR_LIMIT that leave room for the file list
_SECTION_CHARS = 8_000
_NOTE_CHARS = 4_000
# Counts are aligned after paths up to this length
_PATH_WIDTH = 80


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
    # The atomic write creates a file beside the target and renames it over it
    writable = os.access(path, os.W_OK) and os.access(path.parent, os.W_OK)
    return None if writable else "no write permission"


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


def _fit_lines(lines: list[str], budget: int) -> list[str]:
    """Keep the leading lines that fit into budget characters once joined.

    Returns:
        All lines, or the first ones followed by ``… N more files``.
    """
    if len("\n".join(lines)) <= budget:
        return lines
    # Room for the longest possible last line
    size = len(f"… {len(lines)} more files")
    kept = 0
    for line in lines:
        size += len(line) + 1
        if size > budget:
            break
        kept += 1
    return [*lines[:kept], f"… {len(lines) - kept} more files"]


def _file_lines(
    changes: list[FileChange], untracked: set[str] | None = None
) -> list[str]:
    """List the files with their match counts.

    Returns:
        One line per file, in the given order.
    """
    width = min(_PATH_WIDTH, max((len(change.path) for change in changes), default=0))
    hidden = untracked or set()
    return [
        f"{change.path:<{width}}   {change.count}"
        + (" (unchanged)" if change.new == change.old else "")
        + (" (not shown by git diff)" if change.path in hidden else "")
        for change in changes
    ]


def _sample_lines(changes: list[FileChange]) -> list[str]:
    """Show one changed line of each of the first files that change.

    Returns:
        The section, or nothing when no file changes.
    """
    samples = [(change.path, change.sample) for change in changes if change.sample]
    lines: list[str] = []
    for path, sample in samples[:_SAMPLE_FILES]:
        lines += [f"  {path}:{sample.line}", f"  - {sample.old}", f"  + {sample.new}"]
    return ["Samples:", *lines] if lines else []


def _skipped_lines(skipped: list[tuple[str, str]]) -> list[str]:
    """List the first skipped files with their reasons.

    Returns:
        The section, or nothing when no file was skipped.
    """
    if not skipped:
        return []
    lines = [f"  {path}: {reason}" for path, reason in skipped[:SKIPPED_LIMIT]]
    total = (
        [f"… {len(skipped)} files skipped in total"]
        if len(skipped) > SKIPPED_LIMIT
        else []
    )
    return ["Skipped:", *_fit_lines(lines, _SECTION_CHARS), *total]


def format_preview(targets: Targets, plan: Plan, expected_count: int | None) -> str:
    """Build the reply of a preview.

    Args:
        targets: Files the glob reaches, with the notes about the listing.
        plan: What the replacement would do.
        expected_count: Number of matches the caller expects, if given.

    Returns:
        At most ``RESULT_CHAR_LIMIT`` characters; only the file list is cut to
        make the rest fit.
    """
    changes = sorted(plan.changes, key=lambda change: -change.count)
    found = sum(change.count for change in changes)
    refused = _refused_lines(plan)
    header = (
        f"Preview, nothing written: {found} matches in {len(changes)} files"
        if found
        else "0 matches, nothing written"
    )

    rest = _sample_lines(changes)
    rest += _info_lines(targets, plan)
    if refused:
        rest.append("The real run will be refused, no write access:")
        rest += _fit_lines(refused, _SECTION_CHARS)
    if expected_count is not None and expected_count != found:
        rest.append(f"expected_count={expected_count} differs: found {found} matches")
    if found and not refused:
        rest.append(f"To write: dry_run=false, expected_count={found}")

    return _join_reply(header, _file_lines(changes), rest)


def _refused_lines(plan: Plan) -> list[str]:
    """List the files that may not be written.

    Returns:
        One line per refused file, with the reason.
    """
    return [
        f"  {change.path}: {change.refusal}"
        for change in plan.changes
        if change.refusal is not None
    ]


def _info_lines(targets: Targets, plan: Plan) -> list[str]:
    """Collect what preview and real run both report besides the matches.

    Returns:
        The notes about the listing and the skipped files.
    """
    notes = [note[:_NOTE_CHARS] for note in targets.notes]
    return notes + _skipped_lines(plan.skipped)


def _join_reply(header: str, files: list[str], rest: list[str]) -> str:
    """Join a reply, cutting the file list to stay within the limit.

    Returns:
        At most ``RESULT_CHAR_LIMIT`` characters.
    """
    # The two extra characters join the file list to its neighbours
    budget = RESULT_CHAR_LIMIT - len("\n".join([header, *rest])) - 2
    return "\n".join([header, *_fit_lines(files, budget), *rest])


def _untracked(project_dir: Path, paths: list[str]) -> set[str] | None:
    """Find the paths whose changes ``git diff`` does not show.

    The repository may start above project_dir: ``git diff`` works in a
    subfolder too.

    Returns:
        The paths that are not in the index, or None without a git repository.

    Raises:
        ValueError: If git fails to open the repository or read its index.
    """  # noqa: DOC502 - raised by open_checkout / read_index
    # Lazy import: keeps GitPython off the server startup import path
    from mcp_workspace.git_operations.checkout_render import (  # pylint: disable=import-outside-toplevel
        open_checkout,
    )

    workspace = project_dir.resolve()
    for root in (workspace, *workspace.parents):
        with open_checkout(root, None) as checkout:
            if checkout is None:
                continue
            index = checkout.read_index()
        # Index paths start at the repository root
        prefix = workspace.relative_to(root)
        return {
            path for path in paths if fold_path((prefix / path).as_posix()) not in index
        }
    return None


def _write_changes(project_dir: Path, changes: list[FileChange]) -> None:
    """Write every new content, or leave all files as they were.

    Args:
        project_dir: Project root directory.
        changes: Files whose content changes.

    Raises:
        OSError: If a write fails; names that file and any file that could not
            be restored.
    """
    written: list[tuple[Path, FileChange]] = []
    for change in changes:
        path, _ = normalize_path(change.path, project_dir)
        # Listed before writing: a failed write may have removed the file
        written.append((path, change))
        try:
            write_bytes_atomically(path, change.new, executable=False, mode=change.mode)
        except OSError as exc:
            message = f"Could not write '{change.path}': {exc}"
            failed = _restore(written)
            if failed:
                message += f". Could not restore: {', '.join(failed)}"
            else:
                message += ". All files are as they were before."
            raise OSError(message) from exc


def _restore(written: list[tuple[Path, FileChange]]) -> list[str]:
    """Write the old content back where a file differs from it or is missing.

    Returns:
        The paths that could not be restored.
    """
    failed: list[str] = []
    for path, change in written:
        try:
            if path.exists() and path.read_bytes() == change.old:
                continue
            write_bytes_atomically(path, change.old, executable=False, mode=change.mode)
        except OSError:
            failed.append(change.path)
    return failed


def _format_result(targets: Targets, plan: Plan, untracked: set[str] | None) -> str:
    """Build the reply of a real run.

    Args:
        targets: Files the glob reaches, with the notes about the listing.
        plan: What was written.
        untracked: Changed files that git does not track; None without a
            git repository.

    Returns:
        At most ``RESULT_CHAR_LIMIT`` characters; only the file list is cut to
        make the rest fit.
    """
    changes = sorted(plan.changes, key=lambda change: -change.count)
    found = sum(change.count for change in changes)
    changed = sum(change.new != change.old for change in changes)
    header = (
        f"Replaced {found} matches, {changed} files changed"
        if found
        else "0 matches, nothing written"
    )
    rest = _info_lines(targets, plan)
    if untracked is None:
        rest.append("No git repository: git diff does not show these changes")
    return _join_reply(header, _file_lines(changes, untracked), rest)


def run_replace(
    project_dir: Path,
    targets: Targets,
    regex: re.Pattern[str],
    replacement: str,
    *,
    dry_run: bool,
    expected_count: int | None,
) -> str:
    """Preview the replacement, or write all files that change.

    The caller of a real run holds the locks of all target files.

    Args:
        project_dir: Project root directory.
        targets: Files the glob reaches, from ``list_targets``.
        regex: Pattern from ``compile_replacement``.
        replacement: The replacement it was checked with.
        dry_run: Write nothing and describe what would happen.
        expected_count: Number of matches the caller expects, if given.

    Returns:
        The reply for the caller.

    Raises:
        ValueError: If a match is empty, or a real run is refused because the
            count differs or a file may not be written. Nothing is written.
        OSError: If a write fails.
    """  # noqa: DOC502 - raised by plan_replacements and _write_changes
    plan = plan_replacements(project_dir, targets.files, regex, replacement)
    if dry_run:
        return format_preview(targets, plan, expected_count)

    found = sum(change.count for change in plan.changes)
    if expected_count is not None and expected_count != found:
        raise ValueError(
            f"expected_count={expected_count} differs: found {found} matches. "
            "Nothing was written."
        )
    refused = _refused_lines(plan)
    if refused:
        raise ValueError(
            "\n".join(
                [
                    "Nothing was written, no write access:",
                    *_fit_lines(refused, _SECTION_CHARS),
                ]
            )
        )

    changes = [change for change in plan.changes if change.new != change.old]
    # Before the first write, so that a git error leaves everything untouched
    untracked = (
        _untracked(project_dir, [change.path for change in changes])
        if changes
        else set()
    )
    _write_changes(project_dir, changes)
    return _format_result(targets, plan, untracked)
