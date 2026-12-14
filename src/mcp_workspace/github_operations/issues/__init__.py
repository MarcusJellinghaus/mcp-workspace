"""Issues package for GitHub issue operations.

This package provides:
- IssueManager: Main class for issue CRUD operations
- IssueBranchManager: Branch-issue linking via GraphQL
- Type definitions: IssueData, IssueRefData, CommentData, EventData, IssueEventType
- Cache functions: get_all_cached_issues, refresh_issue_in_cache,
  update_issue_labels_in_cache
- Issue PRs lookup: query_issue_prs, IssuePR, IssuePRs
- Utilities: generate_branch_name_from_issue, BranchCreationResult, CacheData
"""

# Cache functions and types
from ._cache_io import (
    CacheData,
    _get_cache_file_path,
    _load_cache_file,
    _save_cache_file,
    get_issue_cache_last_checked,
)

# Base utilities
from .base import MalformedBaseBranchError, parse_base_branch

# Body trust
from .body_trust import BodyTrust, BodyTrustResult

# Branch manager and utilities
from .branch_manager import BranchLookup, BranchLookupError, IssueBranchManager
from .branch_naming import BranchCreationResult, generate_branch_name_from_issue
from .cache import _log_stale_cache_entries, get_all_cached_issues
from .cache_labels import update_issue_labels_in_cache
from .cache_links import refresh_issue_in_cache

# Issue PRs lookup
from .issue_prs import IssuePR, IssuePRs, query_issue_prs
from .linked_branches_mixin import ClosingPRRef

# Main managers
from .manager import IssueManager

# Types (Note: LabelData not included - use labels_manager instead)
from .types import (
    CommentData,
    EventData,
    IssueData,
    IssueEventType,
    IssueRefData,
    create_empty_issue_data,
)

__all__ = [
    # Types (LabelData excluded - use labels_manager)
    "IssueEventType",
    "IssueData",
    "IssueRefData",
    "CommentData",
    "EventData",
    "create_empty_issue_data",
    # Main manager
    "IssueManager",
    # Body trust
    "BodyTrust",
    "BodyTrustResult",
    # Branch manager
    "IssueBranchManager",
    "BranchLookup",
    "BranchLookupError",
    "BranchCreationResult",
    "generate_branch_name_from_issue",
    "ClosingPRRef",
    # Issue PRs lookup
    "IssuePR",
    "IssuePRs",
    "query_issue_prs",
    # Cache
    "CacheData",
    "get_all_cached_issues",
    "get_issue_cache_last_checked",
    "refresh_issue_in_cache",
    "update_issue_labels_in_cache",
    # Utility functions (exported for testing)
    "parse_base_branch",
    "MalformedBaseBranchError",
    # Private cache functions (exported for testing)
    "_get_cache_file_path",
    "_load_cache_file",
    "_log_stale_cache_entries",
    "_save_cache_file",
]
