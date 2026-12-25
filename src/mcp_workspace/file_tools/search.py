"""File search utilities for glob matching and content searching."""

import functools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pathspec import GitIgnoreSpec, RegexPattern

from mcp_workspace.file_tools.access_rules import GlobPattern, access_rules_warning
from mcp_workspace.file_tools.file_access import list_accessible_files
from mcp_workspace.file_tools.path_utils import normalize_path
from mcp_workspace.file_tools.search_limits import (
    CHARS_PER_LINE,
    MATCH_OVERHEAD,
    RESULT_CHAR_LIMIT,
    CutBy,
    SearchOutput,
    cap_skipped,
    drop_limit_hints,
    fit_prefix,
    folder_counts,
    result_size,
    summarize,
)

# Deliberate internal cap with no lift parameter: search_files returns many
# lines and a single pathological line must not crowd out the rest. Callers
# who need a full line read the file at the reported line number.
_MAX_LINE_CHARS = 500

# Braces are the one silent-zero case that cannot raise: gitignore semantics compile
# them to a valid regex matching them literally, and directories literally named
# '{{cookiecutter.project_slug}}' are real. Detection is textual, so the caller
# gets a note rather than an error.
_BRACE_NOTE = (
    "Glob matched no files and contains '{'. Brace expansion is not supported — "
    "patterns use gitignore/wildmatch semantics, where braces are literal. "
    "Issue one call per alternative, or widen to '*' and filter the results."
)


def _glob_note(glob: str) -> str | None:
    """Explain a zero-match glob when its braces are the likely cause.

    Args:
        glob: Glob pattern that matched no files.

    Returns:
        ``_BRACE_NOTE`` if the pattern contains a brace, else ``None``.
    """
    return _BRACE_NOTE if "{" in glob else None


def _nothing_matches(glob: str) -> ValueError:
    """Build the error for a glob that cannot match anything.

    Returns:
        The error to raise, naming glob.
    """
    return ValueError(
        f"Glob pattern {glob!r} matches nothing by construction "
        "(gitignore comment, blank, negation-only, or unparseable pattern)"
    )


def _match_glob(glob: str, files: list[str]) -> list[str]:
    """Match project-relative paths against a gitignore-semantics glob.

    Args:
        glob: Glob pattern, interpreted with gitignore/wildmatch semantics.
        files: Project-relative paths to filter.

    Returns:
        The subset of ``files`` matching ``glob``.

    Raises:
        ValueError: If the pattern cannot match anything by construction —
            a gitignore comment, a blank line, a negation-only pattern, or a
            pattern pathspec cannot compile (such as an unterminated ``[``).
    """  # noqa: DOC501, DOC502 - _nothing_matches returns the documented ValueError
    try:
        spec = GitIgnoreSpec.from_lines([glob], GlobPattern)
    except re.error as exc:
        raise _nothing_matches(glob) from exc

    usable = any(
        isinstance(p, RegexPattern) and p.regex is not None and p.include
        for p in spec.patterns
    )
    if not usable:
        raise _nothing_matches(glob)

    return [f for f in files if spec.match_file(f)]


# Characters with a wildmatch meaning; a literal path must escape them.
_GLOB_SPECIAL = frozenset("\\[]*?!#")


def _escape_glob(path: str) -> str:
    r"""Backslash-escape wildmatch special characters in a literal path.

    Args:
        path: Literal path text.

    Returns:
        ``path`` with each of ``\ [ ] * ? ! #`` prefixed by a backslash.
    """
    return "".join("\\" + ch if ch in _GLOB_SPECIAL else ch for ch in path)


