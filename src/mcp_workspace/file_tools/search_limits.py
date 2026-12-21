"""Size limits and summary for search results."""

import json
import math
from collections import Counter
from collections.abc import Callable
from typing import Any, Literal

# Largest search result, in characters of its indent=2 JSON text. Keeps a
# single tool reply within what a client reads in one go.
RESULT_CHAR_LIMIT = 30_000

# Share of the result the summary keys may take together, so the matches
# that fit are not crowded out by the overview.
SUMMARY_CHAR_LIMIT = 6_000

# Files listed in the ``matched_files`` summary of a truncated result.
TOP_FILES = 20

# Folders listed in the ``folders`` summary of a truncated result.
TOP_FOLDERS = 10

# Characters per line of the ``max_result_lines`` budget; the scan and the
# hint that suggests a larger value must use the same rate.
CHARS_PER_LINE = 120

# Largest max_result_lines worth suggesting: its budget equals the result
# limit, so the size limit cuts before any larger value could.
MAX_USEFUL_RESULT_LINES = RESULT_CHAR_LIMIT // CHARS_PER_LINE

# Fixed indent=2 JSON cost of one details entry beyond its text and path:
# braces, the "file"/"line"/"text" keys, quotes, indent, a 1-digit line number.
# A lower bound, so the scan's size tally never stops collecting too early,
# and every entry costs something, so empty matching lines cannot pile up.
MATCH_OVERHEAD = 60

# Hints that suggest lifting a limit start with these parameter names.
_LIMIT_HINT_PREFIXES = ("max_results=", "max_result_lines=")

# Hint given when no specific one applies, so a truncated result always
# tells the caller how to narrow it.
FALLBACK_HINT = "a more specific pattern narrows the result"

# The limit that cut the list of returned matches first.
CutBy = Literal["max_results", "max_result_lines", "size"]

# What a content search returns: the matches, or only the matching paths.
SearchOutput = Literal["matches", "files"]

# A run over a tree of unreadable files (permissions, broken links) must not
# turn the skipped list into the bulk of the result; the total keeps the count.
SKIPPED_LIMIT = 20


def result_size(result: dict[str, Any]) -> int:
    """Measure a result as the length of its indent=2 JSON text.

    ``json.dumps`` escapes non-ASCII and control characters, so this is never
    shorter than the text FastMCP sends (``pydantic_core.to_json``).

    Args:
        result: JSON-serialisable result dict.

    Returns:
        Number of characters of ``json.dumps(result, indent=2)``.
    """
    return len(json.dumps(result, indent=2))


def fit_prefix(result: dict[str, Any], key: str, limit: int) -> bool:
    """Shorten ``result[key]`` to its longest prefix that keeps result within limit.

    The result only grows as entries are added, so a binary search over the
    prefix length finds the first entries in order up to the first that does
    not fit.

    Args:
        result: Result dict, modified in place.
        key: Key of the list to shorten.
        limit: Maximum ``result_size`` of the whole result.

    Returns:
        True if entries were dropped.
    """
    items = result[key]
    if result_size(result) <= limit:
        return False
    lo, hi = 0, len(items)  # invariant: items[:lo] fits
    while lo < hi:
        mid = (lo + hi + 1) // 2
        result[key] = items[:mid]
        if result_size(result) <= limit:
            lo = mid
        else:
            hi = mid - 1
    result[key] = items[:lo]
    return True


def folder_counts(counts: dict[str, int]) -> list[dict[str, Any]]:
    """Group counts by folder one level below the common parent of the paths.

    Paths directly in the common parent are not grouped. Ties keep the order
    in which the folders first appear.

    Args:
        counts: Count per forward-slash path, in file order.

    Returns:
        Up to ``TOP_FOLDERS`` entries ``{"folder": "dir/", "count": n}``,
        largest count first; ``[]`` when all paths share one folder.
    """
    dirs = [path.split("/")[:-1] for path in counts]
    parent: list[str] = dirs[0] if dirs else []
    for parts in dirs[1:]:
        common = 0
        while (
            common < len(parent)
            and common < len(parts)
            and parent[common] == parts[common]
        ):
            common += 1
        parent = parent[:common]

    depth = len(parent) + 1
    acc: Counter[str] = Counter()
    for path, count in counts.items():
        parts = path.split("/")
        if len(parts) > depth:
            acc["/".join(parts[:depth]) + "/"] += count

    ranked = sorted(acc.items(), key=lambda item: -item[1])
    return [{"folder": f, "count": c} for f, c in ranked[:TOP_FOLDERS]]


def top_files(counts: dict[str, int]) -> list[dict[str, Any]]:
    """List the files with the most matches.

    Args:
        counts: Matches per path, in file order.

    Returns:
        Up to ``TOP_FILES`` entries ``{"file": path, "count": n}``, largest
        count first; ties keep file order.
    """
    ranked = sorted(counts.items(), key=lambda item: -item[1])
    return [{"file": f, "count": c} for f, c in ranked[:TOP_FILES]]


