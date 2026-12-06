"""Type definitions for GitHub issue operations.

This module contains TypedDict and Enum definitions used across the issues subpackage.
"""

from enum import StrEnum
from typing import (
    TYPE_CHECKING,
    Literal,
    NamedTuple,
    NotRequired,
    TypedDict,
)

from ..trust import normalize_author_association

if TYPE_CHECKING:
    from github.Issue import Issue


class IssueEventType(StrEnum):
    """Enum for GitHub issue event types."""

    # Label events
    LABELED = "labeled"
    UNLABELED = "unlabeled"

    # State events
    CLOSED = "closed"
    REOPENED = "reopened"

    # Assignment events
    ASSIGNED = "assigned"
    UNASSIGNED = "unassigned"

    # Milestone events
    MILESTONED = "milestoned"
    DEMILESTONED = "demilestoned"

    # Reference events
    REFERENCED = "referenced"
    CROSS_REFERENCED = "cross-referenced"

    # Interaction events
    COMMENTED = "commented"
    MENTIONED = "mentioned"
    SUBSCRIBED = "subscribed"
    UNSUBSCRIBED = "unsubscribed"

    # Title/Lock events
    RENAMED = "renamed"
    LOCKED = "locked"
    UNLOCKED = "unlocked"

    # PR-specific events (included for completeness)
    REVIEW_REQUESTED = "review_requested"
    REVIEW_REQUEST_REMOVED = "review_request_removed"
    CONVERTED_TO_DRAFT = "converted_to_draft"
    READY_FOR_REVIEW = "ready_for_review"


class IssueRefData(TypedDict):
    """One linked issue as stored in the cache: repo, number and state."""

    repo_full_name: str
    number: int
    state: str


class IssueParentData(TypedDict):
    """An issue's parent: its ``"owner/repo"`` and number."""

    repo: str
    number: int


class IssueData(TypedDict):
    """TypedDict for issue data structure.

    Represents a GitHub issue with all relevant fields returned from the GitHub API.
    An absent link field and ``None`` both mean "not fetched".
    """

    number: int
    title: str
    body: str
    state: str
    labels: list[str]
    assignees: list[str]
    user: str | None
    created_at: str | None
    updated_at: str | None
    url: str
    locked: bool
    author_association: str | None
    base_branch: NotRequired[str | None]
    base_branch_error: NotRequired[str | None]
    blocked_by_open: NotRequired[int | None]
    blocked_by_total: NotRequired[int | None]
    blocking_total: NotRequired[int | None]
    # Raw ``sub_issues_summary`` counts; they lag, so only a re-list trigger
    sub_issues_total: NotRequired[int | None]
    sub_issues_completed: NotRequired[int | None]
    # Parsed from the raw ``parent_issue_url``
    parent: NotRequired[IssueParentData | None]
    # Listed refs; set by the cache, never by ``issue_to_data``
    blocked_by: NotRequired[list[IssueRefData] | None]
    sub_issues: NotRequired[list[IssueRefData] | None]
    # Payload counts at listing time: {"open", "total"} / {"total", "completed"}
    blocked_by_listed: NotRequired[dict[str, int | None]]
    sub_issues_listed: NotRequired[dict[str, int | None]]
    # A child-triggered re-list of this parent failed or was skipped; the next
    # poll lists it
    sub_issues_relist_pending: NotRequired[bool]


# Cached-only fields an API read never returns; every entry writer keeps them.
LINK_FIELDS: tuple[str, ...] = (
    "blocked_by",
    "sub_issues",
    "blocked_by_listed",
    "sub_issues_listed",
    "sub_issues_relist_pending",
)


DependencyKind = Literal["blocked_by", "blocking"]


class DependencySummary(NamedTuple):
    """Native issue-dependency counts; ``None`` means unknown."""

    blocked_by_open: int | None
    blocked_by_total: int | None
    blocking_total: int | None


class DependencyRef(NamedTuple):
    """One dependency link: the linked issue's repo, number and state."""

    repo_full_name: str
    number: int
    state: str


class SubIssuesPayloadCounts(NamedTuple):
    """Sub-issue counts from the raw payload; ``None`` means unknown."""

    total: int | None
    completed: int | None


def _count(summary: dict[str, object], key: str) -> int | None:
    value = summary.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _raw_payload(issue: object) -> dict[str, object] | None:
    """Return the issue's raw REST payload, or None when it is not a dict."""
    raw_data = getattr(issue, "_rawData", None)  # pylint: disable=protected-access
    return raw_data if isinstance(raw_data, dict) else None


def dependency_summary(issue: "Issue") -> DependencySummary:
    """Read the dependency counts from the issue's raw REST payload.

    Reads ``_rawData`` instead of the ``issue_dependencies_summary``
    attribute, which would trigger a lazy GET when the key is absent.

    Args:
        issue: PyGithub Issue (or any object with a ``_rawData`` dict)

    Returns:
        DependencySummary; each count is ``None`` when missing or not an int
    """
    raw_data = _raw_payload(issue)
    summary = (
        raw_data.get("issue_dependencies_summary") if raw_data is not None else None
    )
    if not isinstance(summary, dict):
        return DependencySummary(None, None, None)
    return DependencySummary(
        _count(summary, "blocked_by"),
        _count(summary, "total_blocked_by"),
        _count(summary, "total_blocking"),
    )