def _glob_hint(
    files: list[str], matched: list[str], glob: str | None, folder: str
) -> str | None:
    """Build a glob limiting the caller's search to folder, if one is exact.

    The candidate keeps the last segment of the caller's glob below the
    anchored, escaped folder. It is returned only if it matches exactly the
    caller's glob matches inside that folder, so a pasted hint never widens
    or silently changes the search.

    Args:
        files: Every path the search considered.
        matched: The paths the caller's glob matched (all of ``files``
            without a glob).
        glob: The caller's glob, or ``None``.
        folder: Folder to limit the search to, ending with ``/``.

    Returns:
        The glob, or ``None`` if the candidate does not match exactly.
    """
    last = "*" if glob is None else (glob.rstrip("/").rsplit("/", 1)[-1] or "*")
    if last == "**":
        # "/src/pkg/**/*" already matches at any depth
        last = "*"
    candidate = "/" + _escape_glob(folder.rstrip("/")) + "/**/" + last
    expected = {p for p in matched if p.startswith(folder)}
    try:
        actual = set(_match_glob(candidate, files))
    except ValueError:
        return None
    return candidate if actual == expected else None


@dataclass
class _Scan:
    """Outcome of walking the files of a content search.

    Attributes:
        matches: Matches that fit ``max_results``, the size tally and the
            character budget.
        counts: Matches per file, in file order; files without one absent.
        total: Total number of matches.
        cut_by: The limit that cut ``matches`` first, or ``None``.
        needed_chars: Character budget the cut match would have needed, at a
            ``max_result_lines`` cut; else 0.
        skipped: Paths that could not be read, in file order.
    """

    matches: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    total: int = 0
    cut_by: CutBy | None = None
    needed_chars: int = 0
    skipped: list[str] = field(default_factory=list)


def _scan(
    files: list[str],
    compiled: "re.Pattern[str]",
    read_lines: Callable[[str], list[str]],
    context_lines: int,
    max_results: int,
    max_result_lines: int,
) -> _Scan:
    """Walk the files, count matches per file and collect those that fit.

    Args:
        files: Paths to search, in result order.
        compiled: Compiled content pattern.
        read_lines: Returns the lines of one path. ``UnicodeDecodeError`` is a
            silent skip; any other ``ValueError`` or ``OSError`` records the
            path in ``skipped``.
        context_lines: Number of context lines around matches.
        max_results: Maximum number of matches to collect.
        max_result_lines: Collected text is capped at this many lines of
            ``CHARS_PER_LINE`` characters.

    Collection also stops once a lower bound of the matches' JSON size would
    exceed ``RESULT_CHAR_LIMIT`` (``cut_by="size"``). That check precedes the
    ``max_result_lines`` one: a match too large for the result limit cannot
    be returned by raising ``max_result_lines``.

    Returns:
        The scan outcome; counting continues after the first cut.
    """
    scan = _Scan()
    char_budget = max_result_lines * CHARS_PER_LINE
    chars_used = 0  # match text only: the max_result_lines budget
    size_used = 0  # lower bound of the details' JSON size
    returned = 0  # matches in scan.matches, joined blocks counting each match

    for rel_path in files:
        try:
            file_lines = read_lines(rel_path)
        except UnicodeDecodeError:
            # Must precede the next handler: UnicodeDecodeError is a subclass
            # of ValueError. Binary files stay a silent skip.
            continue
        except (ValueError, OSError):
            scan.skipped.append(rel_path)
            continue

        # Last block of this file and the exclusive end index of its window;
        # blocks are never joined across files. Empty until the file's first
        # block is recorded.
        last: dict[str, Any] = {}
        last_end = 0

        for i, line in enumerate(file_lines):
            if not compiled.search(line):
                continue

            scan.total += 1
            scan.counts[rel_path] = scan.counts.get(rel_path, 0) + 1

            # Check if we've already hit the caps for returned matches
            if scan.cut_by is not None:
                continue

            start = max(0, i - context_lines)
            end = min(len(file_lines), i + context_lines + 1)

            if context_lines > 0 and last and start <= last_end:
                # Overlapping or touching window: only the new lines count
                # against the budgets, so a shared line is paid for once.
                added = [_cap_line(raw) for raw in file_lines[last_end:end]]
                delta = "".join("\n" + text for text in added)
                if returned >= max_results:
                    scan.cut_by = "max_results"
                    continue
                if size_used + len(delta) > RESULT_CHAR_LIMIT:
                    scan.cut_by = "size"
                    continue
                if chars_used + len(delta) > char_budget:
                    scan.cut_by = "max_result_lines"
                    scan.needed_chars = chars_used + len(delta)
                    continue

                if "lines" not in last:
                    # Rebuilt so "lines" precedes "text" in the JSON.
                    text = last.pop("text")
                    last["lines"] = [last["line"]]
                    last["text"] = text
                last["lines"].append(i + 1)
                last["text"] += delta
                last_end = max(last_end, end)
                returned += 1
                chars_used += len(delta)
                size_used += len(delta)
                continue

            context = "\n".join(_cap_line(raw) for raw in file_lines[start:end])
            # Escaping only adds characters, so this never exceeds the
            # entry's JSON size and later matches could never fit either.
            entry_size = len(context) + len(rel_path) + MATCH_OVERHEAD

            if returned >= max_results:
                scan.cut_by = "max_results"
                continue
            if size_used + entry_size > RESULT_CHAR_LIMIT:
                scan.cut_by = "size"
                continue
            if chars_used + len(context) > char_budget:
                scan.cut_by = "max_result_lines"
                scan.needed_chars = chars_used + len(context)
                continue

            last = {"file": rel_path, "line": i + 1, "text": context}
            last_end = end
            scan.matches.append(last)
            returned += 1
            chars_used += len(context)
            size_used += entry_size

    return scan


