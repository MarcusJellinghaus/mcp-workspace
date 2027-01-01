"""Issue Manager for GitHub API operations.

This module provides the IssueManager class that composes all mixin classes
for managing GitHub issues through the PyGithub library.
"""

import functools
import logging
from collections.abc import Callable, Mapping, MutableMapping
from datetime import datetime
from pathlib import Path
from typing import Any

from github.Issue import Issue
from github.Repository import Repository
from mcp_coder_utils.log_utils import log_function_call

from mcp_workspace import config
from mcp_workspace.utils.timezone_utils import parse_iso_timestamp

from ..base_manager import BaseGitHubManager, _handle_github_errors
from ..caching.etag import EtagEntry, conditional_get, page_converter
from ..trust import normalize_author_association
from . import body_trust
from .base import (
    MalformedBaseBranchError,
    format_malformed_base_branch,
    parse_base_branch,
    validate_issue_number,
)
from .base_branch_trust import is_body_trusted
from .body_trust import BodyTrustResult
from .comments_mixin import CommentsMixin
from .dependencies_mixin import DependenciesMixin
from .events_mixin import EventsMixin
from .issue_reads_mixin import IssueReadsMixin, _issue_refs
from .labels_mixin import LabelsMixin
from .sub_issues_mixin import SubIssuesMixin
from .types import (
    DependencyKind,
    DependencyRef,
    IssueData,
    create_empty_issue_data,
    dependency_summary,
    issue_to_data,
)

logger = logging.getLogger(__name__)

__all__ = ["IssueManager"]

# (repo, issue, message) keys already warned about, so repeat fetches of the
# same malformed issue log at DEBUG instead of flooding the log
_warned_malformed_base_branch: set[tuple[str, int, str]] = set()


def _parse_base_branch_fields(
    manager: BaseGitHubManager,
    repo: Repository,
    github_issue: Issue,
    allowlist: Callable[[], frozenset[str]],
) -> tuple[str | None, str | None]:
    """Return (base_branch, base_branch_error), or (None, None) for an untrusted body.

    Args:
        manager: Manager providing the GitHub client for the trust check
        repo: Repository the issue belongs to
        github_issue: Issue whose body is parsed
        allowlist: Zero-argument callable returning the lowercased allowlist;
            called only when the author's role is not trusted

    Returns:
        ``(branch, None)`` for a valid section, ``(None, None)`` for an absent,
        empty or untrusted one, and ``(None, message)`` for a malformed one.
    """
    number = github_issue.number
    error: MalformedBaseBranchError | None = None
    try:
        value = parse_base_branch(github_issue.body or "")
    except MalformedBaseBranchError as exc:
        value, error = None, exc
    # No section: nothing to trust, so no editor request
    if value is None and error is None:
        return None, None

    login = github_issue.user.login if github_issue.user else None
    association = normalize_author_association(github_issue.author_association)
    if not is_body_trusted(manager, repo, number, login, association, allowlist):
        logger.info(
            "Issue #%d: ignoring Base Branch section from untrusted author @%s",
            number,
            login or "ghost",
        )
        return None, None
    if error is None:
        return value, None

    message = format_malformed_base_branch(error)
    key = (repo.full_name.lower(), number, message)
    level = logging.DEBUG if key in _warned_malformed_base_branch else logging.WARNING
    _warned_malformed_base_branch.add(key)
    logger.log(level, "Issue #%d has malformed base branch: %s", number, message)
    return None, message


def _valid_issue_list(data: Any) -> bool:
    """Return True if stored data can be used as an incremental issue list."""
    if not isinstance(data, list):
        return False
    for issue in data:
        if not isinstance(issue, dict) or not isinstance(issue.get("number"), int):
            return False
        updated_at = issue.get("updated_at")
        if not isinstance(updated_at, str):
            return False
        try:
            parse_iso_timestamp(updated_at)
        except ValueError:
            return False
    return True


