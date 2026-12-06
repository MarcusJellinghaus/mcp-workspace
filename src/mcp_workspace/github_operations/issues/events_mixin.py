"""Events mixin for IssueManager.

This module provides the EventsMixin class containing event-related operations
for GitHub issues.
"""

from __future__ import annotations

import logging
from collections.abc import Collection

from github import Consts
from github.GithubException import GithubException
from github.Issue import Issue
from github.IssueEvent import IssueEvent
from github.PaginatedList import PaginatedList
from mcp_coder_utils.log_utils import log_function_call

from ..base_manager import BaseGitHubManager
from .base import validate_issue_number
from .types import EventData, IssueEventType

logger = logging.getLogger(__name__)

__all__ = ["EventsMixin"]


def _list_issue_events(
    manager: BaseGitHubManager, issue: Issue
) -> PaginatedList[IssueEvent]:
    """List an issue's events, 100 per page.

    Same endpoint and preview header as ``Issue.get_events``, but 100 events
    per page instead of PyGithub's default 30, so long timelines cost fewer
    requests.

    Args:
        manager: Manager providing the GitHub client's requester
        issue: Issue whose events are listed

    Returns:
        Lazy paginated events in API order (oldest first).
    """
    return PaginatedList(
        IssueEvent,
        manager._github_client.requester,
        f"{issue.url}/events",
        {"per_page": 100},
        headers={"Accept": Consts.mediaTypeLockReasonPreview},
    )


class EventsMixin:
    """Mixin providing issue event operations.

    This mixin is designed to be used with BaseGitHubManager.
    """

    @log_function_call
    def get_issue_events(
        self: BaseGitHubManager,
        issue_number: int,
        event_type: IssueEventType | None = None,
        event_types: Collection[IssueEventType] | None = None,
    ) -> list[EventData]:
        """Get timeline events for an issue.

        Args:
            issue_number: Issue number to get events for
            event_type: Optional event type to filter by (e.g., IssueEventType.LABELED)
            event_types: Optional event types to filter by, for several types in
                one call. Mutually exclusive with event_type. If neither is
                given, all event types are returned.

        Returns:
            List of EventData dicts with event information, in API order
            (oldest first).

        Raises:
            ValueError: If both event_type and event_types are given, or
                event_types is empty.
            RuntimeError: If event_types is given and the repository is not
                accessible. The event_type / all-events path returns [] then.
            GithubException: For authentication, permission, or API errors
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.

        Example:
            >>> # Get all events
            >>> events = manager.get_issue_events(123)
            >>> # Get only labeled events
            >>> labeled = manager.get_issue_events(123, IssueEventType.LABELED)
            >>> # Get a label timeline with closes and reopens
            >>> timeline = manager.get_issue_events(
            ...     123,
            ...     event_types=[
            ...         IssueEventType.LABELED,
            ...         IssueEventType.UNLABELED,
            ...         IssueEventType.CLOSED,
            ...         IssueEventType.REOPENED,
            ...     ],
            ... )
        """  # noqa: DOC502  # IssueIdentityMismatchError comes from _get_issue_checked
        validate_issue_number(issue_number)
        if event_type is not None and event_types is not None:
            raise ValueError("Pass event_type or event_types, not both")
        if event_types is not None and not event_types:
            raise ValueError("event_types must not be empty")

        wanted: set[str] | None = None
        if event_type is not None:
            wanted = {event_type.value}
        elif event_types is not None:
            wanted = {t.value for t in event_types}

        repo = self._get_repository()
        if repo is None:
            logger.error("Failed to get repository")
            if event_types is not None:
                raise RuntimeError(
                    self._last_repository_error or "Repository not accessible"
                )
            return []

        try:
            github_issue = self._get_issue_checked(repo, issue_number)
        except GithubException as e:
            logger.error(f"Failed to get issue #{issue_number}: {e}")
            raise

        events: list[EventData] = []
        try:
            for event in _list_issue_events(self, github_issue):
                if wanted is not None and event.event not in wanted:
                    continue

                # Extract label name for labeled/unlabeled events
                label_name = None
                if event.event in ["labeled", "unlabeled"] and hasattr(event, "label"):
                    label_name = event.label.name if event.label else None

                actor_username = None
                if hasattr(event, "actor") and event.actor:
                    actor_username = event.actor.login

                created_at = event.created_at.isoformat() if event.created_at else ""

                events.append(
                    EventData(
                        event=event.event,
                        label=label_name,
                        created_at=created_at,
                        actor=actor_username,
                    )
                )
        except GithubException as e:
            logger.error(f"Failed to get events for issue #{issue_number}: {e}")
            raise

        return events