def _cap_line(raw: str) -> str:
    """Return one line without its newline, cut at ``_MAX_LINE_CHARS``.

    Args:
        raw: A file line, newline kept or not.

    Returns:
        The line, or its first ``_MAX_LINE_CHARS`` characters followed by a
        note giving the full length.
    """
    stripped = raw.rstrip("\n")
    if len(stripped) > _MAX_LINE_CHARS:
        stripped = (
            stripped[:_MAX_LINE_CHARS]
            + f" ... [line truncated: showing {_MAX_LINE_CHARS}"
            f" of {len(stripped)} chars]"
        )
    return stripped


def _trim_block(block: dict[str, Any], keep: int, context_lines: int) -> dict[str, Any]:
    """Return a joined block cut after its first ``keep`` matches.

    The text ends with the context window of the last kept match.

    Args:
        block: Joined block with ``lines``, as built by ``_scan``.
        keep: Number of leading matches to keep, at least 1.
        context_lines: Context lines the search used.

    Returns:
        A new entry; with ``lines`` only when ``keep`` is more than 1.
    """
    lines = block["lines"][:keep]
    start = max(0, block["line"] - 1 - context_lines)
    text_lines = block["text"].split("\n")
    end = min(start + len(text_lines), lines[-1] + context_lines)
    out: dict[str, Any] = {"file": block["file"], "line": block["line"]}
    if keep > 1:
        out["lines"] = lines
    out["text"] = "\n".join(text_lines[: end - start])
    return out


def _add_notes(
    result: dict[str, Any], scan: _Scan, note: str | None, glob_note: str | None
) -> None:
    """Add the optional note, glob_note and skipped-files keys to a result.

    Added before fitting, so the fitted result includes them.

    Args:
        result: content_search result dict, modified in place.
        scan: Outcome of ``_scan``.
        note: Literal-pattern note, or ``None``.
        glob_note: Zero-match glob note, or ``None``.
    """
    if note is not None:
        result["note"] = note
    if glob_note is not None:
        result["glob_note"] = glob_note
    result.update(cap_skipped(scan.skipped))


