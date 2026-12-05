"""Issue reads mixin for IssueManager.

This module provides the IssueReadsMixin class containing the raising reads
the issue cache needs. None of them is wrapped in ``_handle_github_errors``:
errors propagate and the cache decides how a failure is handled.
"""

from github.Issue import Issue
from github.PaginatedList import PaginatedList
from mcp_coder_utils.log_utils import log_function_call

from ..base_manager import BaseGitHubManager, repo_full_name_from_api_url
from .base import validate_issue_number
from .types import DependencyRef

__all__ = ["IssueReadsMixin"]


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
    """Mixin providing raising issue reads for the issue cache."""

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
