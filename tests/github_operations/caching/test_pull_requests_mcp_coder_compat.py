"""PullRequestCache against the fake requester shape of mcp_coder's warm-cache test.

mcp_coder answers every workflow-run request from one ``MagicMock`` requester,
and ``get_workflow_runs`` returns a real ``PaginatedList`` over it. The cache
must stay warm under that fake: no per-PR run listing on the second pass.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from github.PaginatedList import PaginatedList
from github.WorkflowRun import WorkflowRun

from mcp_workspace.github_operations import _pr_feedback_sources
from mcp_workspace.github_operations.caching._pr_fetch import _fetch_ci_status
from mcp_workspace.github_operations.caching.pull_requests import PullRequestCache

from ._pr_cache_test_helpers import (
    _REPO,
    _age_snapshot,
    _issue,
    _open_pr,
    _pr_list_item,
    _read,
)

_NUMBERS = (1, 2, 3)
# Fixed, never now(): the second pass's run listing must match the first.
_RUN_UPDATED_AT = "2026-10-27T09:05:00Z"


def _run_payload(number: int) -> dict[str, object]:
    """JSON of a completed, successful workflow run on PR ``number``'s head."""
    return {
        "id": number,
        "name": "CI",
        "head_branch": f"{number}-x",
        "head_sha": f"sha{number}",
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "success",
        "event": "pull_request",
        "path": ".github/workflows/ci.yml",
        "created_at": "2026-10-27T09:00:00Z",
        "updated_at": _RUN_UPDATED_AT,
        "url": f"https://api.github.com/repos/o/r/actions/runs/{number}",
        "html_url": f"https://github.com/o/r/actions/runs/{number}",
    }


# Run 4 has no open PR: a branch without one, for branch_ci_status.
_RUNS = [_run_payload(n) for n in (*_NUMBERS, 4)]


def _fake_requester() -> MagicMock:
    """A requester answering per-PR and repo-wide run listings from ``_RUNS``."""
    requester = MagicMock()
    requester.per_page = 30
    requester.is_not_lazy = False
    filters = (
        ("head_sha", "head_sha"),
        ("status", "status"),
        ("branch", "head_branch"),
    )

    def request(
        verb: str,
        url: str,
        parameters: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
        **kwargs: object,
    ) -> tuple[dict[str, str], dict[str, object]]:
        del verb, headers, kwargs
        if "actions/runs" not in url:
            raise AssertionError(f"unexpected request {url}")
        params = parameters or {}
        runs = [
            run
            for run in _RUNS
            if all(
                str(params[key]) == str(run[field])
                for key, field in filters
                if key in params
            )
        ]
        return {}, {"total_count": len(runs), "workflow_runs": runs}

    requester.requestJsonAndCheck.side_effect = request
    return requester


def _head_sha_listings(repo: MagicMock) -> int:
    return sum("head_sha" in c.kwargs for c in repo.get_workflow_runs.call_args_list)


def _branch_listings(repo: MagicMock) -> int:
    return sum("branch" in c.kwargs for c in repo.get_workflow_runs.call_args_list)


def _fake_repo() -> MagicMock:
    """A repo whose ``get_workflow_runs`` pages through the fake requester."""
    repo = MagicMock()
    repo.get_pulls.return_value = [_pr_list_item(n) for n in _NUMBERS]
    requester = _fake_requester()
    repo.url = "https://api.github.com/repos/o/r"
    repo.requester = requester

    def get_workflow_runs(*_args: Any, **kwargs: Any) -> PaginatedList[WorkflowRun]:
        return PaginatedList(
            WorkflowRun,
            requester,
            f"{repo.url}/actions/runs",
            dict(kwargs),
            list_item="workflow_runs",
        )

    repo.get_workflow_runs.side_effect = get_workflow_runs
    return repo


def test_branch_ci_warm_second_call_makes_no_branch_listing() -> None:
    repo = _fake_repo()
    pr_manager = MagicMock()
    pr_manager.repo_identifier = _REPO
    pr_manager._get_repository.return_value = repo

    def branch_pass() -> None:
        cache = PullRequestCache.load(pr_manager)
        status = cache.branch_ci_status("4-x")
        assert status["run"]["conclusion"] == "success"
        assert status["run"]["commit_sha"] == "sha4"
        cache.save()

    branch_pass()
    assert _branch_listings(repo) == 1

    _age_snapshot()
    repo.reset_mock()

    branch_pass()

    assert _branch_listings(repo) == 0


