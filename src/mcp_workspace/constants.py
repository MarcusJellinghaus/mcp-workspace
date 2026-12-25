"""Shared constants for mcp_workspace."""

DUPLICATE_PROTECTION_SECONDS: int = 60

# A cached blocked issue the is:blocked search still lists is re-read after this age.
BLOCKED_REREAD_MAX_AGE_MINUTES: int = 15

# Fixed margin re-scanned on each incremental issue-cache refresh to absorb
# GitHub's eventually-consistent `since`-index lag (a write can be briefly
# absent from a `since`-filtered list just after it happens).
SINCE_OVERLAP_MINUTES: int = 5
