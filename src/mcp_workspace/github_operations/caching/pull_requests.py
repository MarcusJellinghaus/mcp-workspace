"""Disk cache for open pull requests and their fingerprinted results.

One run-scoped object per repo: ``PullRequestCache.load(pr_manager)``, then
query methods (``open_prs()`` returns the snapshot's PR list), then
``save()`` once. Layer 1 is a snapshot of the open-PR list plus base-branch
tip SHAs; within ``DUPLICATE_PROTECTION_SECONDS`` of its ``fetched_at``
neither is re-fetched. On save the newer snapshot wins whole, and results
for PRs not in it are pruned. Snapshot PRs carry title, URL, assignee logins
and requested-reviewer logins from the list payload; a loaded snapshot whose
PRs lack these keys is fetched again even inside the window. The snapshot
also holds run markers (newest workflow-run ``updated_at`` per head SHA and
per branch), listed once per snapshot on the first CI, alerts or branch-CI
call (2 requests).

Layer 2 keeps five result slots per PR (``mergeable_state``, ``ci``,
``alerts``, ``feedback``, ``label_events``). Each entry stores a fingerprint
``fp`` that starts with the issue's ``updated_at`` (the PR's own without an
issue); a hit needs a matching ``fp`` and an unexpired entry. The ``ci`` and
``alerts`` fingerprints include the head SHA's run marker, so a re-run on the
same commit invalidates them. Not-final results are returned but never stored.
Fetch errors propagate without storing anything, except a 403/404 on
code-scanning alerts, which is stored as a skip. ``load(...,
bypass_prs=...)`` ignores the stored results of the given PRs for one run,
replaces them on save, and fetches a new snapshot.

``branch_ci_status`` entries live in a top-level ``branch_ci`` section keyed
by branch, fingerprint = the branch's run marker. ``save()`` merges them
separately from ``results``; only expiry prunes them.

A top-level ``etags`` section holds answers by request URL for conditional
requests (see ``etag``); it is merged per URL and survives new snapshots.
The open-PR list, base tips and both run listings are requested this way, so an
unchanged answer costs no rate limit. The PR list is stored as parsed PRs, and
only if it fits on one page of 100; a run listing is stored reduced to its run
markers. ``bypass_prs`` ignores the stored answers and replaces them.

Problem results (open alerts, unresolved threads or changes requested,
``blocked``, ``unstable`` or ``draft`` merge states) expire after
``PROBLEM_MAX_AGE``, all others after ``MAX_AGE``.
"""

from __future__ import annotations

import logging
import urllib.parse
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any, TypeVar

from github.PullRequest import PullRequest
from github.Repository import Repository

from mcp_workspace.constants import DUPLICATE_PROTECTION_SECONDS
from mcp_workspace.utils.timezone_utils import (
    format_for_cache,
    is_within_duration,
    parse_iso_timestamp,
    utc_now,
)

from .. import _pr_feedback_sources
from ..ci_results_manager import CIStatusData
from ..issues.events_mixin import EventsMixin
from ..issues.types import EventData, IssueData, IssueEventType
from ..pr_types import AlertsResult, PRFeedback
from ._pr_fetch import (
    _LIST_FIELDS,
    OpenPullRequest,
    _alerts_problem,
    _feedback_problem,
    _fetch_ci_status,
    _fetch_open_prs,
    _fetch_run_markers,
    _mergeable_problem,
    _parse_pr,
    _valid_branch_ci,
    _valid_prs,
    _valid_results,
    _valid_snapshot,
)
from ._store import (
    MAX_AGE,
    PROBLEM_MAX_AGE,
    _save_cache_file,
    cache_file_path,
    is_expired,
    load_json,
    new_expiry,
    run_locked,
)
from .errors import GitHubRateLimitError, rate_limit_guard, to_rate_limit_error
from .etag import (
    Convert,
    EtagEntry,
    conditional_get,
    load_section,
    merge_section,
    page_converter,
)

if TYPE_CHECKING:
    from ..pr_manager import PullRequestManager

logger = logging.getLogger(__name__)

__all__ = ["PRS_CACHE_VERSION", "OpenPullRequest", "PullRequestCache"]

PRS_CACHE_VERSION = 1

_SUFFIX = "prs"

_T = TypeVar("_T")


def _fp_root(pr: OpenPullRequest, issue: IssueData | None) -> str | None:
    """Return fingerprint position 0: the issue's ``updated_at``, else the PR's own."""
    return issue["updated_at"] if issue is not None else pr["updated_at"]