def build_hints(
    *,
    output: SearchOutput,
    context_lines: int,
    cut_by: CutBy,
    max_results: int,
    max_result_lines: int,
    needed_chars: int,
    glob: str | None,
    folder: str | None,
) -> list[str]:
    """Build the narrowing hints of a truncated content search, in fixed order.

    Each hint is pasteable; the one naming a limit starts with the parameter
    name so it can be removed by prefix. With ``output="files"`` the hints
    about the files mode and ``context_lines`` do not apply.

    Args:
        output: What the search returns, matches or file paths.
        context_lines: Context lines the search used.
        cut_by: The limit that cut the returned matches first.
        max_results: ``max_results`` the search used.
        max_result_lines: ``max_result_lines`` the search used.
        needed_chars: Character budget the cut match would have needed, at
            a ``max_result_lines`` cut.
        glob: Glob limiting the search to ``folder``, or ``None``.
        folder: Folder ``glob`` limits the search to, or ``None``.

    Returns:
        Hint strings; ``[FALLBACK_HINT]`` when no other hint applies.
    """
    hints: list[str] = []
    if output == "matches":
        hints.append('output="files" returns only the matching file paths')
        if context_lines > 0:
            hints.append(f"context_lines=0 shortens each match (now {context_lines})")
    if glob is not None and folder is not None:
        hints.append(f'glob="{glob}" limits the search to {folder}')
    if cut_by == "max_results":
        hints.append(
            f"max_results={2 * max_results} returns more results (now {max_results})"
        )
    elif cut_by == "max_result_lines" and max_result_lines < MAX_USEFUL_RESULT_LINES:
        # Doubling alone may still not fit a long first match; beyond the
        # cap the size limit cuts first, so a larger value returns nothing more.
        suggested = min(
            MAX_USEFUL_RESULT_LINES,
            max(2 * max_result_lines, math.ceil(needed_chars / CHARS_PER_LINE)),
        )
        hints.append(
            f"max_result_lines={suggested} returns more match text "
            f"(now {max_result_lines})"
        )
    return hints or [FALLBACK_HINT]


def drop_limit_hints(hints: list[str]) -> list[str]:
    """Remove the hints that name max_results / max_result_lines as liftable.

    Once fitting has dropped matches, raising those parameters cannot return
    more, so suggesting it would mislead.

    Args:
        hints: Hint strings, in order.

    Returns:
        The hints not starting with ``max_results=`` or ``max_result_lines=``;
        ``[FALLBACK_HINT]`` if none remain.
    """
    kept = [h for h in hints if not h.startswith(_LIMIT_HINT_PREFIXES)]
    return kept or [FALLBACK_HINT]


def summarize(
    counts: dict[str, int],
    *,
    output: SearchOutput,
    context_lines: int,
    cut_by: CutBy,
    max_results: int,
    max_result_lines: int,
    needed_chars: int,
    glob_for: Callable[[str], str | None],
) -> dict[str, Any]:
    """Build the summary keys of a truncated content search.

    Args:
        counts: Count per path, in file order; files with no match absent.
            The folder counts sum these, so pass 1 per file to count files.
        output: What the search returns, matches or file paths.
        context_lines: Context lines the search used.
        cut_by: The limit that cut the returned matches first.
        max_results: ``max_results`` the search used.
        max_result_lines: ``max_result_lines`` the search used.
        needed_chars: Character budget the cut match would have needed, at
            a ``max_result_lines`` cut.
        glob_for: Returns a glob limiting the search to the given folder, or
            ``None`` if no exact one exists. Called for the largest folder.

    Returns:
        ``total_files``, ``matched_files``, ``folders`` and ``hints``; the
        lists are shortened so the dict stays within ``SUMMARY_CHAR_LIMIT``.
        With ``output="files"`` only ``folders`` and ``hints``: the files
        result lists the paths and carries ``total_files`` itself.
    """
    folders = folder_counts(counts)
    folder = folders[0]["folder"] if folders else None
    glob = glob_for(folder) if folder is not None else None
    summary: dict[str, Any] = {}
    if output == "matches":
        summary["total_files"] = len(counts)
        summary["matched_files"] = top_files(counts)
    summary |= {
        "folders": folders,
        "hints": build_hints(
            output=output,
            context_lines=context_lines,
            cut_by=cut_by,
            max_results=max_results,
            max_result_lines=max_result_lines,
            needed_chars=needed_chars,
            glob=glob,
            folder=folder,
        ),
    }
    if "matched_files" in summary:
        fit_prefix(summary, "matched_files", SUMMARY_CHAR_LIMIT)
    fit_prefix(summary, "folders", SUMMARY_CHAR_LIMIT)
    return summary


def cap_skipped(skipped: list[str]) -> dict[str, Any]:
    """Return the skipped-files keys: first SKIPPED_LIMIT paths plus the total.

    Args:
        skipped: Paths that could not be read, in file order.

    Returns:
        ``{"skipped_files": [...], "total_skipped_files": n}`` with at most
        ``SKIPPED_LIMIT`` paths, or ``{}`` when ``skipped`` is empty.
    """
    if not skipped:
        return {}
    return {
        "skipped_files": skipped[:SKIPPED_LIMIT],
        "total_skipped_files": len(skipped),
    }
