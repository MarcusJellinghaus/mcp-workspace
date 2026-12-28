"""Issue reads mixin for IssueManager.

This module provides the IssueReadsMixin class containing the raising issue
reads used by the issue cache, the tools and external callers. None of them is
wrapped in ``_handle_github_errors``: errors propagate and the caller decides
how a failure is handled. Only ``find_issue`` turns one failure into a value:
it returns None when GitHub answers the issue read with 404 or 410, and raises
everything else.
"""

import functools
from typing import TYPE_CHECKING

from github.GithubException import GithubException
from github.Issue import Issue
from github.IssueComment import IssueComment
from github.PaginatedList import PaginatedList
from mcp_coder_utils.log_utils import log_function_call

from mcp_workspace import config

from ..base_manager import BaseGitHubManager, repo_full_name_from_api_url
from .base import validate_issue_number
from .comments_mixin import comment_to_data
from .types import CommentData, DependencyRef, IssueData, issue_to_data

if TYPE_CHECKING:
    from .manager import IssueManager

__all__ = ["COMMENTS_PER_PAGE", "IssueReadsMixin"]

# GitHub's maximum page size for issue comments: most issues need one request.
COMMENTS_PER_PAGE = 100


def _issue_refs(
    manager: BaseGitHubManager, url: str, per_page: int
) -> list[DependencyRef]:
    """GET a list of issues at url (one PaginatedList) and return their refs.

    Args:
        manager: Manager providing the GitHub client's requester
        url: API path of an endpoint returning a list of issues
        per_page: Page size sent with each request

    Returns:
        One DependencyRef per listed issue, in API order. Each ref carries the
        issue's own repo, so cross-repo entries keep it.
    """
    items = PaginatedList(
        Issue, manager._github_client.requester, url, {"per_page": per_page}
    )
    return [
        DependencyRef(
            repo_full_name_from_api_url(item.repository_url),
            item.number,
            item.state,
        )
        for item in items
    ]


