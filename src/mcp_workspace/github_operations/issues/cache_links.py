"""Link fields of cached issues: blocked-by lists and sub-issue lists.

An issue read from the API carries only the payload counts, never the
``blocked_by`` / ``sub_issues`` lists or the counts they were listed at.
``carry_over_links`` keeps those fields when a cache writer replaces an entry.

This module must never import ``cache`` or ``cache_dependencies``: both
import it.
"""

from collections.abc import Mapping
from typing import cast

from .types import IssueData

# Cached-only fields an API read never returns; every entry writer keeps them.
LINK_FIELDS: tuple[str, ...] = (
    "blocked_by",
    "sub_issues",
    "blocked_by_listed",
    "sub_issues_listed",
)


def carry_over_links(new: IssueData, previous: IssueData | None) -> IssueData:
    """Return new with the previous entry's link fields; never mutates either.

    A field ``new`` already holds keeps its own value.

    Args:
        new: The entry about to be written
        previous: The cached entry it replaces, or None

    Returns:
        ``new`` itself when there is nothing to carry, else a new dict.
    """
    if not previous:
        return new
    prev: Mapping[str, object] = previous
    current: Mapping[str, object] = new
    carried = {
        field: prev[field]
        for field in LINK_FIELDS
        if field in prev and field not in current
    }
    if not carried:
        return new
    return cast(IssueData, {**current, **carried})
