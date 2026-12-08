"""Phase 2 of copy_reference_files: evaluate each destination, decide and act.

Synchronous: ``apply_items`` runs in a worker thread. The decision itself
(``destination_mode``, ``decide``) is pure; git and disk I/O stay in
``apply_items``, ``_evaluate`` and ``_act``.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from mcp_workspace.file_tools.byte_writer import (
    set_executable,
    supports_exec_bit,
    write_bytes_atomically,
)
from mcp_workspace.toolset._context import WorkspaceContext
from mcp_workspace.toolset._reference_copy_diff import cap_diffs, describe_difference
from mcp_workspace.toolset._reference_copy_source import SourceBatch, SourceItem
from mcp_workspace.utils.git_paths import fold_path

if TYPE_CHECKING:
    # Type-only: does not execute, so GitPython stays off the startup import path
    from mcp_workspace.git_operations.checkout_render import CheckoutRepo, IndexEntry

Action = Literal["none", "write", "mode"]

_CONFLICT_REASON = "has conflict stages in the index; resolve the conflict first"
_DRY_NEEDS_OVERWRITE = "a real copy needs overwrite=True"
_READ_ONLY = "read-only"
_DRY_READ_ONLY = "read-only — a real copy would be refused"

_GITATTRIBUTES = ".gitattributes"
_EXEC_MODE = "100755"
_PLAIN_MODE = "100644"
_NOTE_NOT_GIT = (
    "workspace is not a git repository: raw bytes copied, no hash check, no staging"
)
_NOTE_GITATTRIBUTES = (
    "this batch changes .gitattributes; items were rendered with the attributes on disk"
)
_NOTE_FOLDER = "read from folder: copied as-is, no line-ending conversion, no blob id"
_NOTE_LINE_ENDINGS = "line endings differ from what checkout would write"
_NOTE_MODE_UNKNOWN = "untracked, mode unknown"
_WARN_ROUND_TRIP = (
    "blob can't round-trip: git status will show this file modified after the copy"
)
_WARN_STAGE_CONTENT = (
    "git add --chmod stages content as well as mode; "
    "replaced any partial staging of this path"
)
_WARN_NOT_ADDED = "not staged: git add did not add this path (gitignored?)"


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


@dataclass(frozen=True)
class DestPlan:
    """One destination as planned before phase 2.

    Attributes:
        source: The source path as the caller gave it.
        destination: The destination path as the caller gave it.
        rel: The destination relative to the workspace, forward slashes; None
            when ``refused`` is set.
        writable: False when ``.mcp-file-access`` makes it read-only.
        refused: A refusal decided before phase 2 (access, duplicate, inside a
            reference folder); None otherwise.
    """

    source: str
    destination: str
    rel: str | None
    writable: bool
    refused: str | None


@dataclass
class _Evaluation:  # pylint: disable=too-many-instance-attributes
    """What the evaluation found for one item, before it becomes a result dict.

    ``action``, ``rendered``, ``stage_needed`` and ``mode_unapplied`` feed the
    real run; ``mode_changed`` and ``staged`` record what it did.
    """

    outcome: str = ""
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    diff: str | None = None
    action: Action = "none"
    rendered: bytes = b""  # R, the bytes a checkout writes
    stage_needed: bool = False
    mode_unapplied: bool = False  # a write here can't apply the source mode
    mode_changed: bool = False  # set_executable changed the disk mode
    staged: bool | None = None  # None = staging not attempted


@dataclass
class _Run:  # pylint: disable=too-many-instance-attributes
    """The state shared by the items of one ``apply_items`` call."""

    ctx: WorkspaceContext
    batch: SourceBatch
    plans: list[DestPlan]
    repo: "CheckoutRepo | None"
    index: "dict[str, IndexEntry]"
    overwrite: bool
    dry_run: bool
    posix: bool
    git_rels: dict[int, str] = field(default_factory=dict)  # index → git spelling
    drivers: dict[str, str] = field(default_factory=dict)  # git spelling → driver

    def spell(self, rel: str) -> str:
        """Return the spelling git knows ``rel`` by.

        Returns:
            The index spelling for an indexed path; otherwise the spelling on
            disk, which differs from ``rel`` only in case, on Windows.
        """
        entry = self.index.get(fold_path(rel))
        if entry is not None:
            return entry.path
        return _disk_spelling(self.ctx.project_dir, rel)

    def read_drivers(self, group: list[int]) -> None:
        """Read the filter drivers of the items in ``group`` that have a blob.

        A non-git workspace has no attributes, so nothing is read there.
        """
        if self.repo is None:
            return
        paths = [
            self.git_rels[i]
            for i in group
            if i in self.git_rels and self.batch.items[i].blob is not None
        ]
        if paths:
            self.drivers.update(self.repo.filter_drivers(paths))


def _disk_spelling(project_dir: Path, rel: str) -> str:
    """Find the case variant of ``rel``'s name that exists on disk (Windows only).

    Returns:
        ``rel`` with its last component spelled as in the parent's listing;
        ``rel`` unchanged elsewhere, or when nothing matches.
    """
    if os.name != "nt":
        return rel
    parent_rel, _, name = rel.rpartition("/")
    try:
        names = os.listdir(project_dir / parent_rel)
    except OSError:
        return rel
    folded = fold_path(name)
    match = next((entry for entry in names if fold_path(entry) == folded), None)
    if match is None:
        return rel
    return f"{parent_rel}/{match}" if parent_rel else match


def _is_gitattributes(rel: str | None) -> bool:
    """Tell whether ``rel`` names a ``.gitattributes`` file.

    Returns:
        True for a ``.gitattributes`` file in any folder.
    """
    return rel is not None and fold_path(rel.rpartition("/")[2]) == _GITATTRIBUTES


def _render(
    run: _Run, data: bytes, blob: str | None, git_rel: str, ev: _Evaluation
) -> tuple[bytes, bool]:
    """Produce R, the bytes a checkout writes, and whether R round-trips.

    Returns:
        ``(R, round_trips)``. Without a blob or a git workspace R is the raw
        source bytes and ``round_trips`` is False.

    Raises:
        ValueError: If git fails to render or hash, naming its stderr.
    """  # noqa: DOC502  # ValueError propagates from render / hash_bytes_at
    if blob is not None and run.repo is not None:
        rendered = run.repo.render(blob, git_rel)
        round_trips = run.repo.hash_bytes_at(rendered, git_rel) == blob
        if not round_trips:
            ev.warnings.append(_WARN_ROUND_TRIP)
        return rendered, round_trips
    if blob is None:
        ev.notes.append(_NOTE_FOLDER)
    return data, False


def _read_destination(run: _Run, abs_path: Path) -> tuple[bytes | None, str | None]:
    """Read the destination's bytes and, on POSIX, its mode from the x bits.

    Returns:
        ``(current, disk_mode)``; both None for a missing destination.

    Raises:
        OSError: If the destination can't be read or stat'ed.
    """  # noqa: DOC502  # OSError propagates from read_bytes / os.stat
    if not abs_path.exists():
        return None, None
    current = abs_path.read_bytes()
    if not run.posix:
        return current, None
    executable = os.stat(abs_path).st_mode & 0o111
    return current, _EXEC_MODE if executable else _PLAIN_MODE


def _evaluate(run: _Run, i: int) -> _Evaluation:
    """Evaluate item ``i``: render, compare, and decide its outcome.

    Returns:
        The evaluation; refusals and failures are outcomes, never raised.
    """
    plan, src = run.plans[i], run.batch.items[i]
    rel = plan.rel
    if plan.refused is not None or rel is None:
        return _Evaluation("refused", plan.refused)
    if src.refused is not None:
        return _Evaluation("refused", src.refused)
    if src.data is None:
        return _Evaluation("failed", src.failed)

    abs_path = run.ctx.project_dir / rel
    if os.path.islink(abs_path):
        return _Evaluation("refused", "destination is a symlink; not replaced")
    if abs_path.is_dir():
        return _Evaluation("refused", "destination is a directory")
    git_rel = run.git_rels[i]
    driver = run.drivers.get(git_rel)
    if driver is not None:
        return _Evaluation(
            "refused",
            f"filter={driver} attribute: content would pass through "
            "the workspace's smudge filter",
        )

    ev = _Evaluation()
    try:
        rendered, round_trips = _render(run, src.data, src.blob, git_rel, ev)
        try:
            current, disk_mode = _read_destination(run, abs_path)
        except OSError as exc:
            return _Evaluation("failed", f"cannot read destination: {exc}")
        content_same = current == rendered
        if (
            current is not None
            and not content_same
            and round_trips
            and run.repo is not None
            and run.repo.hash_worktree(git_rel) == src.blob
        ):
            content_same = True
            ev.notes.append(_NOTE_LINE_ENDINGS)
    except ValueError as exc:
        return _Evaluation("failed", str(exc))

    ev.rendered = rendered
    _decide_item(run, plan, src, ev, current, disk_mode, content_same)
    if run.dry_run and ev.outcome == "would_overwrite" and current is not None:
        ev.diff, line_notes = describe_difference(rendered, current, rel)
        ev.notes.extend(line_notes)
    return ev


def _decide_item(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    run: _Run,
    plan: DestPlan,
    src: SourceItem,
    ev: _Evaluation,
    current: bytes | None,
    disk_mode: str | None,
    content_same: bool,
) -> None:
    """Work out the destination's mode state, call ``decide`` and record it in ``ev``."""
    entry = run.index.get(fold_path(plan.rel or ""))
    tracked = entry is not None and 0 in entry.stages
    conflicted = entry is not None and any(stage > 0 for stage in entry.stages)
    index_mode = entry.mode if entry is not None and tracked else None
    git = run.repo is not None
    file_mode = run.repo is not None and run.repo.file_mode
    src_mode = src.mode
    exists = current is not None

    current_mode = destination_mode(
        posix=run.posix,
        git=git,
        file_mode=file_mode,
        index_mode=index_mode,
        disk_mode=disk_mode,
    )
    if current_mode is None and exists and src_mode is not None:
        ev.notes.append(_NOTE_MODE_UNKNOWN)
    stage_needed = (
        git
        and not file_mode
        and src_mode is not None
        and (
            (tracked and index_mode != src_mode)
            or (not tracked and src_mode == _EXEC_MODE)
        )
    )
    state = DestState(
        exists=exists,
        tracked=tracked,
        conflicted=conflicted,
        writable=plan.writable,
        content_same=content_same,
        current_mode=current_mode,
        source_mode=src_mode,
        chmod_needed=(
            disk_mode is not None and src_mode is not None and disk_mode != src_mode
        ),
        stage_needed=stage_needed,
        mode_settable=run.repo is None or run.posix or not run.repo.file_mode,
    )
    decision = decide(state, overwrite=run.overwrite, dry_run=run.dry_run)
    ev.action, ev.outcome, ev.reason = (
        decision.action,
        decision.outcome,
        decision.reason,
    )
    ev.stage_needed = stage_needed
    ev.mode_unapplied = (
        not state.mode_settable
        and src_mode is not None
        and (
            (tracked and index_mode != src_mode)
            or (not tracked and src_mode == _EXEC_MODE)
        )
    )
    if current_mode is not None and src_mode is not None and current_mode != src_mode:
        ev.notes.append(f"mode {current_mode} → {src_mode}")


