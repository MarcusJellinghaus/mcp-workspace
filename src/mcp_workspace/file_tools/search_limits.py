"""Size limits and summary for search results."""

from typing import Any

# A run over a tree of unreadable files (permissions, broken links) must not
# turn the skipped list into the bulk of the result; the total keeps the count.
SKIPPED_LIMIT = 20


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
