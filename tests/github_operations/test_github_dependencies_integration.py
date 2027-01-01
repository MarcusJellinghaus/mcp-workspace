"""Integration tests for the native "blocked by" tools against the test repo.

Requires GITHUB_TOKEN and GITHUB_TEST_REPO_URL (or the config file); skipped
otherwise. Links are same-repo only: the CI test repo is the only repository
these tests write to.
"""

import contextlib
import time
from collections.abc import Callable
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

import pytest
from github import GithubException

from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.issues.cache_dependencies import (
    blocked_search_query,
)
from mcp_workspace.github_operations.search import search_issues_advanced
from mcp_workspace.toolset import tool_specs

if TYPE_CHECKING:
    from tests.conftest import GitHubTestSetup

pytestmark = pytest.mark.github_integration

T = TypeVar("T")

_TITLE = "Integration test blocker - safe to close"


def _tools(project_dir: Path) -> dict[str, Callable[..., Any]]:
    """Return the workspace tools bound to project_dir, by name."""
    return {spec.name: spec.fn for spec in tool_specs(project_dir)}


def _poll(
    fetch: Callable[[], T],
    ok: Callable[[T], bool],
    timeout: float = 60,
    interval: float = 2,
) -> T:
    """Call fetch until ok accepts its value; GitHub's reads lag its writes.

    Raises:
        AssertionError: If the timeout passes first; names the last value.
    """
    deadline = time.monotonic() + timeout
    while True:
        value = fetch()
        if ok(value):
            return value
        if time.monotonic() >= deadline:
            raise AssertionError(f"condition not met after {timeout}s: {value!r}")
        time.sleep(interval)


def _wait_link(
    manager: IssueManager, repo: str, blocked: int, blocker: int, present: bool
) -> None:
    """Wait until blocked's "blocked by" list does (or doesn't) hold blocker.

    The tools pre-check this list, so the next write must see the last one.
    """
    _poll(
        lambda: [
            ref.number
            for ref in manager.list_dependencies(repo, blocked, "blocked_by")
            if ref.repo_full_name.casefold() == repo.casefold()
        ],
        lambda numbers: (blocker in numbers) == present,
    )


def _add_until_count(
    add: Callable[..., str],
    remove: Callable[..., str],
    manager: IssueManager,
    repo: str,
    blocked: int,
    blocker: int,
    expected: int,
) -> str:
    """Add the link until the add reply reports `expected` open blockers.

    The count is read from the write response, which may lag. A reply with
    another count is undone and the link added again, so the poll ends on a
    reply that carries the post-write count.

    Returns:
        The accepted add reply.
    """
    count = f"(open blockers: {expected}, may lag)"

    def _attempt() -> str:
        reply = add(blocked, blocker)
        assert reply.startswith(f"Marked #{blocked} as blocked by #{blocker}"), reply
        _wait_link(manager, repo, blocked, blocker, present=True)
        if count not in reply:
            remove(blocked, blocker)
            _wait_link(manager, repo, blocked, blocker, present=False)
        return reply

    return _poll(_attempt, lambda reply: count in reply)


def test_blocked_by_lifecycle(github_test_setup: "GitHubTestSetup") -> None:
    """Add and remove links in every blocker form, then the error and close paths."""
    project_dir = github_test_setup["project_dir"]
    manager = IssueManager(project_dir=project_dir)
    repo = manager.repo_identifier.full_name
    tools = _tools(project_dir)
    add = tools["github_issue_blocked_by_add"]
    remove = tools["github_issue_blocked_by_remove"]
    view = tools["github_issue_view"]

    blocker = manager.create_issue(title=_TITLE, body="Blocker (A).")
    blocked = manager.create_issue(title=_TITLE, body="Blocked (B).")
    a, b = blocker["number"], blocked["number"]
    assert a > 0 and b > 0, "issue creation failed"
    b_url = blocked["url"]
    try:
        forms: list[int | str] = [
            a,
            f"#{a}",
            f"{repo}#{a}",
            f"{manager.repo_identifier.https_url}/issues/{a}",
        ]
        for form in forms:
            reply = add(b, form)
            assert reply.startswith(f"Marked #{b} as blocked by #{a} — {b_url}"), reply
            _wait_link(manager, repo, b, a, present=True)
            reply = remove(b, form)
            assert reply.startswith(f"Removed blocker #{a} from #{b} — {b_url}"), reply
            _wait_link(manager, repo, b, a, present=False)

        reply = add(b, a)
        assert reply.startswith(f"Marked #{b} as blocked by #{a} — {b_url}"), reply
        _wait_link(manager, repo, b, a, present=True)
        reply = add(b, a)
        assert f"already blocked by #{a}" in reply, reply

        _poll(
            lambda: manager.get_issue_or_raise(b),
            lambda i: i.get("blocked_by_open") == 1,
        )
        view_text = view(b, include_comments=False)
        blocked_line = next(
            (ln for ln in view_text.splitlines() if ln.startswith("Blocked by:")), ""
        )
        assert f"#{a}" in blocked_line, view_text

        reply = remove(b, a)
        assert reply.startswith(f"Removed blocker #{a} from #{b} — {b_url}"), reply
        _wait_link(manager, repo, b, a, present=False)
        reply = remove(b, a)
        assert f"not blocked by #{a}" in reply, reply

        reply = _add_until_count(add, remove, manager, repo, b, a, expected=1)
        assert reply.startswith(f"Marked #{b} as blocked by #{a} — {b_url}"), reply
        assert manager.close_issue(a)["state"] == "closed"
        _poll(
            lambda: manager.get_issue_or_raise(b),
            lambda i: i.get("blocked_by_open") == 0 and i.get("blocked_by_total") == 1,
        )
    finally:
        for number in (a, b):
            # Cleanup must not hide the test's own failure
            with contextlib.suppress(GithubException, OSError):
                manager.close_issue(number)


def test_cache_blocked_query_accepted(github_test_setup: "GitHubTestSetup") -> None:
    """GitHub accepts the cache's exact is:blocked search query (no 422)."""
    manager = IssueManager(project_dir=github_test_setup["project_dir"])
    query = blocked_search_query(manager.repo_identifier)
    results = search_issues_advanced(
        manager._github_client,  # pylint: disable=protected-access
        query,
        None,
        None,
        per_page=100,
    )
    # No assertion on the contents: the search index lags behind writes
    list(islice(results, 100))
    assert isinstance(results.totalCount, int)
