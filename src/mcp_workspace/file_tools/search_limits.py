"""Size limits and summary for search results."""

import json
from collections import Counter
from typing import Any

# Largest search result, in characters of its indent=2 JSON text. Keeps a
# single tool reply within what a client reads in one go.
RESULT_CHAR_LIMIT = 30_000

# Folders listed in the ``folders`` summary of a truncated result.
TOP_FOLDERS = 10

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