def sub_issues_payload_counts(issue: "Issue") -> SubIssuesPayloadCounts:
    """Read the sub-issue counts from the issue's raw REST payload.

    Unlike ``sub_issues_mixin.sub_issue_total``, which reads the PyGithub
    ``sub_issues_summary`` attribute and can trigger a lazy GET when the key
    is absent, this reads ``_rawData`` only and never makes a request.

    Args:
        issue: PyGithub Issue (or any object with a ``_rawData`` dict)

    Returns:
        SubIssuesPayloadCounts; each count is ``None`` when missing or not an int
    """
    raw_data = _raw_payload(issue)
    summary = raw_data.get("sub_issues_summary") if raw_data is not None else None
    if not isinstance(summary, dict):
        return SubIssuesPayloadCounts(None, None)
    return SubIssuesPayloadCounts(
        _count(summary, "total"), _count(summary, "completed")
    )


def parent_from_issue_api_url(url: object) -> IssueParentData | None:
    """Parse an issue API URL (``.../repos/{owner}/{repo}/issues/{n}``).

    Works for github.com and GitHub Enterprise (``.../api/v3/repos/...``).

    Args:
        url: The raw ``parent_issue_url`` value

    Returns:
        ``{"repo": "owner/repo", "number": n}``, or None when ``url`` is not
        a string ending in ``{owner}/{repo}/issues/{positive int}``
    """
    if not isinstance(url, str):
        return None
    parts = url.rstrip("/").split("/")
    last = parts[-1]
    # isascii: str.isdigit() also accepts e.g. "²", which int() rejects
    if (
        len(parts) < 4
        or parts[-2] != "issues"
        or not (last.isascii() and last.isdigit())
    ):
        return None
    number = int(last)
    if number <= 0:
        return None
    return IssueParentData(repo=f"{parts[-4]}/{parts[-3]}", number=number)


class BranchLookup(NamedTuple):
    """Outcome of resolving an issue's branch."""

    status: Literal["found", "not_found", "ambiguous"]
    branch: str | None = None  # set only when status == "found"


class CommentData(TypedDict):
    """TypedDict for issue comment data structure.

    Represents a comment on a GitHub issue with all relevant fields.
    """

    id: int
    body: str
    user: str | None
    created_at: str | None
    updated_at: str | None
    url: str
    author_association: str | None


class EventData(TypedDict):
    """TypedDict for issue event data structure."""

    event: str  # Event type (e.g., "labeled", "unlabeled")
    label: str | None  # Label name (for label events)
    created_at: str  # ISO format timestamp
    actor: str | None  # GitHub username who performed action


def create_empty_issue_data() -> IssueData:
    """Create an empty IssueData structure for error cases.

    Returns:
        IssueData with default/empty values for all fields.
    """
    return IssueData(
        number=0,
        title="",
        body="",
        state="",
        labels=[],
        assignees=[],
        user=None,
        created_at=None,
        updated_at=None,
        url="",
        locked=False,
        author_association=None,
    )


def issue_to_data(github_issue: "Issue") -> IssueData:
    """Convert a PyGithub Issue into IssueData.

    Does not populate ``base_branch`` / ``base_branch_error`` — callers that
    need them parse the body themselves. Always sets the three dependency
    counts, ``sub_issues_total`` / ``sub_issues_completed`` and ``parent``
    from the raw payload (``None`` when the payload lacks them). Never sets
    the ``blocked_by`` / ``sub_issues`` lists or their ``*_listed`` counts:
    those belong to the cache.

    Args:
        github_issue: PyGithub Issue to convert

    Returns:
        IssueData with the issue's current fields
    """
    deps = dependency_summary(github_issue)
    sub_counts = sub_issues_payload_counts(github_issue)
    raw_data = _raw_payload(github_issue)
    parent = (
        parent_from_issue_api_url(raw_data.get("parent_issue_url"))
        if raw_data is not None
        else None
    )
    return IssueData(
        number=github_issue.number,
        title=github_issue.title,
        body=github_issue.body or "",
        state=github_issue.state,
        labels=[label.name for label in github_issue.labels],
        assignees=[assignee.login for assignee in github_issue.assignees],
        user=github_issue.user.login if github_issue.user else None,
        created_at=(
            github_issue.created_at.isoformat() if github_issue.created_at else None
        ),
        updated_at=(
            github_issue.updated_at.isoformat() if github_issue.updated_at else None
        ),
        url=github_issue.html_url,
        locked=github_issue.locked,
        author_association=normalize_author_association(
            github_issue.author_association
        ),
        blocked_by_open=deps.blocked_by_open,
        blocked_by_total=deps.blocked_by_total,
        blocking_total=deps.blocking_total,
        sub_issues_total=sub_counts.total,
        sub_issues_completed=sub_counts.completed,
        parent=parent,
    )


__all__ = [
    "IssueEventType",
    "IssueData",
    "IssueRefData",
    "IssueParentData",
    "LINK_FIELDS",
    "CommentData",
    "EventData",
    "DependencyKind",
    "DependencySummary",
    "DependencyRef",
    "SubIssuesPayloadCounts",
    "dependency_summary",
    "sub_issues_payload_counts",
    "parent_from_issue_api_url",
    "create_empty_issue_data",
    "issue_to_data",
]
