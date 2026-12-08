"""Phase 2 of copy_reference_files: decide each destination's outcome."""

from dataclasses import dataclass
from typing import Literal

Action = Literal["none", "write", "mode"]

_CONFLICT_REASON = "has conflict stages in the index; resolve the conflict first"
_DRY_NEEDS_OVERWRITE = "a real copy needs overwrite=True"
_READ_ONLY = "read-only"
_DRY_READ_ONLY = "read-only — a real copy would be refused"


def destination_mode(
    *,
    posix: bool,
    git: bool,
    file_mode: bool,
    index_mode: str | None,
    disk_mode: str | None,
) -> str | None:
    """Return the destination's mode as git sees it.

    Args:
        posix: The platform has an executable bit.
        git: The workspace is a git repository.
        file_mode: The workspace's ``core.fileMode``.
        index_mode: The stage-0 index mode, None when untracked.
        disk_mode: The mode from the destination's executable bit; the caller
            passes None on Windows, where it never stats for it.

    Returns:
        The disk mode in a non-git workspace and under ``core.fileMode=true``
        on POSIX; the index mode under ``core.fileMode=true`` on Windows and
        for a tracked file under ``core.fileMode=false``; for an untracked file
        under ``core.fileMode=false`` the disk mode on POSIX. None = unknown.
    """
    disk = disk_mode if posix else None
    if not git:
        return disk
    if file_mode:
        return disk if posix else index_mode
    if index_mode is not None:
        return index_mode
    return disk


@dataclass(frozen=True)
class DestState:  # pylint: disable=too-many-instance-attributes
    """What the decision needs to know about one destination.

    Attributes:
        exists: The destination file exists.
        tracked: It has a stage-0 index entry.
        conflicted: It has an index entry at a stage above 0.
        writable: False when ``.mcp-file-access`` makes it read-only.
        content_same: Its content equals what checkout writes.
        current_mode: Its mode from ``destination_mode``; None = unknown.
        source_mode: The source blob's mode; None for a folder read.
        chmod_needed: The POSIX disk mode differs from the source mode.
        stage_needed: The index needs the source mode staged.
        mode_settable: False only for a git workspace on Windows with
            ``core.fileMode=true``, where nothing can apply a mode change.
    """

    exists: bool
    tracked: bool
    conflicted: bool
    writable: bool
    content_same: bool
    current_mode: str | None
    source_mode: str | None
    chmod_needed: bool
    stage_needed: bool
    mode_settable: bool


@dataclass(frozen=True)
class Decision:
    """The outcome for one destination.

    Attributes:
        action: What a real run does: nothing, write the file, or set its mode.
        outcome: The item's reported outcome.
        reason: Why, for a refusal or a qualified dry-run outcome; None for a
            plain success.
    """

    action: Action
    outcome: str
    reason: str | None


def decide(state: DestState, *, overwrite: bool, dry_run: bool) -> Decision:
    """Decide what copying onto one destination does.

    A tracked destination's mode is ``current_mode`` only; ``chmod_needed`` and
    ``stage_needed`` matter only for an untracked destination. An unknown mode
    on either side counts as a match.

    Args:
        state: The destination's state.
        overwrite: The caller allowed replacing a destination that differs.
        dry_run: Report what a real run would do instead of doing it.

    Returns:
        The decision. Real-run outcomes are created, overwritten, mode_set,
        identical and refused; dry-run outcomes are would_create,
        would_overwrite, would_set_mode, identical and refused.
    """
    if state.conflicted:
        return Decision("none", "refused", _CONFLICT_REASON)

    cur, src = state.current_mode, state.source_mode
    mode_differs = cur is not None and src is not None and cur != src

    if not state.exists:
        decision = Decision("write", "would_create" if dry_run else "created", None)
    elif not state.content_same:
        decision = _needs_overwrite(
            Decision("write", "would_overwrite" if dry_run else "overwritten", None),
            "exists and differs",
            overwrite=overwrite,
            dry_run=dry_run,
        )
    elif state.tracked and mode_differs and not state.mode_settable:
        return Decision(
            "none",
            "refused",
            f"mode {cur} → {src} not applied: "
            "this platform can't set the executable bit",
        )
    elif state.tracked and mode_differs:
        decision = _needs_overwrite(
            Decision("mode", "would_set_mode" if dry_run else "mode_set", None),
            f"exists and differs (mode {cur} → {src})",
            overwrite=overwrite,
            dry_run=dry_run,
        )
    elif not state.tracked and (state.chmod_needed or state.stage_needed):
        reason = f"would stage mode {src}" if dry_run and state.stage_needed else None
        decision = Decision("mode", "would_set_mode" if dry_run else "mode_set", reason)
    else:
        return Decision("none", "identical", None)

    if not state.writable and decision.action != "none":
        if dry_run:
            return Decision(decision.action, decision.outcome, _DRY_READ_ONLY)
        return Decision("none", "refused", _READ_ONLY)
    return decision


def _needs_overwrite(
    decision: Decision, message: str, *, overwrite: bool, dry_run: bool
) -> Decision:
    """Gate a change to an existing destination on ``overwrite``.

    Returns:
        ``decision`` when ``overwrite`` is set; without it, a refusal in a real
        run and ``decision`` with a needs-overwrite reason in a dry run.
    """
    if overwrite:
        return decision
    if dry_run:
        return Decision(decision.action, decision.outcome, _DRY_NEEDS_OVERWRITE)
    return Decision("none", "refused", f"{message}; pass overwrite=True")