def _act(run: _Run, i: int, ev: _Evaluation) -> bool:
    """Carry out item ``i``'s action in a real run: write or chmod, then stage.

    The file is written at the spelling git knows it by, so on Windows a case
    variant of an existing file keeps that file's name. An ``OSError`` turns
    the item into ``failed``; it never aborts the call.

    Returns:
        True when ``stage_mode`` was called, so the index check covers the item.
    """
    src = run.batch.items[i]
    abs_path = run.ctx.project_dir / run.git_rels[i]
    executable = src.mode == _EXEC_MODE
    try:
        if ev.action == "write":
            write_bytes_atomically(abs_path, ev.rendered, executable=executable)
            if ev.mode_unapplied:
                ev.warnings.append(
                    f"mode {src.mode} not applied: "
                    "this platform can't set the executable bit"
                )
        elif run.posix:
            ev.mode_changed = set_executable(abs_path, executable)
        if not ev.stage_needed or run.repo is None:
            return False
        _, err = run.repo.stage_mode(run.git_rels[i], executable)
    except OSError as exc:
        verb = "write" if ev.action == "write" else "set the mode of"
        ev.outcome, ev.reason = "failed", f"cannot {verb} destination: {exc}"
        return False
    if err.strip():
        ev.warnings.append(err.strip())
    return True