def _files_result(
    scan: _Scan,
    *,
    max_results: int,
    note: str | None,
    glob_note: str | None,
    glob_for: Callable[[str], str | None],
) -> dict[str, Any]:
    """Build the output="files" content_search result, fitted to the size limit.

    Lists the matching paths in file order, capped by ``max_results``. The
    scan's matches and their cut do not apply: ``context_lines`` and
    ``max_result_lines`` shape match text only.

    Args:
        scan: Outcome of ``_scan``.
        max_results: Maximum number of paths to return.
        note: Literal-pattern note, or ``None``.
        glob_note: Zero-match glob note, or ``None``.
        glob_for: Returns a glob limiting the search to a folder, or
            ``None``; feeds the glob hint.

    Returns:
        ``files``, ``total_files``, ``total_matches`` and ``truncated``; when
        truncated also ``folders`` (counting files) and ``hints``.
    """
    paths = list(scan.counts)
    result: dict[str, Any] = {
        "mode": "content_search",
        "files": paths[:max_results],
        "total_files": len(paths),
        "total_matches": scan.total,
        "truncated": len(paths) > max_results,
    }
    _add_notes(result, scan, note, glob_note)

    cut_by: CutBy | None = "max_results" if result["truncated"] else None
    if cut_by is None and result_size(result) > RESULT_CHAR_LIMIT:
        cut_by = "size"
    if cut_by is None:
        return result

    result["truncated"] = True
    result.update(
        summarize(
            # Folders count files here, not matches.
            dict.fromkeys(scan.counts, 1),
            output="files",
            context_lines=0,
            cut_by=cut_by,
            max_results=max_results,
            max_result_lines=0,
            needed_chars=0,
            glob_for=glob_for,
        )
    )
    if fit_prefix(result, "files", RESULT_CHAR_LIMIT):
        result["hints"] = drop_limit_hints(result["hints"])
    return result


def _content_result(
    scan: _Scan,
    *,
    context_lines: int,
    max_results: int,
    max_result_lines: int,
    note: str | None,
    glob_note: str | None,
    glob_for: Callable[[str], str | None],
    output: SearchOutput,
) -> dict[str, Any]:
    """Build the content_search result of a scan, fitted to the size limit.

    Args:
        scan: Outcome of ``_scan``.
        context_lines: Context lines the search used.
        max_results: ``max_results`` the search used.
        max_result_lines: ``max_result_lines`` the search used.
        note: Literal-pattern note, or ``None``.
        glob_note: Zero-match glob note, or ``None``.
        glob_for: Returns a glob limiting the search to a folder, or
            ``None``; feeds the glob hint.
        output: ``"files"`` returns the matching paths instead of the
            matches; see ``_files_result``.

    Returns:
        content_search result dict of at most ``RESULT_CHAR_LIMIT``
        characters of indent=2 JSON. When truncated it carries the summary
        keys ``total_files``, ``matched_files``, ``folders`` and ``hints``;
        if fitting dropped matches, no hint suggests raising ``max_results``
        or ``max_result_lines``. Carries a ``skipped_files`` key listing the
        first 20 project-relative paths that could not be read — a path
        rejected by the security check, or an unreadable file — and a
        ``total_skipped_files`` key with their count, both present only when
        any path was skipped. Capping ``skipped_files`` does not set
        ``truncated``.
    """
    if output == "files":
        return _files_result(
            scan,
            max_results=max_results,
            note=note,
            glob_note=glob_note,
            glob_for=glob_for,
        )

    result: dict[str, Any] = {
        "mode": "content_search",
        "details": scan.matches,
        "total_matches": scan.total,
        "truncated": False,
    }
    _add_notes(result, scan, note, glob_note)

    cut_by = scan.cut_by
    if cut_by is None and result_size(result) > RESULT_CHAR_LIMIT:
        cut_by = "size"
    if cut_by is None:
        return result

    result["truncated"] = True
    result.update(
        summarize(
            scan.counts,
            output="matches",
            context_lines=context_lines,
            cut_by=cut_by,
            max_results=max_results,
            max_result_lines=max_result_lines,
            needed_chars=scan.needed_chars,
            glob_for=glob_for,
        )
    )
    details = scan.matches
    if fit_prefix(result, "details", RESULT_CHAR_LIMIT):
        result["hints"] = drop_limit_hints(result["hints"])
        _put_back_trimmed(result, details, context_lines)
    return result


