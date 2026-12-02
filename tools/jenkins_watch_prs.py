"""PR check for tools/jenkins_watch.py list mode (--issues); --issue never uses it.

Each repo read also checks the PR of every entry at a ``bots_follow_up`` status
label (status-10:pr-created), which otherwise never ends the watch. The route is
the coordinator's: ``BranchLookupCache.lookup(issue)`` gives the issue's branch,
``PullRequestCache.find_pr(branch)`` its open PR. Once a PR is remembered, its
branch is checked directly; a PR gone from the open list is read once per
FOLLOW_UP_SECONDS while it stays gone.

Results, stored on the entry as a verdict that replaces a keep-watching decision:

- remembered PR merged: ``done``, ``merged #<pr> into <base>``
- remembered PR closed unmerged: ``your-turn``, ``<label> (PR #<n> closed)``
- no open PR on two reads >= FOLLOW_UP_SECONDS apart: ``your-turn``,
  ``<label> (no open PR)``; a branch whose name doesn't start with the issue
  number counts as no open PR
- ``ambiguous`` lookup on two such reads: ``your-turn``,
  ``<label> (PR lookup ambiguous)``

A failed PR read (not a rate limit) prints ``<entry> PR check failed: <error>``
once and ``<entry> PR check works again`` on recovery; it is retried every read
and leaves the remembered state alone. A rate limit raises GitHubReadError, so the
whole repo read fails. Never import jenkins_watch or jenkins_watch_issues here:
jenkins_watch_issues imports this module.
"""

import re
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Protocol

# Sibling scripts in tools/; resolved at runtime via sys.path[0].
from jenkins_watch_labels import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    GitHubReadError,
    IssueRead,
    Labels,
    status_labels,
)

from mcp_coder.mcp_workspace_github import (
    BranchLookupCache,
    IssueBranchManager,
    PullRequestCache,
    PullRequestManager,
    create_empty_issue_data,
)
from mcp_coder.workflow_utils.rate_limit import as_rate_limit

# mcp-workspace's DUPLICATE_PROTECTION_SECONDS (mcp_workspace/constants.py): an open-PR
# snapshot younger than this is reused, so two reads this far apart see a fresh one.
FOLLOW_UP_SECONDS = 60
NO_PR = "no open PR"
AMBIGUOUS = "PR lookup ambiguous"


@dataclass
class PrState:
    """What the PR check remembers about one entry for the run."""

    number: int | None = None  # remembered open PR
    branch: str | None = None  # its head branch (find_pr looks up by branch)
    pending: tuple[str, float] | None = None  # (NO_PR | AMBIGUOUS, first seen)
    verdict: tuple[str, str] | None = None  # (result, detail) for check_labels
    failing: bool = False  # "PR check failed" printed, not yet recovered
    # When the PR, gone from the open list, was last read still open; re-read
    # after FOLLOW_UP_SECONDS so a merge while it stays gone still ends the watch.
    read_open: float | None = None


class Watched(Protocol):
    """The Entry fields the check uses (avoids importing jenkins_watch_issues)."""

    name: str
    issue: int
    pr: PrState


def follow_up_label(labels: Labels, names: list[str]) -> str | None:
    """Return the issue's status label if the bots only follow up on it.

    Args:
        labels: Result of load_labels
        names: Label names on the issue

    Returns:
        The single status label when it has ``bots_follow_up``, else None
    """
    status = status_labels(names)
    if len(status) != 1:
        return None
    entry = labels.workflow.get(status[0], {})
    return str(status[0]) if entry.get("bots_follow_up") else None


def head_matches(issue: int, branch: str) -> bool:
    """Return whether a head branch belongs to the issue.

    Args:
        issue: Issue number
        branch: Head branch name

    Returns:
        True when the name, or its part after a ``/``, starts with
        ``<issue>-`` or ``<issue>_``
    """
    return re.search(rf"(^|/){issue}[-_]", branch) is not None


def _failed(entry: Watched, exc: Exception, lines: list[str]) -> None:
    """Report a failed PR check once; a rate limit fails the whole read.

    Args:
        entry: The entry whose check failed
        exc: The exception
        lines: Output lines, appended to

    Raises:
        GitHubReadError: When exc is a GitHub rate limit
    """
    rate = as_rate_limit(exc)
    if rate is not None:
        raise GitHubReadError(f"PR check: {rate}") from exc
    if not entry.pr.failing:
        lines.append(f"{entry.name} PR check failed: {str(exc) or type(exc).__name__}")
        entry.pr.failing = True


