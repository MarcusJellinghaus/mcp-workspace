"""Shared builders and runners for the cache's sub-issue link tests."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock, patch

from mcp_workspace.github_operations.issues import CacheData, IssueData
from mcp_workspace.github_operations.issues._cache_io import _save_cache_file
from mcp_workspace.github_operations.issues.cache import (
    CACHE_SCHEMA_VERSION,
    get_all_cached_issues,
)
from mcp_workspace.github_operations.issues.types import (
    DependencyRef,
    IssueParentData,
)
from mcp_workspace.utils.repo_identifier import RepoIdentifier

_REPO = RepoIdentifier.from_full_name("owner/repo")
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_LATER = datetime(2025, 12, 31, 12, 5, 0, tzinfo=UTC)
_NOW_STR = "2025-12-31T12:00:00+00:00"
_OLD_STAMP = "2025-12-31T11:00:00+00:00"
_STALE_STAMP = "2025-12-29T11:00:00+00:00"
_UPDATED_AT = "2025-12-31T09:00:00Z"
_RECENT = "2025-12-31T11:30:00Z"


def _parent(number: int, repo: str = "owner/repo") -> IssueParentData:
    return IssueParentData(repo=repo, number=number)


def _ref(number: int, state: str = "open", repo: str = "owner/repo") -> DependencyRef:
    return DependencyRef(repo, number, state)


def _ref_data(
    number: int, state: str = "open", repo: str = "owner/repo"
) -> dict[str, Any]:
    return {"repo_full_name": repo, "number": number, "state": state}


def _issue(  # pylint: disable=too-many-arguments
    number: int,
    *,
    state: str = "open",
    updated_at: str = _UPDATED_AT,
    sub_total: int | None = None,
    sub_completed: int | None = None,
    parent: IssueParentData | None = None,
    blocked_open: int | None = 0,
    blocked_total: int | None = 0,
    **links: Any,
) -> IssueData:
    """Build an IssueData with sub-issue counts, parent and optional links."""
    issue: dict[str, Any] = {
        "number": number,
        "state": state,
        "labels": [],
        "updated_at": updated_at,
        "url": f"https://github.com/owner/repo/issues/{number}",
        "title": f"Issue {number}",
        "body": "",
        "assignees": [],
        "user": "testuser",
        "created_at": "2025-12-31T08:00:00Z",
        "locked": False,
        "author_association": "OWNER",
        "blocked_by_open": blocked_open,
        "blocked_by_total": blocked_total,
        "blocking_total": 0,
        "sub_issues_total": sub_total,
        "sub_issues_completed": sub_completed,
        "parent": parent,
        **links,
    }
    return cast(IssueData, issue)


def _sub_listed(
    total: int, completed: int, refs: list[dict[str, Any]]
) -> dict[str, Any]:
    """Link fields of a parent listed at the given sub-issue counts."""
    return {
        "sub_issues": refs,
        "sub_issues_listed": {"total": total, "completed": completed},
    }


def _listed_parent(
    number: int, refs: list[dict[str, Any]] | None = None, **fields: Any
) -> IssueData:
    """A parent with payload counts {1, 0}, listed at those counts."""
    return _issue(
        number, sub_total=1, sub_completed=0, **_sub_listed(1, 0, refs or []), **fields
    )


def _seed(
    issues: dict[str, IssueData],
    *,
    last_checked: str = "2025-12-31T11:58:00+00:00",
    cached_at: dict[str, str] | None = None,
) -> CacheData:
    """Cache seed that stays on the incremental path under ``_NOW``."""
    stamps = dict.fromkeys(issues, _OLD_STAMP)
    stamps.update(cached_at or {})
    return {
        "last_checked": last_checked,
        "last_full_refresh": "2025-12-31T10:00:00+00:00",
        "updates_covered_through": "2025-12-31T11:00:00+00:00",
        "cached_at": stamps,
        "version": CACHE_SCHEMA_VERSION,
        "issues": issues,
    }


def _run(
    cache_file: Path,
    manager: Mock,
    seed: CacheData | None,
    *,
    now: datetime = _NOW,
    force_refresh: bool = False,
    additional_issues: list[int] | None = None,
) -> tuple[list[IssueData], dict[str, Any]]:
    """Save the seed (None: reuse the file), run a poll at ``now``.

    Returns:
        The returned issues and the saved JSON.
    """
    if seed is not None:
        _save_cache_file(cache_file, seed)
    with (
        patch(
            "mcp_workspace.github_operations.issues.cache._get_cache_file_path",
            return_value=cache_file,
        ),
        patch(
            "mcp_workspace.github_operations.issues.cache.now_utc",
            return_value=now,
        ),
    ):
        result = get_all_cached_issues(
            _REPO,
            manager,
            force_refresh=force_refresh,
            additional_issues=additional_issues,
        )
    with cache_file.open("r") as f:
        saved: dict[str, Any] = json.load(f)
    return result, saved


def _reads(manager: Mock, *issues: IssueData) -> None:
    """Make both issue reads return the given issues by number."""
    by_number = {issue["number"]: issue for issue in issues}
    manager.find_issue.side_effect = lambda n: by_number[n]
    manager.get_issue.side_effect = lambda n: by_number[n]


def _sub_refs_by_number(manager: Mock, refs: dict[int, list[DependencyRef]]) -> None:
    """Make ``list_sub_issue_refs`` return the given refs per parent number."""
    manager.list_sub_issue_refs.side_effect = lambda _repo, n: refs[n]


def _listed_parents(manager: Mock) -> list[int]:
    return sorted(c.args[1] for c in manager.list_sub_issue_refs.call_args_list)