class IssueReadsMixin:
    """Mixin providing raising issue reads for the cache, tools and callers.

    ``find_issue`` returns None for a 404/410 on the issue read; every other
    failure, and every failure of the other reads, raises.
    """

    @log_function_call
    def list_sub_issue_refs(
        self: BaseGitHubManager, repo_full_name: str, number: int
    ) -> list[DependencyRef]:
        """List the sub-issues of one issue as refs.

        Reads ``/repos/{repo}/issues/{number}/sub_issues`` directly, so the
        parent is never fetched and the repo may differ from the manager's.

        Args:
            repo_full_name: "owner/repo" of the parent issue.
            number: Parent issue number.

        Returns:
            One DependencyRef per sub-issue the token can read, in API order.
            Cross-repo children keep their own repo.

        Raises:
            ValueError: If the number is invalid.
        """  # noqa: DOC502  # raised inside validate_issue_number
        validate_issue_number(number)
        # Not list_sub_issues, which GETs the parent first and uses PyGithub's
        # default page size. GitHub caps sub-issues at 100 per parent, so a
        # page size of 100 makes this one request.
        url = f"/repos/{repo_full_name}/issues/{number}/sub_issues"
        return _issue_refs(self, url, 100)

    def _read_issue(  # type: ignore[misc]  # mixin self-type; decorated siblings hide the same check
        self: "IssueManager", issue_number: int, reject_pull_request: bool = False
    ) -> IssueData:
        """Fetch one issue and convert it.

        Shared by ``get_issue_or_raise``, ``_get_issue_no_error_handling`` and
        ``find_issue``, which turns a 404/410 into None.

        Args:
            issue_number: Issue number to read.
            reject_pull_request: Raise for a pull request number.

        Returns:
            IssueData with the payload fields, ``base_branch`` and
            ``base_branch_error``.

        Raises:
            ValueError: If the number is invalid, or names a pull request while
                reject_pull_request is set.
            RuntimeError: If the repository cannot be accessed; the message
                carries the reason.
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.
            GithubException: From PyGithub.
        """  # noqa: DOC502  # raised inside _read_issue_with_raw
        return self._read_issue_with_raw(issue_number, reject_pull_request)[0]

    def _read_issue_with_raw(  # type: ignore[misc]  # mixin self-type; decorated siblings hide the same check
        self: "IssueManager", issue_number: int, reject_pull_request: bool = False
    ) -> tuple[IssueData, Issue]:
        """Fetch one issue and convert it; also returns the fetched Issue.

        Args:
            issue_number: Issue number to read.
            reject_pull_request: Raise for a pull request number. Checked before
                the base-branch trust lookup, so a rejected number costs no
                further request.

        Returns:
            ``(data, github_issue)``: IssueData with the payload fields,
            ``base_branch`` and ``base_branch_error``, and the fetched Issue.

        Raises:
            ValueError: If the number is invalid, or names a pull request while
                reject_pull_request is set.
            RuntimeError: If the repository cannot be accessed; the message
                carries the reason.
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.
            GithubException: From PyGithub.
        """  # noqa: DOC502  # RuntimeError, IssueIdentityMismatchError and GithubException come from callees
        # Import cycle: manager imports this mixin. Tests patch
        # manager._parse_base_branch_fields, so it must be looked up there.
        # pylint: disable-next=import-outside-toplevel,cyclic-import
        from .manager import _parse_base_branch_fields

        validate_issue_number(issue_number)
        repo = self._require_repository()

        github_issue = self._get_issue_checked(repo, issue_number)
        # Read from the raw payload: issue_to_data drops pull_request, and the
        # attribute triggers a lazy GET when the key is absent
        raw_data = github_issue._rawData  # pylint: disable=protected-access
        if reject_pull_request and raw_data.get("pull_request"):
            raise ValueError(f"#{issue_number} is a pull request, not an issue")

        # Looked up via the module so one test patch on mcp_workspace.config applies.
        allowlist = functools.cache(config.get_trusted_commenters)
        data = issue_to_data(github_issue)
        data["base_branch"], data["base_branch_error"] = _parse_base_branch_fields(
            self, repo, github_issue, allowlist
        )
        return data, github_issue

    @log_function_call
    def get_issue_for_view(
        self: "IssueManager", issue_number: int, include_comments: bool
    ) -> tuple[IssueData, list[CommentData]]:
        """Read an issue and, only when it has any, its comments.

        The issue is loaded once; accepts pull request numbers, as
        ``get_issue_or_raise`` does.

        Args:
            issue_number: Issue number to read.
            include_comments: Fetch the comments when the issue has any.

        Returns:
            ``(data, comments)``: IssueData as from ``get_issue_or_raise``, and
            the comments in API order ([] when not requested or none exist).

        Raises:
            ValueError: If the number is invalid.
            RuntimeError: If the repository cannot be accessed; the message
                carries the reason.
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.
            GithubException: From PyGithub, for the issue or the comment read.
        """  # noqa: DOC502  # raised inside _read_issue_with_raw and PyGithub
        data, github_issue = self._read_issue_with_raw(issue_number)
        if not include_comments:
            return data, []
        # Raw payload, not IssueData: a new field would change the cached shape.
        # A missing or non-int count fetches the comments, the safe fallback.
        count = github_issue._rawData.get(  # pylint: disable=protected-access
            "comments"
        )
        if isinstance(count, int) and count == 0:
            return data, []
        items = PaginatedList(
            IssueComment,
            self._github_client.requester,
            f"{github_issue.url}/comments",
            {"per_page": COMMENTS_PER_PAGE},
        )
        return data, [comment_to_data(comment) for comment in items]

    @log_function_call
    def get_issue_or_raise(self: "IssueManager", issue_number: int) -> IssueData:
        """Read one issue; raises instead of returning an empty IssueData.

        Accepts pull request numbers, as ``get_issue`` does.

        Args:
            issue_number: Issue number to read.

        Returns:
            IssueData with the payload fields, ``base_branch`` and
            ``base_branch_error``. Both are None when neither the author nor the
            last body editor is trusted.

        Raises:
            ValueError: If the number is invalid.
            RuntimeError: If the repository cannot be accessed; the message
                carries the reason.
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.
            GithubException: From PyGithub, e.g. 404/410 when the issue does not
                exist.
        """  # noqa: DOC502  # raised inside _read_issue
        return self._read_issue(issue_number)

    @log_function_call
    def find_issue(self: "IssueManager", issue_number: int) -> IssueData | None:
        """Read one issue, or return None when it does not exist.

        Accepts pull request numbers, as ``get_issue_or_raise`` does. A missing
        issue logs nothing at WARNING or above; every other failure raises and
        is logged as in ``get_issue_or_raise``.

        Limit: if access to the repository is lost after it was looked up and
        cached, GitHub also answers the issue read with 404, so this returns
        None; no extra request tells the two apart.

        Args:
            issue_number: Issue number to read.

        Returns:
            IssueData as from ``get_issue_or_raise``, or None when GitHub
            answered the issue read with 404 or 410.

        Raises:
            ValueError: If the number is invalid.
            RuntimeError: If the repository cannot be accessed; the message
                carries the reason.
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.
            GithubException: From PyGithub, for any status other than 404/410
                (e.g. 403, rate limit, 5xx).
        """  # noqa: DOC502  # raised inside _read_issue
        # Not get_issue_or_raise: its decorator logs the 404 at ERROR first.
        # Not get_issue: it hides 5xx and network errors as well.
        try:
            return self._read_issue(issue_number)
        except GithubException as e:
            # Checked by status: 410 has no exception class of its own.
            if e.status in (404, 410):
                return None
            raise

    def _get_issue_no_error_handling(  # type: ignore[misc]  # mixin self-type; decorated siblings hide the same check
        self: "IssueManager", issue_number: int
    ) -> IssueData:
        """Read one issue for the cache; pull request numbers are rejected.

        Not ``get_issue``: its error decorator turns 404, 410, 5xx and network
        errors alike into an empty IssueData, which the cache cannot tell apart.

        Args:
            issue_number: Issue number to read.

        Returns:
            IssueData with the payload fields, ``base_branch`` and
            ``base_branch_error``.

        Raises:
            RuntimeError: If the repository cannot be accessed; the message
                carries the reason.
            IssueIdentityMismatchError: If GitHub returns an issue from another
                repository (the issue was transferred) or with a different number.
            ValueError: If the number is invalid or names a pull request.
        """  # noqa: DOC502  # raised inside _read_issue
        return self._read_issue(issue_number, reject_pull_request=True)