def _confirm_staging(
    run: _Run, staged_items: list[int], evaluations: dict[int, _Evaluation]
) -> None:
    """Re-read the index once and record whether each staged item has its mode.

    A ``"mode"`` item whose staging failed is ``failed`` when tracked: its
    mode is the index mode, which is unchanged. An untracked one that changed
    neither the disk mode nor the index is ``identical``; ``mode_set`` only
    when the mode was changed or staged.

    Raises:
        ValueError: If git fails to read the index, naming its stderr.
    """  # noqa: DOC502  # ValueError propagates from read_index
    if run.repo is None:
        return
    index = run.repo.read_index()
    for i in staged_items:
        ev, src_mode = evaluations[i], run.batch.items[i].mode
        key = fold_path(run.git_rels[i])
        entry = index.get(key)
        ev.staged = entry is not None and entry.mode == src_mode
        if ev.staged:
            ev.warnings.append(_WARN_STAGE_CONTENT)
        elif entry is None:
            ev.warnings.append(_WARN_NOT_ADDED)
        else:
            ev.warnings.append(
                f"not staged: the index shows mode {entry.mode}, not {src_mode}"
            )
        if ev.action != "mode" or ev.staged:
            continue
        before = run.index.get(key)
        if before is not None and 0 in before.stages:
            ev.outcome = "failed"
            ev.reason = f"the mode change to {src_mode} could not be staged"
        elif not ev.mode_changed:
            ev.outcome = "identical"


