"""Tests for the ``issue`` / ``reference_name`` parameters of check_branch_status."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_workspace.checks.branch_status_target import (
    BranchStatusTarget,
    TargetResolutionError,
)
from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError
from mcp_workspace.reference_projects import ReferenceProject
from tests.conftest import ToolMap

POLL = "mcp_workspace.checks.branch_status_polling.async_poll_branch_status"
RESOLVE = "mcp_workspace.checks.branch_status_target.resolve_branch_status_target"
TOKEN = "mcp_workspace.config.get_github_token"
CURRENT = "mcp_workspace.git_operations.branch_queries.get_current_branch_name"

SIBLING_URL = "https://github.com/owner/sibling"
SUFFIX = " in reference project 'sibling'"

_TARGET = BranchStatusTarget(
    branch="5-feature",
    issue_number=5,
    repo_url=None,
    remote=False,
    label="owner/repo#5",
)


@dataclass
class Mocks:
    """Patched collaborators of the tool body."""

    poll: AsyncMock
    resolve: MagicMock
    token: MagicMock
    current: MagicMock


@pytest.fixture
def mocks() -> Iterator[Mocks]:
    """Patch polling, resolution, token lookup and current-branch read."""
    with (
        patch(POLL, new_callable=AsyncMock, return_value="report") as poll,
        patch(RESOLVE, return_value=_TARGET) as resolve,
        patch(TOKEN, return_value="token") as token,
        patch(CURRENT, return_value="5-feature") as current,
    ):
        yield Mocks(poll=poll, resolve=resolve, token=token, current=current)


@pytest.fixture
def ref_tools(make_tools: Callable[..., ToolMap]) -> ToolMap:
    """Tools with one reference project with a URL and one without."""
    return make_tools(
        reference_projects={
            "sibling": ReferenceProject(
                name="sibling", path=Path("/does/not/exist"), url=SIBLING_URL
            ),
            "nourl": ReferenceProject(
                name="nourl", path=Path("/does/not/exist/2"), url=None
            ),
        }
    )


# --- no arguments -----------------------------------------------------------


@pytest.mark.asyncio
async def test_no_arguments_forwards_unchanged(
    mocks: Mocks, project_dir: Path, ref_tools: ToolMap
) -> None:
    """Without issue/reference_name the poll gets exactly today's arguments."""
    result = await ref_tools["check_branch_status"]()

    assert result == "report"
    mocks.poll.assert_awaited_once_with(
        project_dir,
        max_log_lines=300,
        ci_timeout=300,
        pr_timeout=0,
        fail_on_reviews=False,
    )
    mocks.resolve.assert_not_called()
    mocks.token.assert_not_called()
    mocks.current.assert_not_called()


# --- validation errors ------------------------------------------------------


@pytest.mark.asyncio
async def test_reference_name_without_issue(mocks: Mocks, ref_tools: ToolMap) -> None:
    """reference_name alone is rejected before anything is looked up."""
    result = await ref_tools["check_branch_status"](reference_name="sibling")

    assert result == (
        "Error: reference_name requires issue "
        "(a reference project has no current branch)" + SUFFIX
    )
    mocks.poll.assert_not_awaited()
    mocks.token.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", [0, -1])
async def test_invalid_issue_number(
    mocks: Mocks, ref_tools: ToolMap, issue: int
) -> None:
    """Non-positive issue numbers are rejected."""
    result = await ref_tools["check_branch_status"](issue=issue)

    assert result == f"Error: invalid issue number: {issue}"
    mocks.token.assert_not_called()
    mocks.poll.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_issue_number_reference_suffix(
    mocks: Mocks, ref_tools: ToolMap
) -> None:
    """The invalid-number error names the reference project."""
    result = await ref_tools["check_branch_status"](issue=0, reference_name="sibling")

    assert result == "Error: invalid issue number: 0" + SUFFIX


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reference_name", "suffix"), [(None, ""), ("sibling", SUFFIX)]
)
async def test_no_token(
    mocks: Mocks, ref_tools: ToolMap, reference_name: str | None, suffix: str
) -> None:
    """A missing GitHub token is reported before any GitHub call."""
    mocks.token.return_value = None

    result = await ref_tools["check_branch_status"](
        issue=5, reference_name=reference_name
    )

    assert result == (
        "Error: issue requires a GitHub token "
        "(no GitHub token; set GITHUB_TOKEN or add to config.toml)" + suffix
    )
    mocks.resolve.assert_not_called()
    mocks.poll.assert_not_awaited()


