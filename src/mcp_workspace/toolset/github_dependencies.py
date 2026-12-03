"""Tool group workspace.github: native "blocked by" link writes."""

import logging
import re
from typing import TYPE_CHECKING, Annotated, NamedTuple

from mcp_coder_utils.log_utils import log_function_call
from mcp_coder_utils.tool_spec import ToolSink, tool_spec
from pydantic import Field

from mcp_workspace.toolset._context import WorkspaceContext
from mcp_workspace.toolset._github_common import (
    api_error,
    issue_manager,
    ref_suffix,
    reference_name_text,
    repo_access_error,
)
from mcp_workspace.utils.repo_identifier import RepoIdentifier

if TYPE_CHECKING:
    # Type-only: does not execute, so PyGithub stays off the startup import path
    from mcp_workspace.github_operations.issues import IssueManager

logger = logging.getLogger(__name__)

_NUMBER = re.compile(r"^#?(\d+)$")
_REPO_REF = re.compile(r"^([\w.-]+)/([\w.-]+)#(\d+)$")
_ISSUE_URL = re.compile(
    r"^https://([^/?#]+)/([^/?#]+)/([^/?#]+)/issues/(\d+)/?(?:[?#].*)?$"
)

_BLOCKER_TEXT = (
    "The blocking issue: N or #N (same repository as number), owner/repo#N, or "
    "an issue URL on the same GitHub host. The repository must be the workspace "
    "repository or a reference project's."
)


class ParsedBlocker(NamedTuple):
    """A blocker argument split into its parts."""

    hostname: str | None
    """Host of the URL form; None for every other form."""
    full_name: str | None
    """"owner/repo"; None for N / #N, which mean the blocked issue's repo."""
    number: int
    """The blocker's issue number."""


def parse_blocker(blocker: int | str) -> ParsedBlocker:
    """Parse a blocker given as N, #N, owner/repo#N or an issue URL.

    Args:
        blocker: The tool's blocker argument.

    Returns:
        The parsed blocker.

    Raises:
        ValueError: If the value matches no accepted form (a pull request URL
            included) or its number is not positive.
    """
    hostname: str | None = None
    full_name: str | None = None
    number = 0
    # bool is an int subclass; True must not mean issue #1
    if isinstance(blocker, int) and not isinstance(blocker, bool):
        number = blocker
    elif isinstance(blocker, str):
        text = blocker.strip()
        if match := _NUMBER.match(text):
            number = int(match.group(1))
        elif match := _REPO_REF.match(text):
            full_name = f"{match.group(1)}/{match.group(2)}"
            number = int(match.group(3))
        elif match := _ISSUE_URL.match(text):
            hostname = match.group(1)
            full_name = f"{match.group(2)}/{match.group(3)}"
            number = int(match.group(4))
    if number <= 0:
        raise ValueError(
            f"invalid blocker '{blocker}': expected N, #N, owner/repo#N or an issue URL"
        )
    return ParsedBlocker(hostname, full_name, number)


def _repo_key(ident: RepoIdentifier) -> tuple[str, str]:
    """Key a repository by host and name, lowercased.

    Args:
        ident: The repository.

    Returns:
        (hostname, "owner/repo"), both lowercased. The host is part of the key
        because issue ids are per GitHub instance.
    """
    return ident.hostname.lower(), ident.full_name.lower()


def _allowed_repos(
    ctx: WorkspaceContext, own: RepoIdentifier, reference_name: str | None
) -> tuple[dict[tuple[str, str], str | None], list[str]]:
    """Map the repositories a blocker may live in to the manager that reads them.

    Args:
        ctx: Context holding the project directory and reference projects.
        own: Repository of the blocked issue.
        reference_name: Reference project of the blocked issue, or None for
            the workspace.

    Returns:
        ({(hostname, owner/repo): reference project name, or None for the
        workspace}, notes on the repositories that could not be identified).
    """
    allowed: dict[tuple[str, str], str | None] = {}
    notes: list[str] = []
    workspace: RepoIdentifier | None = own
    if reference_name is not None:
        # Lazy import: keeps GitPython off the server startup import path
        from mcp_workspace.git_operations.remotes import get_repository_identifier

        try:
            workspace = get_repository_identifier(ctx.project_dir)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.debug("Workspace remote lookup failed", exc_info=True)
            workspace = None
    if workspace is None:
        notes.append("workspace (no GitHub origin)")
    else:
        allowed[_repo_key(workspace)] = None
    for name, project in ctx.reference_projects.items():
        ident: RepoIdentifier | None = None
        if project.url:
            try:
                ident = RepoIdentifier.from_repo_url(project.url)
            except ValueError:
                logger.debug("Reference project URL not parseable", exc_info=True)
        if ident is None:
            notes.append(f"reference project '{name}' (no URL)")
            continue
        # setdefault: a reference project of the workspace repo keeps the
        # workspace manager
        allowed.setdefault(_repo_key(ident), name)
    return allowed, notes


def _blocker_manager(
    ctx: WorkspaceContext,
    manager: "IssueManager",
    parsed: ParsedBlocker,
    reference_name: str | None,
) -> "IssueManager | str":
    """Find the manager of the blocker's repository.

    Same-repo forms return ``manager`` itself without reading its identity.

    Args:
        ctx: Context holding the project directory and reference projects.
        manager: Manager of the blocked issue's repository.
        parsed: The parsed blocker.
        reference_name: Reference project of the blocked issue, or None.

    Returns:
        The blocker's manager, or the error text (without the reference
        suffix) when the blocker's repository is not allowed.

    Raises:
        ValueError: If the allowed repository's manager cannot be constructed.
    """  # noqa: DOC502 - propagated from issue_manager()
    if parsed.full_name is None:
        return manager
    own = manager.repo_identifier
    host = parsed.hostname or own.hostname
    if host.lower() != own.hostname.lower():
        return f"Error: blocker URL host {host} differs from the issue's host {own.hostname}"
    key = (host.lower(), parsed.full_name.lower())
    if key == _repo_key(own):
        return manager
    allowed, notes = _allowed_repos(ctx, own, reference_name)
    if key not in allowed:
        names = ", ".join(full_name for _, full_name in allowed)
        unmatched = f"; can't match: {', '.join(notes)}" if notes else ""
        return (
            f"Error: blocker repo {host}/{parsed.full_name} is not allowed; "
            f"allowed: {names}{unmatched}"
        )
    return issue_manager(ctx, allowed[key])