def _to_dict(
    plan: DestPlan, src: SourceItem, ev: _Evaluation, dry_run: bool
) -> dict[str, Any]:
    """Build the result item for one destination.

    Returns:
        The item; ``blob`` and ``mode`` are the source's, ``diff`` only in a
        dry run.
    """
    item: dict[str, Any] = {
        "source": plan.source,
        "destination": plan.destination,
        "outcome": ev.outcome,
        "reason": ev.reason,
        "blob": src.blob,
        "mode": src.mode,
        "staged": ev.staged,
        "warnings": ev.warnings,
        "notes": ev.notes,
    }
    if dry_run:
        item["diff"] = ev.diff
    return item


def apply_items(
    ctx: WorkspaceContext,
    batch: SourceBatch,
    plans: list[DestPlan],
    *,
    overwrite: bool,
    dry_run: bool,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Evaluate every destination of one call and, in a real run, copy it (sync).

    Run it in a worker thread. The ``.gitattributes`` destinations are
    processed first, then the others, each part in input order; each group's
    filter drivers are read before the group is evaluated, so in a real run
    the remaining items are rendered with the attributes just written. A real
    run writes or chmods each item, stages its mode where needed, then reads
    the index once to confirm what was staged. Per-item problems become the
    item's outcome; they never abort the call.

    Args:
        ctx: Context holding the workspace directory and the diff line cap.
        batch: The sources, read in phase 1; same order as ``plans``.
        plans: The destinations, planned before phase 2.
        overwrite: The caller allowed replacing a destination that differs.
        dry_run: Report what a real run would do instead of doing it.

    Returns:
        ``(items, notes)``: the result items in input order and the extra
        top-level notes.

    Raises:
        ValueError: For whole-call errors: the reference and the workspace use
            different object formats, or git fails to open the workspace or
            read its index or attributes.
    """  # noqa: DOC502  # ValueError also propagates from open_checkout / read_index
    # Lazy import: keeps GitPython off the server startup import path
    from mcp_workspace.git_operations.checkout_render import (  # pylint: disable=import-outside-toplevel
        open_checkout,
    )

    notes: list[str] = []
    evaluations: dict[int, _Evaluation] = {}
    staged_items: list[int] = []
    with open_checkout(ctx.project_dir, batch.alternates) as repo:
        if repo is None:
            notes.append(_NOTE_NOT_GIT)
        elif batch.object_format not in (None, repo.object_format):
            raise ValueError(
                f"Object format mismatch: the reference uses {batch.object_format}, "
                f"the workspace uses {repo.object_format}"
            )
        run = _Run(
            ctx=ctx,
            batch=batch,
            plans=plans,
            repo=repo,
            index=repo.read_index() if repo is not None else {},
            overwrite=overwrite,
            dry_run=dry_run,
            posix=supports_exec_bit(),
        )
        run.git_rels = {
            i: run.spell(plan.rel) for i, plan in enumerate(plans) if plan.rel
        }
        attributes = [i for i, plan in enumerate(plans) if _is_gitattributes(plan.rel)]
        rest = [i for i, plan in enumerate(plans) if not _is_gitattributes(plan.rel)]
        if attributes and dry_run:
            notes.append(_NOTE_GITATTRIBUTES)
        for group in (attributes, rest):
            run.read_drivers(group)
            for i in group:
                evaluation = _evaluate(run, i)
                evaluations[i] = evaluation
                if (
                    not dry_run
                    and evaluation.action != "none"
                    and _act(run, i, evaluation)
                ):
                    staged_items.append(i)
        if staged_items:
            _confirm_staging(run, staged_items, evaluations)

    items = [
        _to_dict(plans[i], batch.items[i], evaluations[i], dry_run)
        for i in range(len(plans))
    ]
    cap_diffs(items, ctx.read_max_lines)
    return items, notes