def _verdict(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    entry: Watched,
    read: IssueRead,
    label: str,
    branches: BranchLookupCache,
    prs: PullRequestCache,
    manager: PullRequestManager,
    now: float,
) -> tuple[str, str] | None:
    """Resolve or re-check one entry's PR and update its state.

    Args:
        entry: An entry at a bots_follow_up label
        read: The entry's issue read
        label: That label
        branches: Branch lookup cache of the repo
        prs: Open-PR cache of the repo
        manager: PR manager of the repo
        now: Monotonic time of this read

    Returns:
        (result, detail) when the PR ends the watch, else None

    Raises:
        RuntimeError: When the remembered PR can't be read
    """
    state = entry.pr
    if state.branch and state.number is not None:
        pr = prs.find_pr(state.branch)
        if pr and pr["number"] == state.number:
            state.pending = None
            state.read_open = None
            return None
        if state.read_open is not None and now - state.read_open < FOLLOW_UP_SECONDS:
            return None  # read once per interval while it is gone from the open list
        data = manager.get_pull_request(state.number)
        if not data:
            raise RuntimeError(f"PR #{state.number} not readable")
        if data["merged"]:
            return "done", f"merged #{state.number} into {data['base_branch']}"
        if data["state"] == "closed":
            return "your-turn", f"{label} (PR #{state.number} closed)"
        state.read_open = now
        return None
    issue = create_empty_issue_data()
    issue["number"] = entry.issue
    issue["updated_at"] = read.updated_at.isoformat() if read.updated_at else None
    found = branches.lookup(issue)
    kind = AMBIGUOUS if found.status == "ambiguous" else None
    if kind is None:
        pr = (
            prs.find_pr(found.branch)
            if found.status == "found"
            and found.branch
            and head_matches(entry.issue, found.branch)
            else None
        )
        if pr is None:
            kind = NO_PR
        else:
            state.number, state.branch, state.pending = (
                pr["number"],
                pr["head_branch"],
                None,
            )
            return None
    if not state.pending or state.pending[0] != kind:
        state.pending = (kind, now)
        return None
    if now - state.pending[1] >= FOLLOW_UP_SECONDS:
        return "your-turn", f"{label} ({kind})"
    return None


def check_prs(
    url: str,
    entries: Sequence[Watched],
    reads: Mapping[int, IssueRead | None],
    labels: Labels,
    now: float,
) -> list[str]:
    """Check the PRs of the entries at a bots_follow_up label.

    Entries off such a label lose their stored verdict, pending time and failing
    flag. Both caches are loaded once per call; each one that loaded is saved at
    the end, also after a failure.

    Args:
        url: The repo's GitHub URL
        entries: The entries to check; their ``pr`` state is updated
        reads: Issue number -> this read's IssueRead, None when not read
        labels: Result of load_labels
        now: Monotonic time of this read

    Returns:
        Output lines (``PR check failed`` / ``PR check works again``), without
        timestamps
    """  # noqa: DOC502  # GitHubReadError on a rate limit, raised in _failed
    due: list[tuple[Watched, IssueRead, str]] = []
    for entry in entries:
        read = reads.get(entry.issue)
        if read is None:
            continue
        label = None if read.closed else follow_up_label(labels, read.names)
        if label is None:
            entry.pr.verdict = None
            entry.pr.pending = None
            entry.pr.failing = False
        else:
            due.append((entry, read, label))
    if not due:
        return []
    lines: list[str] = []
    branches: BranchLookupCache | None = None
    prs: PullRequestCache | None = None
    try:
        try:
            branches = BranchLookupCache.load(IssueBranchManager(repo_url=url))
            manager = PullRequestManager(repo_url=url)
            prs = PullRequestCache.load(manager)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            for entry, _, _ in due:
                _failed(entry, exc, lines)
            return lines
        for entry, read, label in due:
            try:
                verdict = _verdict(entry, read, label, branches, prs, manager, now)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                _failed(entry, exc, lines)
                continue
            if entry.pr.failing:
                lines.append(f"{entry.name} PR check works again")
                entry.pr.failing = False
            entry.pr.verdict = verdict
    finally:
        if branches is not None:
            with suppress(Exception):
                branches.save()
        if prs is not None:
            with suppress(Exception):
                prs.save()
    return lines


def pr_decision(
    labels: Labels,
    status: list[str],
    decision: tuple[str | None, str],
    state: PrState,
) -> tuple[str | None, str]:
    """Apply the stored PR verdict to decide()'s result.

    Args:
        labels: Result of load_labels
        status: The issue's status labels
        decision: Result of decide()
        state: The entry's PR state

    Returns:
        The stored verdict where decide() keeps watching on a bots_follow_up
        label; else decision unchanged (closed, ignore and merged labels win)
    """
    if (
        decision[0] is None
        and state.verdict is not None
        and follow_up_label(labels, status) is not None
    ):
        return state.verdict
    return decision