@pytest.mark.asyncio
async def test_unknown_reference_project(mocks: Mocks, ref_tools: ToolMap) -> None:
    """An unknown reference project gives the GitHub tools' error text."""
    result = await ref_tools["check_branch_status"](issue=5, reference_name="nope")

    assert result == "Error: Reference project 'nope' not found"
    mocks.resolve.assert_not_called()


@pytest.mark.asyncio
async def test_reference_project_without_url(mocks: Mocks, ref_tools: ToolMap) -> None:
    """A reference project without a URL gives the GitHub tools' error text."""
    result = await ref_tools["check_branch_status"](issue=5, reference_name="nourl")

    assert result == "Error: Reference project 'nourl' has no URL configured"
    mocks.resolve.assert_not_called()


# --- resolution errors ------------------------------------------------------

_RESOLUTION_ERRORS = [
    TargetResolutionError("could not resolve issue #5: boom"),
    TargetResolutionError(
        "Issue #5 has no linked branch and no open PR that closes it"
    ),
    TargetResolutionError("Issue #5 has several linked branches: 'a', 'b'"),
    TargetResolutionError(
        "Issue #5 has no linked branch and no open PR that closes it; "
        "ignored: PR #7 'old' (closed)"
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("error", _RESOLUTION_ERRORS, ids=str)
@pytest.mark.parametrize(
    ("reference_name", "suffix"), [(None, ""), ("sibling", SUFFIX)]
)
async def test_resolution_error(
    mocks: Mocks,
    ref_tools: ToolMap,
    error: TargetResolutionError,
    reference_name: str | None,
    suffix: str,
) -> None:
    """Resolution errors are rendered as ``Error: <message>`` plus the suffix."""
    mocks.resolve.side_effect = error

    result = await ref_tools["check_branch_status"](
        issue=5, reference_name=reference_name
    )

    assert result == f"Error: {error}{suffix}"
    mocks.poll.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reference_name", "suffix"), [(None, ""), ("sibling", SUFFIX)]
)
async def test_rate_limit(
    mocks: Mocks, ref_tools: ToolMap, reference_name: str | None, suffix: str
) -> None:
    """A rate limit is rendered with its own text, not as ``Error:``."""
    mocks.resolve.side_effect = GitHubRateLimitError("GitHub rate limit hit (core)")

    result = await ref_tools["check_branch_status"](
        issue=5, reference_name=reference_name
    )

    assert result == "GitHub rate limit hit (core)" + suffix
    mocks.poll.assert_not_awaited()


# --- successful resolution --------------------------------------------------


@pytest.mark.asyncio
async def test_workspace_issue(
    mocks: Mocks, project_dir: Path, ref_tools: ToolMap
) -> None:
    """issue=5 resolves with the current branch and polls the target."""
    result = await ref_tools["check_branch_status"](issue=5, ci_timeout=0)

    assert result == "report"
    mocks.current.assert_called_once_with(project_dir)
    mocks.resolve.assert_called_once_with(
        project_dir, 5, current_branch="5-feature", repo_url=None
    )
    mocks.poll.assert_awaited_once_with(
        project_dir,
        max_log_lines=300,
        ci_timeout=0,
        pr_timeout=0,
        fail_on_reviews=False,
        target=_TARGET,
    )


@pytest.mark.asyncio
async def test_reference_issue(
    mocks: Mocks, project_dir: Path, ref_tools: ToolMap
) -> None:
    """A reference project resolves through its URL; no current branch is read."""
    result = await ref_tools["check_branch_status"](issue=5, reference_name="sibling")

    assert result == "report"
    mocks.current.assert_not_called()
    mocks.resolve.assert_called_once_with(
        project_dir, 5, current_branch=None, repo_url=SIBLING_URL
    )
    assert mocks.poll.await_args is not None
    assert mocks.poll.await_args.kwargs["target"] is _TARGET


@pytest.mark.asyncio
async def test_current_branch_failure_means_none(
    mocks: Mocks, project_dir: Path, ref_tools: ToolMap
) -> None:
    """A failing current-branch read resolves with current_branch=None."""
    mocks.current.side_effect = RuntimeError("not a git repo")

    result = await ref_tools["check_branch_status"](issue=5)

    assert result == "report"
    mocks.resolve.assert_called_once_with(
        project_dir, 5, current_branch=None, repo_url=None
    )