def _blocked_by_write(
    ctx: WorkspaceContext,
    number: int,
    blocker: int | str,
    remove: bool,
    reference_name: str | None,
) -> str:
    """Add or remove a "blocked by" link and render the outcome.

    Args:
        ctx: Context holding the project directory and reference projects.
        number: The blocked issue.
        blocker: The blocker, in any form parse_blocker accepts.
        remove: Remove the link when True, add it when False.
        reference_name: Reference project of the blocked issue, or None for
            the workspace.

    Returns:
        The reply line, or error message string.
    """
    # Lazy imports: keep PyGithub off the server startup import path
    from mcp_workspace.github_operations import GithubException, RetryError
    from mcp_workspace.github_operations.formatters import format_dependency_ref

    suffix = ref_suffix(reference_name)
    if number <= 0:
        return f"Error: invalid issue number: {number}{suffix}"
    try:
        parsed = parse_blocker(blocker)
    except ValueError as exc:
        return f"Error: {exc}{suffix}"
    try:
        manager = issue_manager(ctx, reference_name)
    except ValueError as exc:
        # No suffix: the message already names the reference project
        return f"Error: {exc}"
    try:
        blocker_mgr = _blocker_manager(ctx, manager, parsed, reference_name)
        if isinstance(blocker_mgr, str):
            return f"{blocker_mgr}{suffix}"
        # Same manager means same repository, so equal numbers are one issue
        if blocker_mgr is manager and parsed.number == number:
            return f"Error: an issue cannot block itself{suffix}"
        link = manager.write_blocked_by(number, blocker_mgr, parsed.number, remove)
        if link is None:
            return repo_access_error(manager)
        ref = format_dependency_ref(link.blocker, link.repo_full_name)
        count = (
            ""
            if link.open_blockers is None
            else f" (open blockers: {link.open_blockers}, may lag)"
        )
        if remove:
            return f"Removed blocker {ref} from #{number} — {link.url}{count}"
        return f"Marked #{number} as blocked by {ref} — {link.url}{count}"
    except (GithubException, RetryError, ValueError) as exc:
        return api_error(exc, reference_name)


def register(sink: ToolSink, ctx: WorkspaceContext) -> None:
    """Register the workspace.github "blocked by" tools, bound to ctx.

    Args:
        sink: Receives one ToolSpec per tool.
        ctx: Settings and state the tools are bound to.
    """

    @log_function_call
    def github_issue_blocked_by_add(
        number: Annotated[
            int, Field(description="The issue to mark as blocked (must be positive)")
        ],
        blocker: Annotated[int | str, Field(description=_BLOCKER_TEXT)],
        reference_name: Annotated[
            str | None,
            Field(description=reference_name_text("`number` refers to an issue in")),
        ] = None,
    ) -> str:
        """Mark an issue as blocked by another issue. This writes to GitHub.

        To mark A as blocking B, call `github_issue_blocked_by_add(B, A)`.

        `blocker` forms: `N` or `#N` (same repository as `number`),
        `owner/repo#N`, or an issue URL `https://<host>/owner/repo/issues/N` on
        the same host as `number` (a trailing `/`, `#fragment` or `?query` is
        tolerated). Pull request URLs and other hosts are rejected. The blocker
        may live in the workspace repository or a reference project's
        repository. A link that already exists is an error.

        Returns:
            "Marked #<number> as blocked by <ref> — <url> (open blockers: <N>,
            may lag)", or error message string. <ref> is `#N` in the blocked
            issue's repository, `owner/repo#N` otherwise. The count is omitted
            when it could not be read.
        """
        return _blocked_by_write(ctx, number, blocker, False, reference_name)

    @log_function_call
    def github_issue_blocked_by_remove(
        number: Annotated[
            int, Field(description="The blocked issue (must be positive)")
        ],
        blocker: Annotated[int | str, Field(description=_BLOCKER_TEXT)],
        reference_name: Annotated[
            str | None,
            Field(description=reference_name_text("`number` refers to an issue in")),
        ] = None,
    ) -> str:
        """Remove a "blocked by" link from an issue. This writes to GitHub.

        To stop A blocking B, call `github_issue_blocked_by_remove(B, A)`.

        `blocker` forms: `N` or `#N` (same repository as `number`),
        `owner/repo#N`, or an issue URL `https://<host>/owner/repo/issues/N` on
        the same host as `number` (a trailing `/`, `#fragment` or `?query` is
        tolerated). Pull request URLs and other hosts are rejected. The blocker
        may live in the workspace repository or a reference project's
        repository. Removing a link that does not exist is an error.

        Returns:
            "Removed blocker <ref> from #<number> — <url> (open blockers: <N>,
            may lag)", or error message string. <ref> is `#N` in the blocked
            issue's repository, `owner/repo#N` otherwise. The count is omitted
            when it could not be read.
        """
        return _blocked_by_write(ctx, number, blocker, True, reference_name)

    for fn in (github_issue_blocked_by_add, github_issue_blocked_by_remove):
        sink.add(tool_spec(fn, group="workspace.github", read_only=False))
