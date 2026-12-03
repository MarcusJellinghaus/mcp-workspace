"""GitHub issue-search query construction, argument validation and transport.

Two-phase by design: from_arguments validates without needing a repository,
to_query assembles once the repository is known. The github_search tool in
toolset/github_read.py can therefore reject bad input before paying for a
network round-trip. search_issues_advanced sends queries that need GitHub's
advanced search.
"""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from github.Issue import IssueSearchResult
from github.PaginatedList import PaginatedList

if TYPE_CHECKING:
    from github import Github

# A qualifier starts a token at the start of the query, after whitespace, or
# right after "(" - so "(is:pr OR ...)" names a type like "is:pr" does.
_TOKEN_START = r"(?:^|[\s(])"  # noqa: S105 -- regex prefix, not a credential

_ADVANCED_SORTS = ("comments", "created", "updated")
_ADVANCED_ORDERS = ("asc", "desc")


@dataclass
class SearchSpec:
    """Validated, normalized arguments for one GitHub issue search.

    Obtain instances through :meth:`from_arguments` only - that is what
    guarantees a query is never built from unvalidated input.

    Attributes:
        query: Caller's raw query text, sent through unmodified.
        state: Lower-cased "open", "closed", "all", or None.
        labels: Label names, never None.
        assignee: Assignee username, or None when unset or empty.
        needs_type_default: True when the query names no result type, so
            "is:issue" must be added.
        has_inline_state: True when the query already names a state inline.
        needs_advanced_search: True when the query uses a dependency qualifier
            (is:blocked, is:blocking, blocked-by:, blocking:, negated too),
            which only GitHub's advanced search understands. The query is
            then wrapped in parentheses so an OR stays inside the repo scope.
    """

    query: str
    state: str | None
    labels: list[str]
    assignee: str | None
    needs_type_default: bool
    has_inline_state: bool
    needs_advanced_search: bool

    @classmethod
    def from_arguments(
        cls,
        query: str,
        state: str | None = None,
        labels: list[str] | None = None,
        assignee: str | None = None,
        sort: str | None = None,
        order: str | None = None,
    ) -> "SearchSpec":
        """Validate and normalize search arguments.

        Args:
            query: Search query text.
            state: "open", "closed" or "all", matched case-insensitively.
            labels: Label names to AND together.
            assignee: Assignee username.
            sort: Sort field; validated only for advanced-search queries.
            order: "asc" or "desc"; validated only for advanced-search queries.

        Returns:
            A SearchSpec with normalized values and precomputed flags.

        Raises:
            ValueError: If state, query, a label, assignee, or (advanced path
                only) sort or order is invalid. The message carries no
                "Error: " prefix - the MCP handler adds it.
        """
        # Case-insensitive, matching every inline qualifier check below
        normalized_state = state.lower() if state else None
        if normalized_state and normalized_state not in ("open", "closed", "all"):
            raise ValueError(
                f"Invalid state: {state}. Expected 'open', 'closed' or 'all'."
            )
        # Reject rather than forward: live probing shows GitHub matches nothing
        # against "type:pull-request", so sending it on would return an empty
        # result indistinguishable from a genuine one.
        if re.search(r"(?:^|\s)type:pull-request(?![\w-])", query, re.IGNORECASE):
            raise ValueError(
                "Invalid qualifier 'type:pull-request': "
                "use 'is:pull-request' or 'is:pr'"
            )
        # GitHub search has no documented escape inside a quoted qualifier, so a
        # label carrying a double quote cannot be expressed - fail loudly instead
        # of guessing at an escape and silently matching something else. An empty
        # or whitespace-only label is unrepresentable for the same reason: it goes
        # out as label:"" and matches nothing, which reads as a genuine result.
        for label in labels or []:
            if not label.strip():
                raise ValueError(
                    f"Invalid label {label!r}: "
                    "a label cannot be empty or whitespace-only"
                )
            if '"' in label:
                raise ValueError(
                    f"Invalid label {label!r}: "
                    "a label containing a double quote cannot be searched"
                )
        # Unquoted in the query, so whitespace would split into "assignee:john"
        # plus a stray free-text term - a silently narrower search, not an error.
        if assignee and any(char.isspace() for char in assignee):
            raise ValueError(
                f"Invalid assignee {assignee!r}: "
                "a GitHub username cannot contain whitespace"
            )
        needs_advanced_search = bool(
            re.search(
                _TOKEN_START + r"-?(?:is:(?:blocked|blocking)|blocked-by:|blocking:)",
                query,
                re.IGNORECASE,
            )
        )
        # Only the advanced transport forwards sort/order verbatim; the plain
        # path keeps its existing handling.
        if needs_advanced_search:
            if sort and sort not in _ADVANCED_SORTS:
                raise ValueError(
                    f"Invalid sort: {sort}. "
                    "Expected 'comments', 'created' or 'updated'."
                )
            if order and order not in _ADVANCED_ORDERS:
                raise ValueError(f"Invalid order: {order}. Expected 'asc' or 'desc'.")
        return cls(
            query=query,
            state=normalized_state,
            labels=list(labels or []),
            assignee=assignee or None,
            # GitHub's /search/issues rejects a query that names no result type.
            # "type:pull-request" is deliberately absent - it is rejected above.
            needs_type_default=not re.search(
                _TOKEN_START
                + r"(?:is:(?:issue|pr|pull-request)|type:(?:issue|pr))(?![\w-])",
                query,
                re.IGNORECASE,
            ),
            # An inline state qualifier wins: adding the parameter's on top would
            # send "is:closed is:open", which GitHub matches nothing against.
            # Both spellings are live-verified to filter by state - see
            # test_github_search_live_state_spelling_honored - so trusting the
            # "state:" form here cannot silently drop the caller's state filter.
            has_inline_state=bool(
                re.search(
                    _TOKEN_START + r"(?:is|state):(?:open|closed)(?![\w-])",
                    query,
                    re.IGNORECASE,
                )
            ),
            needs_advanced_search=needs_advanced_search,
        )

    def to_query(self, repo_full_name: str) -> str:
        """Assemble the GitHub search query string.

        Args:
            repo_full_name: Repository in "owner/repo" form.

        Returns:
            The complete query string, repo-scoped.
        """
        parts = [f"repo:{repo_full_name}"]
        if self.needs_type_default:
            parts.append("is:issue")
        # Advanced search binds OR loosest, so an unwrapped "a OR b" would
        # escape the repo scope and the other qualifiers.
        if self.needs_advanced_search and self.query:
            parts.append(f"({self.query})")
        else:
            parts.append(self.query)
        if self.state in ("open", "closed") and not self.has_inline_state:
            parts.append(f"is:{self.state}")
        for label in self.labels:
            # Always quoted - this repo's own labels contain colons
            parts.append(f'label:"{label}"')
        if self.assignee:
            parts.append(f"assignee:{self.assignee}")
        # `if p` drops an empty query, so no double or trailing space
        return " ".join(p for p in parts if p)


def search_issues_advanced(
    client: "Github",
    query: str,
    sort: str | None,
    order: str | None,
    per_page: int | None = None,
) -> PaginatedList[IssueSearchResult]:
    """Search issues with GitHub's advanced search.

    Github.search_issues cannot add URL parameters, and dependency qualifiers
    only work with advanced_search=true, so the PaginatedList is built here on
    the same endpoint and item type.

    Args:
        client: Authenticated PyGithub client.
        query: Complete query string, as built by SearchSpec.to_query.
        sort: Sort field, already validated by SearchSpec, or None.
        order: "asc" or "desc", already validated by SearchSpec, or None.
        per_page: Page size, or None for the client's default.

    Returns:
        Lazy paginated results; no request is sent until iterated.
    """
    params = {"q": query, "advanced_search": "true"}
    if sort:
        params["sort"] = sort
    if order:
        params["order"] = order
    if per_page is not None:
        params["per_page"] = str(per_page)
    return PaginatedList(IssueSearchResult, client.requester, "/search/issues", params)