def _hit(entry: Any, fp: list[Any], now: datetime) -> bool:
    """Return True for an unexpired entry dict with matching fp."""
    return (
        isinstance(entry, dict) and entry.get("fp") == fp and not is_expired(entry, now)
    )


def _valid_tip(data: Any) -> bool:
    """Return True for a non-empty SHA string."""
    return isinstance(data, str) and bool(data)


def _convert_tip(_headers: dict[str, Any], raw: Any) -> tuple[str, bool] | None:
    """Reduce a branch answer to its tip SHA.

    Returns:
        ``(sha, True)``, or None for another shape.
    """
    commit = raw.get("commit") if isinstance(raw, dict) else None
    sha = commit.get("sha") if isinstance(commit, dict) else None
    return (sha, True) if isinstance(sha, str) and sha else None


class PullRequestCache:
    """Run-scoped cache of open PRs and per-PR results for one repo."""

    def __init__(
        self,
        pr_manager: PullRequestManager,
        data: dict[str, Any],
        *,
        bypass_prs: frozenset[int] = frozenset(),
    ) -> None:
        self._pr_manager = pr_manager
        self.repo_identifier = pr_manager.repo_identifier
        self._path = cache_file_path(self.repo_identifier, _SUFFIX)
        # Result keys are strings; decided once so lookups and fetches stay unchanged.
        self._bypass = frozenset(str(n) for n in bypass_prs)
        self._loaded_snapshot = (
            None if self._bypass else _valid_snapshot(data.get("snapshot"))
        )
        self._loaded_results = {
            key: slots
            for key, slots in _valid_results(data.get("results", {})).items()
            if key not in self._bypass
        }
        self._fetched_results: dict[str, dict[str, Any]] = {}
        # Slots whose stored entry a non-final live fetch superseded; save()
        # removes them from disk too.
        self._dropped_results: dict[str, set[str]] = {}
        # Keyed by branch, so bypass_prs (PR numbers) does not apply.
        self._loaded_branch_ci = _valid_branch_ci(data.get("branch_ci"))
        self._fetched_branch_ci: dict[str, dict[str, Any]] = {}
        self._dropped_branch_ci: set[str] = set()
        self._loaded_etags = (
            {} if self._bypass else load_section(data.get("etags"), utc_now())
        )
        self._etag_updates: dict[str, EtagEntry | None] = {}
        self._snapshot: dict[str, Any] | None = None
        self._snapshot_dirty = False
        self._rate_limited = False
        self._repo: Repository | None = None

    @classmethod
    def load(
        cls,
        pr_manager: PullRequestManager,
        *,
        bypass_prs: frozenset[int] = frozenset(),
    ) -> PullRequestCache:
        """Load the cache file for the manager's repository. Never raises on bad data.

        Args:
            pr_manager: PR manager of the repository to cache results for.
            bypass_prs: PRs whose stored results are ignored and, on save,
                replaced by this run's final results; non-empty also forces a
                new open-PR snapshot.

        Returns:
            A cache seeded with the contents of the file on disk.
        """
        path = cache_file_path(pr_manager.repo_identifier, _SUFFIX)
        return cls(
            pr_manager, load_json(path, PRS_CACHE_VERSION), bypass_prs=bypass_prs
        )

    def find_pr(self, branch: str) -> OpenPullRequest | None:
        """Return the open PR whose head is ``<owner>:<branch>``, else None.

        Raises:
            GitHubRateLimitError: If fetching hit a rate limit; ``save()``
                then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._find_pr, branch)

    def open_prs(self) -> list[OpenPullRequest]:
        """Return the repo's open PRs from this run's snapshot.

        Fetched under the same rules as ``find_pr`` (60 s duplicate protection;
        a non-empty ``bypass_prs`` forces a fetch). A new list of the snapshot's
        dicts, in API order: treat the dicts as read-only.

        Raises:
            GitHubRateLimitError: If fetching hit a rate limit; ``save()``
                then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._open_prs)

    def base_tip(self, base_branch: str) -> str:
        """Return the tip SHA of a base branch, fetched once per snapshot.

        Raises:
            GitHubRateLimitError: If fetching hit a rate limit; ``save()``
                then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._base_tip, base_branch)

    def mergeable_state(
        self, pr: OpenPullRequest, issue: IssueData | None = None
    ) -> str | None:
        """Return the PR's ``mergeable_state``; stored unless ``unknown`` / None.

        Without ``issue`` the fingerprint uses the PR's ``updated_at``.

        Raises:
            GitHubRateLimitError: If fetching hit a rate limit; ``save()``
                then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._mergeable_state, pr, issue)

    def ci_status(
        self, pr: OpenPullRequest, issue: IssueData | None = None
    ) -> CIStatusData:
        """Return the aggregate CI status of the PR head; stored once all runs completed.

        Without ``issue`` the fingerprint uses the PR's ``updated_at``.

        Raises:
            GitHubRateLimitError: If fetching hit a rate limit; ``save()``
                then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._ci_status, pr, issue)

    def branch_ci_status(self, branch: str) -> CIStatusData:
        """Return the aggregate CI status of the branch's newest commit, without jobs.

        Needs no PR. Stored when final or when the branch has no runs; the
        fingerprint is the branch's run marker.

        Raises:
            GitHubRateLimitError: If fetching hit a rate limit; ``save()``
                then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._branch_ci_status, branch)

    def alerts(
        self, pr: OpenPullRequest, issue: IssueData | None = None
    ) -> AlertsResult:
        """Return the PR head's open code-scanning alerts; stored once CI on the head is final.

        Act only on ``final: True``. While any CI run on ``head_sha`` is not completed
        (or there are no runs, or a run is stuck in ``waiting`` / ``action_required``)
        no alerts request is made and ``{"alerts": [], "skipped": None, "final": False}``
        is returned — ``final`` never becomes True for such a head. A 403/404 that is
        not a rate limit is stored as ``skipped``. Without ``issue`` the fingerprint uses
        the PR's ``updated_at``.

        Raises:
            GitHubRateLimitError: If fetching hit a rate limit; ``save()``
                then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._alerts, pr, issue)

    def feedback(
        self, pr: OpenPullRequest, issue: IssueData | None = None
    ) -> PRFeedback:
        """Return PR feedback without alerts; stored unless a section is unavailable.

        Without ``issue`` the fingerprint uses the PR's ``updated_at``.

        Raises:
            GitHubRateLimitError: If fetching (or any feedback section) hit a
                rate limit; ``save()`` then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._feedback, pr, issue)

    def label_events(self, pr: OpenPullRequest, issue: IssueData) -> list[EventData]:
        """Return the issue's ``labeled`` events; always stored.

        Raises:
            GitHubRateLimitError: If fetching hit a rate limit; ``save()``
                then becomes a no-op.
        """  # noqa: DOC502  # other fetch errors propagate unchanged
        return self._guarded(self._label_events, pr, issue)

    def save(self) -> None:
        """Under the cache lock, merge this run's snapshot and results into the file.

        No-op after a rate limit, or when nothing was fetched and ``bypass_prs``
        is empty; a lock failure skips the save with a warning. A PR in
        ``bypass_prs`` keeps only this run's final slots (a slot a concurrent
        run stored for it in between is lost; it is fetched again later).
        """
        if self._rate_limited or not (
            self._snapshot_dirty
            or self._fetched_results
            or self._dropped_results
            or self._fetched_branch_ci
            or self._dropped_branch_ci
            or self._bypass
        ):
            return

        def _merge_and_save() -> bool:
            now = utc_now()
            disk = load_json(self._path, PRS_CACHE_VERSION)
            snapshot = self._merged_snapshot(_valid_snapshot(disk.get("snapshot")))
            if snapshot is None:
                return False

            results: dict[str, dict[str, Any]] = {}
            for key, slots in _valid_results(disk.get("results", {})).items():
                if key in self._bypass:
                    continue
                dropped = self._dropped_results.get(key, set())
                kept = {
                    s: e
                    for s, e in slots.items()
                    if s not in dropped and not is_expired(e, now)
                }
                if kept:
                    results[key] = kept
            for key, slots in self._fetched_results.items():
                results.setdefault(key, {}).update(slots)
            results = {k: v for k, v in results.items() if k in snapshot["prs"]}

            # Branch entries have no PR: neither pruned to the snapshot's PRs
            # nor touched by bypass_prs; only expiry removes them.
            branch_ci = {
                b: e
                for b, e in _valid_branch_ci(disk.get("branch_ci")).items()
                if b not in self._dropped_branch_ci and not is_expired(e, now)
            }
            branch_ci.update(self._fetched_branch_ci)

            return _save_cache_file(
                self._path,
                {
                    "version": PRS_CACHE_VERSION,
                    "snapshot": snapshot,
                    "results": results,
                    "branch_ci": branch_ci,
                    "etags": merge_section(disk.get("etags"), self._etag_updates, now),
                },
            )

        run_locked(self._path, _merge_and_save)

    def _guarded(self, fn: Callable[..., _T], *args: Any) -> _T:
        """Call fn under rate_limit_guard; a rate limit disables ``save()``.

        Args:
            fn: Function to call.
            *args: Positional arguments passed to ``fn``.

        Returns:
            The result of ``fn``.

        Raises:
            GitHubRateLimitError: If ``fn`` hit a rate limit.
        """
        try:
            with rate_limit_guard():
                return fn(*args)
        except GitHubRateLimitError:
            self._rate_limited = True
            raise

    def _repository(self) -> Repository:
        """Return the manager's repository, raising if it is unavailable.

        Raises:
            RuntimeError: If the manager's repository is not accessible.
        """
        if self._repo is None:
            # pylint: disable-next=protected-access
            repo = self._pr_manager._get_repository()
            if repo is None:
                raise RuntimeError(
                    f"Repository {self.repo_identifier.full_name} not accessible"
                )
            self._repo = repo
        return self._repo

    def _conditional(
        self,
        url: str,
        parameters: dict[str, Any] | None,
        *,
        valid: Callable[[Any], bool],
        convert: Convert,
    ) -> Any:
        """Request ``url`` conditionally.

        Returns:
            The data, or None to use the unconditional call.
        """
        return conditional_get(
            self._repository().requester,
            getattr(self._pr_manager, "github_token", None),
            url,
            parameters,
            stored=self._loaded_etags,
            updates=self._etag_updates,
            valid=valid,
            convert=convert,
        )

    def _list_open_prs(self) -> list[OpenPullRequest]:
        """Return the open PRs, requesting the list with an ETag if possible."""
        repo = self._repository()
        prs: list[OpenPullRequest] | None = self._conditional(
            f"{repo.url}/pulls",
            {"state": "open", "per_page": 100},
            valid=_valid_prs,
            convert=page_converter(
                repo.requester,
                PullRequest,
                lambda items: [_parse_pr(pr) for pr in items],
                100,
            ),
        )
        return _fetch_open_prs(repo) if prs is None else prs

    def _snapshot_or_fetch(self) -> dict[str, Any]:
        """Return this run's snapshot, reusing a recent loaded one or fetching."""
        if self._snapshot is not None:
            return self._snapshot
        now = utc_now()
        loaded = self._loaded_snapshot
        # Key presence, not truthiness: empty title / lists are normal values.
        # A snapshot written before the list fields existed is fetched again.
        if (
            loaded
            and is_within_duration(
                parse_iso_timestamp(loaded["fetched_at"]),
                DUPLICATE_PROTECTION_SECONDS,
                now,
            )
            and all(k in pr for pr in loaded["prs"].values() for k in _LIST_FIELDS)
        ):
            self._snapshot = loaded
        else:
            prs = self._list_open_prs()
            self._snapshot = {
                "fetched_at": format_for_cache(now),
                "prs": {str(pr["number"]): pr for pr in prs},
                "base_tips": {},
            }
            self._snapshot_dirty = True
        return self._snapshot

    def _find_pr(self, branch: str) -> OpenPullRequest | None:
        label = f"{self.repo_identifier.owner}:{branch}"
        for pr in self._snapshot_or_fetch()["prs"].values():
            if pr.get("head_label") == label:
                found: OpenPullRequest = pr
                return found
        return None

    def _open_prs(self) -> list[OpenPullRequest]:
        prs: list[OpenPullRequest] = list(self._snapshot_or_fetch()["prs"].values())
        return prs

    def _base_tip(self, base_branch: str) -> str:
        base_tips: dict[str, str] = self._snapshot_or_fetch()["base_tips"]
        if base_branch not in base_tips:
            repo = self._repository()
            sha = self._conditional(
                f"{repo.url}/branches/{urllib.parse.quote(base_branch)}",
                None,
                valid=_valid_tip,
                convert=_convert_tip,
            )
            if sha is None:
                sha = repo.get_branch(base_branch).commit.sha
            base_tips[base_branch] = sha
            self._snapshot_dirty = True
        return base_tips[base_branch]

    def _run_markers(self) -> dict[str, dict[str, str]]:
        """Return the snapshot's run markers, listing runs once per snapshot."""
        snapshot = self._snapshot_or_fetch()
        if "runs" not in snapshot:
            snapshot["runs"] = _fetch_run_markers(self._repository(), self._conditional)
            self._snapshot_dirty = True
        markers: dict[str, dict[str, str]] = snapshot["runs"]
        return markers

    def _ci_fp(self, pr: OpenPullRequest, issue: IssueData | None) -> list[Any]:
        """Return the fingerprint shared by the ``ci`` and ``alerts`` slots.

        The head SHA's run marker moves on a re-run, a new run or a finished
        run of the same commit; ``None`` when the head is not in the listing.
        """
        marker = self._run_markers()["by_sha"].get(pr["head_sha"])
        return [_fp_root(pr, issue), pr["head_sha"], marker]

    def _cached(
        self, pr: OpenPullRequest, slot: str, fp: list[Any]
    ) -> tuple[bool, Any]:
        """Return ``(True, value)`` for an unexpired entry with matching fp."""
        key = str(pr["number"])
        now = utc_now()
        for results in (self._fetched_results, self._loaded_results):
            entry = results.get(key, {}).get(slot)
            if entry is not None and _hit(entry, fp, now):
                return True, entry.get("value")
        return False, None

    def _cached_branch_ci(self, branch: str, fp: list[Any]) -> tuple[bool, Any]:
        """Return ``(True, value)`` for an unexpired branch-CI entry with matching fp."""
        now = utc_now()
        for entries in (self._fetched_branch_ci, self._loaded_branch_ci):
            entry = entries.get(branch)
            if entry is not None and _hit(entry, fp, now):
                return True, entry.get("value")
        return False, None

    def _store_branch_ci(self, branch: str, fp: list[Any], value: CIStatusData) -> None:
        """Record a branch-CI result for this run's ``save()``."""
        self._fetched_branch_ci[branch] = {
            "fp": fp,
            "value": value,
            "expires_at": new_expiry(utc_now(), MAX_AGE),
        }

    def _store(
        self,
        pr: OpenPullRequest,
        slot: str,
        fp: list[Any],
        value: Any,
        *,
        problem: bool = False,
    ) -> None:
        """Record a final result for this run's ``save()``.

        Ensures a snapshot exists: ``save()`` only writes results against
        one, so a slot-only run would otherwise lose them. A ``problem``
        result expires after ``PROBLEM_MAX_AGE``: its change may not move
        the fingerprint.
        """
        self._snapshot_or_fetch()
        max_age = PROBLEM_MAX_AGE if problem else MAX_AGE
        self._fetched_results.setdefault(str(pr["number"]), {})[slot] = {
            "fp": fp,
            "value": value,
            "expires_at": new_expiry(utc_now(), max_age),
        }

    def _mergeable_state(
        self, pr: OpenPullRequest, issue: IssueData | None
    ) -> str | None:
        fp = [_fp_root(pr, issue), pr["head_sha"], self._base_tip(pr["base_branch"])]
        hit, value = self._cached(pr, "mergeable_state", fp)
        if hit:
            cached: str | None = value
            return cached
        state = self._repository().get_pull(pr["number"]).mergeable_state
        if state not in (None, "unknown"):
            self._store(
                pr, "mergeable_state", fp, state, problem=_mergeable_problem(state)
            )
        return state

    def _ci_status(self, pr: OpenPullRequest, issue: IssueData | None) -> CIStatusData:
        fp = self._ci_fp(pr, issue)
        hit, value = self._cached(pr, "ci", fp)
        if hit:
            cached: CIStatusData = value
            return cached
        status, final = _fetch_ci_status(
            self._repository(), pr["head_sha"], pr["head_branch"]
        )
        if final:
            self._store(pr, "ci", fp, status)
        else:
            # An off-page re-run moves the marker only while it is running;
            # once done the marker is None again and would match the old entry.
            key = str(pr["number"])
            for slot in ("ci", "alerts"):
                self._loaded_results.get(key, {}).pop(slot, None)
                self._fetched_results.get(key, {}).pop(slot, None)
                self._dropped_results.setdefault(key, set()).add(slot)
        return status

    def _branch_ci_status(self, branch: str) -> CIStatusData:
        fp = [self._run_markers()["by_branch"].get(branch)]
        hit, value = self._cached_branch_ci(branch, fp)
        if hit:
            cached: CIStatusData = value
            return cached
        status, final = _fetch_ci_status(self._repository(), None, branch)
        # "No runs" is stored too: a first run on the branch moves the marker.
        if final or not status["run"]:
            self._store_branch_ci(branch, fp, status)
        else:
            # Same off-page re-run case as the ci slot: drop the old entry.
            self._loaded_branch_ci.pop(branch, None)
            self._fetched_branch_ci.pop(branch, None)
            self._dropped_branch_ci.add(branch)
        return status

    def _alerts(self, pr: OpenPullRequest, issue: IssueData | None) -> AlertsResult:
        fp = self._ci_fp(pr, issue)
        hit, value = self._cached(pr, "alerts", fp)
        if hit:
            cached: AlertsResult = value
            return cached
        # The ci slot is stored only once every run on head_sha completed;
        # until then GitHub still reports the previous commit's alerts.
        self._ci_status(pr, issue)
        if not self._cached(pr, "ci", fp)[0]:
            return AlertsResult(alerts=[], skipped=None, final=False)
        # The fetcher returns [] for an unavailable repository; raise first
        # so that is never stored as "no alerts".
        self._repository()
        try:
            result = AlertsResult(
                alerts=_pr_feedback_sources.fetch_code_scanning_alerts(
                    self._pr_manager, pr["number"]
                ),
                skipped=None,
                final=True,
            )
        # pylint: disable-next=broad-exception-caught  # classified, then re-raised
        except Exception as e:
            status = _pr_feedback_sources.alert_skip_status(e)
            if status is None:
                raise
            result = AlertsResult(alerts=[], skipped=status, final=True)
        self._store(pr, "alerts", fp, result, problem=_alerts_problem(result))
        return result

    def _feedback(self, pr: OpenPullRequest, issue: IssueData | None) -> PRFeedback:
        fp = [_fp_root(pr, issue), pr["updated_at"]]
        hit, value = self._cached(pr, "feedback", fp)
        # Entries written before commented_reviews existed are fetched again.
        if hit and "commented_reviews" in value:
            cached: PRFeedback = value
            return cached
        # Undecorated body: the decorator's empty default on an unexpected
        # error would look like "no feedback" and be cached.
        feedback = self._pr_manager._collect_pr_feedback(  # pylint: disable=protected-access
            pr["number"], include_alerts=False
        )
        for exc in feedback["unavailable"].values():
            if (rl := to_rate_limit_error(exc)) is not None:
                raise rl from exc
        if feedback["unavailable"]:
            return feedback
        self._store(
            pr,
            "feedback",
            fp,
            {**feedback, "unavailable": {}, "skipped": {}},
            problem=_feedback_problem(feedback),
        )
        return feedback

    def _label_events(self, pr: OpenPullRequest, issue: IssueData) -> list[EventData]:
        fp = [issue["updated_at"]]
        hit, value = self._cached(pr, "label_events", fp)
        if hit:
            cached: list[EventData] = value
            return cached
        # get_issue_events returns [] for an unavailable repository; raise
        # first so that is never stored as "no label events".
        self._repository()
        # Unbound call with the PullRequestManager: get_issue_events only needs
        # BaseGitHubManager's _get_repository / _get_issue_checked, so no
        # second (IssueManager) instance is needed.
        events = EventsMixin.get_issue_events(
            self._pr_manager, issue["number"], IssueEventType.LABELED
        )
        self._store(pr, "label_events", fp, events)
        return events

    def _merged_snapshot(self, disk: dict[str, Any] | None) -> dict[str, Any] | None:
        """Pick the newer of disk and my snapshot; on a tie, add my missing tips and runs.

        Args:
            disk: Valid snapshot currently on disk, or None.

        Returns:
            The snapshot to save, or None if neither exists.
        """
        mine = self._snapshot
        if mine is None or disk is None:
            return mine or disk
        disk_at = parse_iso_timestamp(disk["fetched_at"])
        mine_at = parse_iso_timestamp(mine["fetched_at"])
        if disk_at > mine_at:
            return disk
        if mine_at > disk_at:
            return mine
        tips = {**mine["base_tips"], **disk["base_tips"]}
        merged = {**disk, "base_tips": tips}
        if "runs" not in disk and "runs" in mine:
            merged["runs"] = mine["runs"]
        return merged