def _pr_manager(repo: MagicMock) -> MagicMock:
    pr_manager = MagicMock()
    pr_manager.repo_identifier = _REPO
    pr_manager._get_repository.return_value = repo
    return pr_manager


def test_pr_head_without_runs() -> None:
    """A PR head with no runs is "no runs", not final, and is not stored."""
    pr_manager = _pr_manager(_fake_repo())
    cache = PullRequestCache.load(pr_manager)
    pr, issue = _open_pr(6), _issue(6)

    assert cache.ci_status(pr, issue) == {"run": {}, "jobs": []}
    assert cache.alerts(pr, issue) == {"alerts": [], "skipped": None, "final": False}
    cache.save()

    slots = _read().get("results", {}).get("6", {})
    assert "ci" not in slots
    assert "alerts" not in slots


def test_branch_without_runs_stored_and_reused() -> None:
    """A branch with no runs is stored as "no runs" and not listed again."""
    repo = _fake_repo()
    pr_manager = _pr_manager(repo)

    def branch_pass() -> None:
        cache = PullRequestCache.load(pr_manager)
        assert cache.branch_ci_status("6-x") == {"run": {}, "jobs": []}
        cache.save()

    branch_pass()
    assert _branch_listings(repo) == 1

    _age_snapshot()
    repo.reset_mock()

    branch_pass()

    assert _branch_listings(repo) == 0


@pytest.mark.parametrize("head_sha", ["sha1", None], ids=["head-sha", "branch"])
def test_later_empty_page_does_not_raise(head_sha: str | None) -> None:
    """An empty page after the first one ends the run listing cleanly."""
    url = "https://api.github.com/repos/o/r/actions/runs"
    requester = MagicMock()
    requester.per_page = 30
    requester.is_not_lazy = False

    def request(
        verb: str,
        url: str,
        parameters: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
        **kwargs: object,
    ) -> tuple[dict[str, str], dict[str, object]]:
        del verb, parameters, headers, kwargs
        if "page=2" in url:
            return {}, {"total_count": 1, "workflow_runs": []}
        return (
            {"link": f'<{url}?page=2>; rel="next"'},
            {"total_count": 1, "workflow_runs": [_run_payload(1)]},
        )

    requester.requestJsonAndCheck.side_effect = request
    repo = MagicMock()
    repo.get_workflow_runs.side_effect = lambda **kw: PaginatedList(
        WorkflowRun, requester, url, dict(kw), list_item="workflow_runs"
    )

    status, final = _fetch_ci_status(repo, head_sha, "1-x")

    assert status["run"]["run_ids"] == [1]
    assert final is True
    urls = [c.args[1] for c in requester.requestJsonAndCheck.call_args_list]
    assert len(urls) == 2
    assert "page=2" in urls[1]


def test_warm_second_pass_makes_no_per_pr_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _fake_repo()
    requester = repo.requester

    pr_manager = MagicMock()
    pr_manager.repo_identifier = _REPO
    pr_manager._get_repository.return_value = repo
    fetch_alerts = MagicMock(return_value=[])
    monkeypatch.setattr(
        _pr_feedback_sources, "fetch_code_scanning_alerts", fetch_alerts
    )

    def full_pass() -> None:
        cache = PullRequestCache.load(pr_manager)
        for n in _NUMBERS:
            pr = cache.find_pr(f"{n}-x")
            assert pr is not None
            assert cache.ci_status(pr, _issue(n))["run"]["conclusion"] == "success"
            assert cache.alerts(pr, _issue(n))["final"] is True
        cache.save()

    full_pass()
    assert _head_sha_listings(repo) == 3
    assert fetch_alerts.call_count == 3

    _age_snapshot()
    repo.reset_mock()
    requester.reset_mock()
    fetch_alerts.reset_mock()

    full_pass()

    repo.get_pulls.assert_called_once_with(state="open")
    assert _head_sha_listings(repo) == 0
    fetch_alerts.assert_not_called()
    urls = [c.args[1] for c in requester.requestJsonAndCheck.call_args_list]
    assert len(urls) == 2
    assert all("actions/runs" in url for url in urls)