def _put_back_trimmed(
    result: dict[str, Any], details: list[dict[str, Any]], context_lines: int
) -> None:
    """Append the first dropped block, trimmed to as many matches as fit.

    A joined block can hold many matches; dropping it whole would lose the
    ones that still fit within ``RESULT_CHAR_LIMIT``.

    Args:
        result: Fitted content_search result, modified in place.
        details: The entries before fitting, in order.
        context_lines: Context lines the search used.
    """
    kept = len(result["details"])
    if kept >= len(details) or "lines" not in details[kept]:
        return
    block = details[kept]
    head = details[:kept]
    lo, hi = 0, len(block["lines"]) - 1  # invariant: keep=lo fits (0 = none)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        result["details"] = head + [_trim_block(block, mid, context_lines)]
        if result_size(result) <= RESULT_CHAR_LIMIT:
            lo = mid
        else:
            hi = mid - 1
    result["details"] = (
        head + [_trim_block(block, lo, context_lines)] if lo > 0 else head
    )


def _read_local_lines(project_dir: Path, rel_path: str) -> list[str]:
    """Read one working-tree file as UTF-8 lines.

    Args:
        project_dir: Project root directory.
        rel_path: Project-relative path.

    Returns:
        The file's lines, newlines kept.
    """
    abs_path, _ = normalize_path(rel_path, project_dir)
    with open(abs_path, encoding="utf-8") as f:
        return f.readlines()


def search_paths(
    files: list[str],
    read_lines: Callable[[str], list[str]],
    glob: str | None = None,
    pattern: str | None = None,
    context_lines: int = 0,
    max_results: int = 50,
    max_result_lines: int = 200,
    output: SearchOutput = "matches",
) -> dict[str, Any]:
    """Search a given file list by glob and/or content regex.

    The engine behind ``search_files``, on an injected file list and reader.

    Args:
        files: Relative, forward-slash paths to consider, in result order.
        read_lines: Returns the lines of one path, newlines kept. Raising
            ``UnicodeDecodeError`` skips the path silently; any other
            ``ValueError`` or ``OSError`` reports it in ``skipped_files``
            (first 20) and counts it in ``total_skipped_files``.
        glob: Glob pattern with gitignore/wildmatch semantics; see
            ``search_files``.
        pattern: Python regex to match file contents. Invalid regex patterns
            are automatically treated as literal text.
        context_lines: Number of context lines around matches. Blocks of one
            file that overlap or touch are joined into one entry whose
            ``lines`` lists every matching line number.
        max_results: Maximum number of matches to return; a joined block
            counts each of its matches.
        max_result_lines: Character budget for match text:
            ``max_result_lines × 120`` characters, within the 30,000-character
            result limit. No effect with ``output="files"``.
        output: Content search returns the matches (``"matches"``) or only
            the matching file paths (``"files"``); see ``search_files``.

    Returns:
        Dictionary with search results, with the same keys as
        ``search_files``.

    Raises:
        ValueError: If neither glob nor pattern is provided, or if the glob
            matches nothing by construction (gitignore comment, blank,
            negation-only, or unparseable pattern).
    """
    if glob is None and pattern is None:
        raise ValueError("At least one of 'glob' or 'pattern' must be provided")

    matched = _match_glob(glob, files) if glob is not None else files
    glob_note = _glob_note(glob) if glob is not None and not matched else None

    # Content search mode: pattern provided
    if pattern is not None:
        try:
            compiled = re.compile(pattern)
            note = None
        except re.error:
            compiled = re.compile(re.escape(pattern))
            note = (
                "Pattern treated as literal text (invalid regex). "
                "Use Python re syntax for regex search."
            )

        scan = _scan(
            matched,
            compiled,
            read_lines,
            context_lines,
            max_results,
            max_result_lines,
        )
        return _content_result(
            scan,
            context_lines=context_lines,
            max_results=max_results,
            max_result_lines=max_result_lines,
            note=note,
            glob_note=glob_note,
            glob_for=functools.partial(_glob_hint, files, matched, glob),
            output=output,
        )

    # File search mode: glob only
    total = len(matched)
    truncated = total > max_results

    file_result: dict[str, Any] = {
        "mode": "file_search",
        "files": matched[:max_results],
        "total_files": total,
        "truncated": truncated,
    }
    if glob_note is not None:
        file_result["glob_note"] = glob_note

    if result_size(file_result) > RESULT_CHAR_LIMIT:
        file_result["truncated"] = True
    if file_result["truncated"]:
        file_result["folders"] = folder_counts(dict.fromkeys(matched, 1))
        fit_prefix(file_result, "files", RESULT_CHAR_LIMIT)

    return file_result


