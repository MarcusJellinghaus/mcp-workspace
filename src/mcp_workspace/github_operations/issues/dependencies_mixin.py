"""Dependencies mixin for IssueManager.

This module provides the DependenciesMixin class containing native GitHub
"blocked by" link writes (add, remove), also across repositories.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, NamedTuple, cast

from github.GithubException import GithubException
from github.Issue import Issue
from github.IssueDependenciesSummary import IssueDependenciesSummary
from github.Repository import Repository
from mcp_coder_utils.log_utils import log_function_call

from .._diagnostics import format_rate_limit_error
from ..base_manager import BaseGitHubManager, repo_full_name_from_api_url
from .base import validate_issue_number
from .sub_issues_mixin import _fetch_issue
from .types import DependencyRef

if TYPE_CHECKING:
    from .manager import IssueManager

logger = logging.getLogger(__name__)

__all__ = ["BlockedByLink", "DependenciesMixin"]


class BlockedByLink(NamedTuple):
    """Outcome of a successful blocked-by link or unlink."""

    url: str
    """The blocked issue's URL."""
    repo_full_name: str
    """The blocked issue's repo, "owner/repo"."""
    blocker: DependencyRef
    """The blocker as fetched: its repo, number and state."""
    open_blockers: int | None
    """The blocked issue's open-blocker count after the write, or None when unknown."""


def _github_message(exc: GithubException) -> str:
    """Return GitHub's error message with its per-field details.

    Args:
        exc: The failed request's exception

    Returns:
        ``"<message>: <e1>; <e2>"``, ``"<message>"`` without details, or
        ``str(exc)`` when the payload carries no message
    """
    data = exc.data
    message = data.get("message") if isinstance(data, dict) else None
    if not isinstance(message, str) or not message:
        return str(exc)
    errors = data.get("errors") if isinstance(data, dict) else None
    details = (
        [
            entry["message"]
            for entry in errors
            if isinstance(entry, dict) and isinstance(entry.get("message"), str)
        ]
        if isinstance(errors, list)
        else []
    )
    return f"{message}: {'; '.join(details)}" if details else message


def _fetch_labelled(
    manager: BaseGitHubManager, repo: Repository, number: int, label: str
) -> Issue:
    """Fetch an issue, naming the side it belongs to in every error.

    Args:
        manager: Manager used to fetch the issue
        repo: Repository to fetch from
        number: Issue number
        label: Name of the side in error texts, e.g. "issue #5"

    Returns:
        The fetched issue

    Raises:
        ValueError: If the issue is missing, unreadable, a pull request or
            transferred, or the fetch failed for another non-rate-limit reason.
        GithubException: If the fetch hit a rate limit (re-raised unchanged).
    """
    try:
        return _fetch_issue(manager, repo, number)
    except GithubException as exc:
        if format_rate_limit_error(exc) is not None:
            raise
        if exc.status == 404:
            raise ValueError(f"{label} not found or not readable") from exc
        raise ValueError(f"{label}: {_github_message(exc)}") from exc
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc


# No @_handle_github_errors here, as in SubIssuesMixin: it would swallow the
# 404/422 text the tools must surface.
class DependenciesMixin:
    """Mixin providing native "blocked by" link writes.

    This mixin is designed to be used with IssueManager.
    """

    @log_function_call
    def write_blocked_by(
        self: IssueManager,
        number: int,
        blocker_manager: IssueManager,
        blocker_number: int,
        remove: bool,
    ) -> BlockedByLink | None:
        """Add or remove a "blocked by" link from one issue to its blocker.

        Args:
            number: Number of the issue that is (or stops being) blocked
            blocker_manager: Manager of the blocker's repo; ``self`` for a
                blocker in the same repo
            blocker_number: Number of the blocking issue
            remove: Remove the link when True, add it when False

        Returns:
            The blocked issue's URL and repo, the fetched blocker, and the
            open-blocker count after the write; None when the blocked issue's
            repository is unavailable

        Raises:
            ValueError: With the final error text, for invalid numbers, an
                unreadable blocker repo, a fetch or write failure, or a link
                that already exists (add) or does not exist (remove).
            GithubException: If a fetch or the write hit a rate limit.
        """  # noqa: DOC502  # rate limits re-raised by _fetch_labelled
        # Local import: formatters imports the issues package.
        # pylint: disable-next=import-outside-toplevel
        from ..formatters import format_dependency_ref

        validate_issue_number(number)
        validate_issue_number(blocker_number)

        repo = self._get_repository()
        if repo is None:
            logger.error("Failed to get repository")
            return None
        b_repo = (
            repo if blocker_manager is self else blocker_manager._get_repository()  # pylint: disable=protected-access
        )
        if b_repo is None:
            raise ValueError(
                f"blocker repo {blocker_manager.repo_identifier.full_name} "
                "not found or not readable"
            )

        blocked = _fetch_labelled(self, repo, number, f"issue #{number}")
        # The blocker is fetched for its internal id, which PyGithub sends
        # instead of the number, and for the state shown in the reply.
        blocker = _fetch_labelled(
            blocker_manager,
            b_repo,
            blocker_number,
            f"blocker {b_repo.full_name}#{blocker_number}",
        )
        ref = DependencyRef(
            repo_full_name_from_api_url(blocker.repository_url),
            blocker.number,
            blocker.state,
        )

        try:
            current = self.list_dependencies(repo.full_name, number, "blocked_by")
        except GithubException as exc:
            if format_rate_limit_error(exc) is not None:
                raise
            raise ValueError(f"issue #{number}: {_github_message(exc)}") from exc
        linked = any(
            existing.repo_full_name.casefold() == ref.repo_full_name.casefold()
            and existing.number == ref.number
            for existing in current
        )
        ref_text = format_dependency_ref(ref, repo.full_name)
        if linked and not remove:
            raise ValueError(f"#{number} is already blocked by {ref_text}")
        if not linked and remove:
            raise ValueError(f"#{number} is not blocked by {ref_text}")

        try:
            if remove:
                blocked.remove_blocked_by(blocker)
            else:
                blocked.add_blocked_by(blocker)
        except GithubException as exc:
            if format_rate_limit_error(exc) is not None:
                raise
            raise ValueError(_github_message(exc)) from exc

        # PyGithub updates the attributes from the write response, so this is
        # the post-write summary. GitHub may send null despite the annotation.
        summary = cast(
            IssueDependenciesSummary | None, blocked.issue_dependencies_summary
        )
        return BlockedByLink(
            blocked.html_url,
            repo.full_name,
            ref,
            None if summary is None else summary.blocked_by,
        )
