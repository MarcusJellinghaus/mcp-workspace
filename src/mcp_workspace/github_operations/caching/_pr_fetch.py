"""Parse, fetch and validate helpers for ``PullRequestCache``; undecorated, errors propagate."""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict

from github.GithubException import BadAttributeException
from github.PullRequest import PullRequest
from github.Repository import Repository

from mcp_workspace.utils.timezone_utils import parse_iso_timestamp

from ..ci_results_manager import CIStatusData, RunData, aggregate_conclusion
from ..pr_types import AlertsResult, PRFeedback
from ..trust import normalize_author_association


class OpenPullRequest(TypedDict):
    """One open PR from the list endpoint (no lazy-loaded fields)."""

    number: int
    head_branch: str
    head_sha: str
    head_label: str  # "<owner>:<branch>"
    base_branch: str
    updated_at: str | None
    user: str | None
    author_association: str
    draft: bool
    title: NotRequired[str]
    html_url: NotRequired[str]
    assignees: NotRequired[list[str]]  # logins
    requested_reviewers: NotRequired[list[str]]  # user logins; pending requests only


# Keys a loaded snapshot's PRs must have to be reused.
_LIST_FIELDS = ("title", "html_url", "assignees", "requested_reviewers")


def _logins(pr: PullRequest, name: str) -> list[str]:
    """Return the logins of a user-list property; [] if missing or null.

    Each list is read on its own, so a null ``assignees`` does not stop
    ``requested_reviewers`` from being parsed.
    """
    try:
        users = getattr(pr, name, None) or []
    except BadAttributeException:  # null list on a real PullRequest
        return []
    return [u.login for u in users]


def _parse_pr(pr: PullRequest) -> OpenPullRequest:
    """Parse a pull-request-simple list item field by field.

    Reads only list-item properties. Never touches ``mergeable*`` / ``merged``
    or ``raw_data``, which would complete the object with one GET per PR.

    Args:
        pr: A PR item from the open-PR list.

    Returns:
        The parsed open PR.
    """
    return OpenPullRequest(
        number=pr.number,
        head_branch=pr.head.ref,
        head_sha=pr.head.sha,
        head_label=pr.head.label,
        base_branch=pr.base.ref,
        updated_at=pr.updated_at.isoformat() if pr.updated_at else None,
        user=pr.user.login if pr.user else None,
        author_association=normalize_author_association(pr.author_association)
        or "NONE",
        draft=bool(pr.draft),
        title=getattr(pr, "title", None) or "",
        html_url=getattr(pr, "html_url", None) or "",
        assignees=_logins(pr, "assignees"),
        requested_reviewers=_logins(pr, "requested_reviewers"),
    )


def _fetch_open_prs(repo: Repository) -> list[OpenPullRequest]:
    """Fetch every page of open PRs. Undecorated: all errors propagate.

    Args:
        repo: Repository to list open PRs of.

    Returns:
        All open PRs of the repository.
    """
    return [_parse_pr(pr) for pr in repo.get_pulls(state="open")]


def _fetch_ci_status(
    repo: Repository, head_sha: str, branch: str
) -> tuple[CIStatusData, bool]:
    """Fetch the aggregate CI status of a commit, without jobs.

    Undecorated: all errors propagate.

    Returns:
        ``(status, final)`` — ``final`` is True only if there are runs and
        every run is ``completed``. ``aggregate_conclusion`` already reports
        ``("failure", "completed")`` while other runs are still going, so its
        status cannot decide finality.
    """
    runs: list[Any] = list(repo.get_workflow_runs(head_sha=head_sha)[:25])
    if not runs:
        return CIStatusData(run={}, jobs=[]), False  # type: ignore[typeddict-item]
    conclusion, status = aggregate_conclusion(runs)
    first = runs[0]
    run_data: RunData = {
        "run_ids": [r.id for r in runs],
        "status": status,
        "conclusion": conclusion,
        "workflow_name": first.name,
        "event": first.event,
        "workflow_path": first.path,
        "branch": branch,
        "commit_sha": head_sha,
        "created_at": first.created_at.isoformat() if first.created_at else "",
        "url": first.html_url,
    }
    final = all(r.status == "completed" for r in runs)
    return CIStatusData(run=run_data, jobs=[]), final


def _mergeable_problem(state: str | None) -> bool:
    """Return True if the merge state is ``blocked``."""
    return state == "blocked"


def _alerts_problem(result: AlertsResult) -> bool:
    """Return True if a final result has open alerts (a 403/404 skip has none)."""
    return result["final"] and bool(result["alerts"])


def _feedback_problem(feedback: PRFeedback) -> bool:
    """Return True if there are unresolved threads or standing change requests."""
    return bool(feedback["unresolved_threads"] or feedback["changes_requested"])


def _valid_snapshot(value: Any) -> dict[str, Any] | None:
    """Return the snapshot if it is well-shaped, else None."""
    if not isinstance(value, dict):
        return None
    fetched_at = value.get("fetched_at")
    prs = value.get("prs")
    base_tips = value.get("base_tips")
    if not (
        isinstance(fetched_at, str)
        and isinstance(prs, dict)
        and isinstance(base_tips, dict)
    ):
        return None
    try:
        parse_iso_timestamp(fetched_at)
    except ValueError:
        return None
    return {
        "fetched_at": fetched_at,
        "prs": {k: v for k, v in prs.items() if isinstance(v, dict)},
        "base_tips": {k: v for k, v in base_tips.items() if isinstance(v, str)},
    }


def _valid_results(value: Any) -> dict[str, dict[str, Any]]:
    """Return the per-PR result slots that are well-shaped."""
    if not isinstance(value, dict):
        return {}
    return {
        key: {s: e for s, e in slots.items() if isinstance(e, dict)}
        for key, slots in value.items()
        if isinstance(slots, dict)
    }