def search_files(
    project_dir: Path,
    glob: str | None = None,
    pattern: str | None = None,
    context_lines: int = 0,
    max_results: int = 50,
    max_result_lines: int = 200,
    output: SearchOutput = "matches",
) -> dict[str, Any]:
    """Search file contents by regex and/or find files by glob pattern.

    Args:
        project_dir: Project root directory.
        glob: Glob pattern with gitignore/wildmatch semantics. Examples:
            ``*.py`` (unanchored — any .py at any depth, unlike a shell
            glob), ``tests/**/test_*.py``, ``/README.md`` (root only).
            Brace expansion is NOT supported: ``{a,b}/f.py`` matches a
            literal ``{a,b}`` directory. Issue one call per alternative, or
            widen to ``*`` and filter. On Windows, matching is
            case-insensitive by design, so a glob cannot detect a filename
            casing mismatch — use ``git ls-files``, which reports the name as
            recorded in the index.
        pattern: Python regex to match file contents. Invalid regex patterns
            are automatically treated as literal text.
            (e.g. "def foo", "TODO.*fix")
        context_lines: Number of context lines around matches. Blocks of one
            file that overlap or touch are joined into one entry whose
            ``lines`` lists every matching line number.
        max_results: Maximum number of matches or files to return; a joined
            block counts each of its matches, as ``total_matches`` does.
        max_result_lines: Character budget for match text:
            ``max_result_lines × 120`` characters, within the 30,000-character
            result limit. No effect with ``output="files"``.
        output: What a content search returns. ``"matches"`` (default):
            ``details`` with each match. ``"files"``: ``files``, the matching
            paths in file order, capped by ``max_results``; ``context_lines``
            and ``max_result_lines`` have no effect. A glob-only search
            ignores it.

    Returns:
        Dictionary with search results, at most 30,000 characters of
        indent=2 JSON before ``warning`` is added. A truncated result keeps
        the leading entries that fit. A truncated content search adds
        ``folders`` (top 10 below the common parent, counting matches, or
        files with ``output="files"``) and ``hints`` (pasteable narrowing
        suggestions); with ``output="matches"`` also ``total_files`` and
        ``matched_files`` (top 20 files by match count). A truncated glob-only
        search adds ``folders`` counting files. Carries a ``glob_note`` key when the
        glob matched no files and contains ``{``, which wildmatch treats
        literally, distinguishing that from a genuine no-such-file result.
        A content search carries a ``skipped_files`` key listing the first 20
        project-relative paths that could not be read — a path rejected by the
        security check, or an unreadable file — and a ``total_skipped_files``
        key with their count, both present only when any path was skipped.
        Carries a "warning" key with the invalid-rules warning while
        .mcp-file-access is invalid.

    Raises:
        ValueError: If neither glob nor pattern is provided, or if the glob
            matches nothing by construction (gitignore comment, blank,
            negation-only, or unparseable pattern).
    """
    if glob is None and pattern is None:
        raise ValueError("At least one of 'glob' or 'pattern' must be provided")

    # Includes the gitignored paths .mcp-file-access exposes, unmarked
    listing = list_accessible_files(".", project_dir)
    all_files = listing.files
    warning = access_rules_warning(listing.problems)

    result = search_paths(
        all_files,
        functools.partial(_read_local_lines, project_dir),
        glob,
        pattern,
        context_lines,
        max_results,
        max_result_lines,
        output,
    )
    if warning is not None:
        result["warning"] = warning

    return result