class IssueManager(
    CommentsMixin,
    LabelsMixin,
    EventsMixin,
    SubIssuesMixin,
    DependenciesMixin,
    IssueReadsMixin,
    BaseGitHubManager,
):
    """Manages GitHub issue operations using the GitHub API.

    This class provides methods for creating, retrieving, listing, and managing
    GitHub issues and their comments in a repository.

    Configuration:
        Requires GitHub token in config file (~/.mcp_coder/config.toml):

        [github]
        token = "ghp_your_personal_access_token_here"

        Token needs 'repo' scope for private repositories, 'public_repo' for public.
    """

    def __init__(
        self,
        project_dir: Path | None = None,
        repo_url: str | None = None,
        github_token: str | None = None,
    ) -> None:
        """Initialize the IssueManager.

        Args:
            project_dir: Path to the project directory containing git repository
            repo_url: GitHub repository URL (e.g., "https://github.com/user/repo.git")
            github_token: Optional explicit token — overrides config lookup when provided.

        """
        super().__init__(
            project_dir=project_dir,
            repo_url=repo_url,
            github_token=github_token,
        )

    @log_function_call
    @_handle_github_errors(default_return=create_empty_issue_data())
    def create_issue(
        self,
        title: str,
        body: str = "",
        labels: list[str] | None = None,
        assignees: list[str] | None = None,
    ) -> IssueData:
        """Create a new issue in the repository.

        Args:
            title: Issue title (required, cannot be empty)
            body: Issue description (optional)
            labels: List of label names to apply (optional)
            assignees: List of GitHub usernames to assign (optional)

        Returns:
            IssueData with created issue information, or empty IssueData on error

        Raises:
            ValueError: If title is empty

        Example:
            >>> issue = manager.create_issue(
            ...     title="Bug: Login fails",
            ...     body="Description of the bug",
            ...     labels=["bug", "high-priority"]
            ... )
            >>> print(f"Created issue #{issue['number']}")
        """
        # Validate title
        if not title or not title.strip():
            raise ValueError("Issue title cannot be empty")

        # Get repository
        repo = self._get_repository()
        if repo is None:
            logger.error("Failed to get repository")
            return create_empty_issue_data()

        # Create issue — optional collections are omitted rather than passed
        # as empty, so the no-labels call stays identical to the previous one.
        kwargs: dict[str, Any] = {"title": title.strip(), "body": body}
        if labels:
            kwargs["labels"] = labels
        if assignees:
            kwargs["assignees"] = assignees
        github_issue = repo.create_issue(**kwargs)

        # Convert to IssueData
        return issue_to_data(github_issue)

    @log_function_call
    def check_body_trust(self, issue: IssueData) -> BodyTrustResult:
        """Decide whether an issue body is trusted.

        Trusted when the author is trusted (OWNER / MEMBER / COLLABORATOR or
        allowlisted), or the last body editor is the token user or
        allowlisted. Not wrapped in ``_handle_github_errors``, which would
        turn a failure into a default value.

        Args:
            issue: Issue whose body is checked, e.g. from the issue cache.

        Returns:
            ``TRUSTED``, ``UNTRUSTED`` or ``LOOKUP_FAILED`` with a short fixed
            reason. Never ``TRUSTED`` after a failed lookup.

        Raises:
            GitHubRateLimitError: If a GitHub lookup hits a rate limit.
        """  # noqa: DOC502  # raised inside body_trust.check_body_trust
        # Looked up via the module so one test patch on mcp_workspace.config applies.
        return body_trust.check_body_trust(self, issue, config.get_trusted_commenters())

    def _list_issues_no_error_handling(
        self,
        state: str = "open",
        include_pull_requests: bool = False,
        since: datetime | None = None,
        labels: list[str] | None = None,
        assignee: str | None = None,
        max_results: int | None = None,
        blocked: bool | None = None,
    ) -> list[IssueData]:
        """List issues without error handling. Raises on API failure.

        Private method for callers that need to detect failures (e.g., cache).
        Arguments match ``list_issues``. ``blocked`` filters on native
        dependency links only (open blockers > 0), never on a ``blocked``
        label; an issue without a dependency summary counts as unblocked.

        Returns:
            List of IssueData dictionaries with issue information.

        Raises:
            RuntimeError: If the repository cannot be resolved; the message
                carries the API URL tried and the reason the lookup failed.
                Propagating the failure lets callers (e.g. the cache
                snapshot/restore path) detect it instead of silently treating
                it as an empty repo.
        """  # noqa: DOC502  # RuntimeError comes from _require_repository
        repo = self._require_repository()

        # Build kwargs for PyGithub's get_issues()
        kwargs: dict[str, Any] = {"state": state}
        if since is not None:
            kwargs["since"] = since
        if labels is not None:
            kwargs["labels"] = labels
        if assignee is not None:
            kwargs["assignee"] = assignee

        issues_list: list[IssueData] = []
        issues_iterator = repo.get_issues(**kwargs)
        # Read at most once for the whole list, and only if some body needs it
        allowlist = functools.cache(config.get_trusted_commenters)

        for issue in issues_iterator:
            # Read from the raw payload: the pull_request attribute triggers a
            # lazy GET per issue when the key is absent
            raw_data = issue._rawData  # pylint: disable=protected-access
            if not include_pull_requests and "pull_request" in raw_data:
                continue

            # Filter before conversion so dropped issues cost no trust lookup
            # and do not count towards max_results
            if blocked is not None:
                is_blocked = (dependency_summary(issue).blocked_by_open or 0) > 0
                if is_blocked != blocked:
                    continue

            issues_list.append(self._to_issue_data(repo, issue, allowlist))

            if max_results is not None and len(issues_list) >= max_results:
                break

        return issues_list

    def _to_issue_data(
        self,
        repo: Repository,
        issue: Issue,
        allowlist: Callable[[], frozenset[str]],
    ) -> IssueData:
        """Convert a listed issue to IssueData, with base_branch from its body.

        Args:
            repo: Repository the issue belongs to
            issue: Listed issue
            allowlist: Zero-argument callable returning the lowercased allowlist

        Returns:
            IssueData including ``base_branch`` and ``base_branch_error``.
        """
        data = issue_to_data(issue)
        data["base_branch"], data["base_branch_error"] = _parse_base_branch_fields(
            self, repo, issue, allowlist
        )
        return data

    def _list_issues_with_etag(
        self,
        since: datetime,
        stored: Mapping[str, Any],
        updates: MutableMapping[str, EtagEntry | None],
    ) -> list[IssueData] | None:
        """List the issues updated since ``since``, conditionally (ETag).

        The answer is the one of ``_list_issues_no_error_handling(state="all",
        since=since)``. A list is not stored if it needed the trust allowlist:
        a replay would not notice a changed allowlist.

        Args:
            since: Only issues updated after this time
            stored: Loaded entries by URL
            updates: Receives the entry to keep or replace, or None to remove it

        Returns:
            The issues, or None when the caller has to use its unconditional
            call. Raises on API failure.

        Raises:
            RuntimeError: If the repository cannot be resolved.
        """  # noqa: DOC502  # RuntimeError comes from _require_repository
        repo = self._require_repository()
        cached_allowlist = functools.cache(config.get_trusted_commenters)
        consulted = False

        def allowlist() -> frozenset[str]:
            nonlocal consulted
            consulted = True
            return cached_allowlist()

        def parse(issues: list[Issue]) -> list[IssueData]:
            return [
                self._to_issue_data(repo, issue, allowlist)
                for issue in issues
                # pylint: disable-next=protected-access
                if "pull_request" not in issue._rawData
            ]

        pages = page_converter(repo.requester, Issue, parse, 100)

        def convert(headers: dict[str, Any], raw: Any) -> tuple[Any, bool] | None:
            result = pages(headers, raw)
            if result is None:
                return None
            data, storable = result
            return data, storable and not consulted

        issues: list[IssueData] | None = conditional_get(
            repo.requester,
            self.github_token,
            f"{repo.url}/issues",
            {
                "state": "all",
                # PyGithub's format, so both calls ask for the same window
                "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "per_page": 100,
            },
            stored=stored,
            updates=updates,
            valid=_valid_issue_list,
            convert=convert,
        )
        return issues

    @log_function_call
    @_handle_github_errors(default_return=[])
    def list_issues(
        self,
        state: str = "open",
        include_pull_requests: bool = False,
        since: datetime | None = None,
        labels: list[str] | None = None,
        assignee: str | None = None,
        max_results: int | None = None,
        blocked: bool | None = None,
    ) -> list[IssueData]:
        """List all issues in the repository with pagination support.

        Args:
            state: Issue state filter - 'open', 'closed', or 'all' (default: 'open')
            include_pull_requests: Whether to include PRs in results (default: False)
            since: Only fetch issues updated after this time (optional)
            labels: Filter by label names (optional)
            assignee: Filter by assignee username, 'none', or '*' (optional)
            max_results: Maximum number of issues to return (optional)
            blocked: True keeps only issues with an open native blocker, False
                only those without; None (default) applies no filter. Native
                dependency links only, not the ``blocked`` label; an issue
                without a dependency summary counts as unblocked. Applied
                before ``max_results``.

        Returns:
            List of IssueData dictionaries with issue information, or empty list on error.
            ``base_branch`` and ``base_branch_error`` are both None for an issue
            whose author and last body editor are both untrusted.

        Example:
            >>> issues = manager.list_issues(state='open', include_pull_requests=False)
            >>> print(f"Found {len(issues)} open issues")
            >>> for issue in issues:
            ...     print(f"#{issue['number']}: {issue['title']}")
            >>> # Get issues updated since a specific time
            >>> from datetime import datetime
            >>> cutoff_time = datetime(2023, 1, 1)
            >>> recent_issues = manager.list_issues(since=cutoff_time)
        """
        return self._list_issues_no_error_handling(
            state=state,
            include_pull_requests=include_pull_requests,
            since=since,
            labels=labels,
            assignee=assignee,
            max_results=max_results,
            blocked=blocked,
        )

    @log_function_call
    def list_dependencies(
        self, repo_full_name: str, number: int, kind: DependencyKind
    ) -> list[DependencyRef]:
        """List the native dependency links of one issue.

        Reads ``/repos/{repo}/issues/{number}/dependencies/{kind}`` directly,
        so the issue itself is never fetched and the repo may differ from the
        manager's. Not wrapped in ``_handle_github_errors``: callers decide how
        a failed lookup renders.

        Args:
            repo_full_name: "owner/repo" of the issue whose links are read.
            number: Issue number.
            kind: "blocked_by" (issues blocking this one) or "blocking"
                (issues this one blocks).

        Returns:
            One DependencyRef per link the token can read, in API order. Each
            ref carries the linked issue's own repo, so cross-repo links keep it.

        Raises:
            ValueError: If the number is invalid or kind is unknown.
        """
        validate_issue_number(number)
        if kind not in ("blocked_by", "blocking"):
            raise ValueError(
                f"Dependency kind must be 'blocked_by' or 'blocking', got {kind!r}"
            )
        url = f"/repos/{repo_full_name}/issues/{number}/dependencies/{kind}"
        return _issue_refs(self, url, 50)

    @log_function_call
    @_handle_github_errors(default_return=create_empty_issue_data())
    def close_issue(self, issue_number: int) -> IssueData:
        """Close an issue.

        Args:
            issue_number: Issue number to close

        Returns:
            IssueData with updated issue information, or empty IssueData when
            the repository is unavailable

        Raises:
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.

        Example:
            >>> closed_issue = manager.close_issue(123)
            >>> print(f"Issue state: {closed_issue['state']}")
        """  # noqa: DOC502  # IssueIdentityMismatchError comes from _get_issue_checked
        # Validate issue number
        validate_issue_number(issue_number)

        # Get repository
        repo = self._get_repository()
        if repo is None:
            logger.error("Failed to get repository")
            return create_empty_issue_data()

        # Get and close issue
        github_issue = self._get_issue_checked(repo, issue_number)
        github_issue.edit(state="closed")

        # Get fresh issue data after closing
        return issue_to_data(self._get_issue_checked(repo, issue_number))

    @log_function_call
    @_handle_github_errors(default_return=create_empty_issue_data())
    def reopen_issue(self, issue_number: int) -> IssueData:
        """Reopen a closed issue.

        Args:
            issue_number: Issue number to reopen

        Returns:
            IssueData with updated issue information, or empty IssueData when
            the repository is unavailable

        Raises:
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.

        Example:
            >>> reopened_issue = manager.reopen_issue(123)
            >>> print(f"Issue state: {reopened_issue['state']}")
        """  # noqa: DOC502  # IssueIdentityMismatchError comes from _get_issue_checked
        # Validate issue number
        validate_issue_number(issue_number)

        # Get repository
        repo = self._get_repository()
        if repo is None:
            logger.error("Failed to get repository")
            return create_empty_issue_data()

        # Get and reopen issue
        github_issue = self._get_issue_checked(repo, issue_number)
        github_issue.edit(state="open")

        # Get fresh issue data after reopening
        return issue_to_data(self._get_issue_checked(repo, issue_number))

    @log_function_call
    @_handle_github_errors(default_return=create_empty_issue_data)
    def edit_issue(
        self,
        issue_number: int,
        title: str | None = None,
        body: str | None = None,
        add_labels: list[str] | None = None,
        remove_labels: list[str] | None = None,
        add_assignees: list[str] | None = None,
        remove_assignees: list[str] | None = None,
        state: str | None = None,
        attempted_writes: list[str] | None = None,
    ) -> IssueData:
        """Apply several edits to an issue in one combined operation.

        Composing close_issue/add_labels/remove_labels would repeat the
        fetch-edit-refetch cycle per operation; this does one fetch, one
        ``edit()`` for the scalars, one server-side call per collection, and
        one refetch.

        Args:
            issue_number: Issue number to edit
            title: New issue title, stripped of surrounding whitespace (optional)
            body: New issue description (optional)
            add_labels: Label names to add (optional)
            remove_labels: Label names to remove (optional)
            add_assignees: GitHub usernames to assign (optional)
            remove_assignees: GitHub usernames to unassign; logins not
                currently assigned are ignored (optional)
            state: New issue state — 'open' or 'closed' (optional)
            attempted_writes: Optional list this method appends to, one entry
                per write call, recorded immediately before the call is issued.
                Empty therefore means no write was ever issued — the failure
                came before the first one, or the request had no write to make.

        Returns:
            IssueData with the refetched issue information, or empty IssueData
            when the repository is unavailable or the API call failed

        Raises:
            ValueError: If the issue number is invalid, a supplied title is
                empty, state is neither 'open' nor 'closed', or a login is in
                both add_assignees and remove_assignees.
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.

        Example:
            >>> updated = manager.edit_issue(
            ...     123, title="New title", add_labels=["bug"], state="closed"
            ... )
            >>> print(f"Labels: {updated['labels']}")
        """  # noqa: DOC502  # IssueIdentityMismatchError comes from _get_issue_checked
        # Validate inputs
        validate_issue_number(issue_number)
        # A title left at None means "don't change it"; only a supplied title
        # has to be non-blank, since the strip below would send "" to GitHub.
        if title is not None and not title.strip():
            raise ValueError("Issue title cannot be empty")
        if state is not None and state not in ("open", "closed"):
            raise ValueError("Issue state must be 'open' or 'closed'")
        overlap = {a.casefold() for a in add_assignees or []} & {
            r.casefold() for r in remove_assignees or []
        }
        if overlap:
            raise ValueError(
                f"Cannot both add and remove assignee(s): {', '.join(sorted(overlap))}"
            )

        # Get repository
        repo = self._get_repository()
        if repo is None:
            logger.error("Failed to get repository")
            return create_empty_issue_data()

        # Every write from here on is recorded before it is issued
        writes = attempted_writes if attempted_writes is not None else []

        # Fetch once — the response already carries the current labels. Keyed
        # by casefolded name because GitHub matches label names
        # case-insensitively: removing "Bug" must detach the repo's "bug".
        github_issue = self._get_issue_checked(repo, issue_number)
        current_labels = {
            label.name.casefold(): label.name for label in github_issue.labels
        }

        # Scalars go out together in a single edit() call. Annotated as Any
        # because PyGithub types each edit() keyword separately, so mypy
        # cannot check a **kwargs unpacking against them.
        # The title is stripped exactly as create_issue strips it, so the same
        # input stores the same title whichever path wrote it.
        scalars: dict[str, Any] = {
            key: value
            for key, value in (
                ("title", title.strip() if title is not None else None),
                ("body", body),
                ("state", state),
            )
            if value is not None
        }
        if scalars:
            writes.append("scalars")
            github_issue.edit(**scalars)

        if add_labels:
            writes.append("add_labels")
            github_issue.add_to_labels(*add_labels)

        # remove_from_labels takes a single label, unlike the add_* varargs
        # calls. Removing an absent label 404s, and the swallowed 404 would
        # report the whole edit as failed after the scalars already landed.
        removable = [
            current_labels[name.casefold()]
            for name in remove_labels or []
            if name.casefold() in current_labels
        ]
        if removable:
            writes.append("remove_labels")
            for label_name in removable:
                github_issue.remove_from_labels(label_name)

        if add_assignees:
            writes.append("add_assignees")
            github_issue.add_to_assignees(*add_assignees)

        # Filtered against the opening fetch, as remove_labels is: a login not
        # assigned is a no-op with no write recorded, and the issue's own
        # casing is sent. remove_from_assignees() with no logins would still
        # send a DELETE, hence the guard.
        wanted = {login.casefold() for login in remove_assignees or []}
        unassign = [
            a.login for a in github_issue.assignees if a.login.casefold() in wanted
        ]
        if unassign:
            writes.append("remove_assignees")
            github_issue.remove_from_assignees(*unassign)

        # Refetch so the returned labels/assignees are the resulting sets
        return issue_to_data(self._get_issue_checked(repo, issue_number))
