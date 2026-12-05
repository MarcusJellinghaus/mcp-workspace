"""Integration test for sub-issue and blocked-by links in the issue cache.

Requires GITHUB_TOKEN and GITHUB_TEST_REPO_URL (or the config file); skipped
otherwise. Links are same-repo only: the CI test repo is the only repository
this test writes to. The autouse ``cache_dir`` fixture keeps the cache file in
``tmp_path``.
"""

import contextlib
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, TypeVar

import pytest
from github import GithubException

from mcp_workspace.github_operations.issues import (
    IssueData,
    IssueManager,
    IssueRefData,
    refresh_issue_in_cache,
)
from mcp_workspace.github_operations.issues._cache_io import (
    _get_cache_file_path,
    _load_cache_file,
)

if TYPE_CHECKING:
    from tests.conftest import GitHubTestSetup

pytestmark = pytest.mark.github_integration

T = TypeVar("T")

_TITLE = "Integration test cache links - safe to close"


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


def _states(refs: list[IssueRefData] | None, repo: str) -> dict[int, str]:
    """Map the same-repo refs' numbers to their states."""
    return {
        ref["number"]: ref["state"]
        for ref in refs or []
        if ref["repo_full_name"].casefold() == repo.casefold()
    }


def _cached_entry(manager: IssueManager, number: int) -> IssueData:
    """Return the cached entry for one issue."""
    path = _get_cache_file_path(manager.repo_identifier)
    return _load_cache_file(path)["issues"][str(number)]


def _has_parent(issue: IssueData | None, repo: str, parent: int) -> bool:
    """Tell whether the issue's parent is ``parent`` in ``repo``."""
    found = issue.get("parent") if issue else None
    return (
        found is not None
        and found["repo"].casefold() == repo.casefold()
        and found["number"] == parent
    )


def test_cache_links_lifecycle(github_test_setup: "GitHubTestSetup") -> None:
    """The cache holds parent, sub-issue and blocked-by links and their states."""
    manager = IssueManager(project_dir=github_test_setup["project_dir"])
    repo_identifier = manager.repo_identifier
    repo = repo_identifier.full_name

    numbers: list[int] = []

    def _create(body: str) -> int:
        number = manager.create_issue(title=_TITLE, body=body)["number"]
        assert number > 0, "issue creation failed"
        numbers.append(number)
        return number

    try:
        p = _create("Parent (P).")
        c1 = _create("Child (C1).")
        c2 = _create("Child (C2).")
        b = _create("Blocker (B).")

        manager.add_sub_issue(p, c1)
        manager.add_sub_issue(p, c2)
        manager.write_blocked_by(c1, manager, b, remove=False)

        # The list payload carries parent_issue_url and sub_issues_summary
        def _listed() -> dict[int, IssueData]:
            # pylint: disable-next=protected-access
            issues = manager._list_issues_no_error_handling(state="open")
            return {issue["number"]: issue for issue in issues}

        _poll(
            _listed,
            lambda by_number: (
                _has_parent(by_number.get(c1), repo, p)
                and p in by_number
                and by_number[p].get("sub_issues_total") == 2
            ),
        )

        refs = manager.list_sub_issue_refs(repo, p)
        listed = {
            ref.number
            for ref in refs
            if ref.repo_full_name.casefold() == repo.casefold()
        }
        assert {c1, c2} <= listed, refs

        refresh_issue_in_cache(repo_identifier, manager, p)

        def _refresh_c1() -> tuple[IssueData | None, IssueData]:
            entry = refresh_issue_in_cache(repo_identifier, manager, c1)
            return entry, _cached_entry(manager, p)

        c1_entry, _ = _poll(
            _refresh_c1,
            lambda value: (
                value[0] is not None
                and b in _states(value[0].get("blocked_by"), repo)
                and {c1, c2} <= set(_states(value[1].get("sub_issues"), repo))
            ),
        )
        assert _has_parent(c1_entry, repo, p), c1_entry

        assert manager.close_issue(c2)["state"] == "closed"

        def _refresh_c2() -> IssueData:
            refresh_issue_in_cache(repo_identifier, manager, c2)
            return _cached_entry(manager, p)

        parent = _poll(
            _refresh_c2,
            lambda entry: _states(entry.get("sub_issues"), repo).get(c2) == "closed",
        )
        states = _states(parent.get("sub_issues"), repo)
        assert states[c1] == "open", parent
        progress = sum(1 for n in (c1, c2) if states[n] == "closed")
        assert progress == 1, parent
    finally:
        for number in numbers:
            # Cleanup must not hide the test's own failure
            with contextlib.suppress(GithubException, OSError):
                manager.close_issue(number)
