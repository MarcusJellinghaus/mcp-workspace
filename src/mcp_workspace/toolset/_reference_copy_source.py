"""Phase 1 of ``copy_reference_files``: read the sources from a reference project.

Synchronous: runs in a worker thread with no locks held. A git reference is
read at one commit (``origin/<default>`` or the caller's ref) with each
entry's mode and blob id; a folder that is not a git repository is read
from disk, raw bytes, under the reference's access rules.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from mcp_workspace.file_tools.file_access import FileAccess, require_access
from mcp_workspace.file_tools.path_utils import normalize_path, ref_relative_path
from mcp_workspace.toolset._context import WorkspaceContext
from mcp_workspace.toolset._reference_freshness import fetch_if_stale, with_notes
from mcp_workspace.toolset.reference import reference_notes

if TYPE_CHECKING:
    # Type-only: does not execute, so GitPython stays off the startup import path
    from mcp_workspace.git_operations.ref_snapshot import RefSnapshot

_FOLDER_LABEL = "local folder"
_AUTO_FETCH_OFF = "auto-fetch is off (reference_fetch_interval_minutes=0)"


@dataclass(frozen=True)
class SourceItem:
    """One source as read; exactly one of ``data``, ``refused``, ``failed`` is set."""

    data: bytes | None = None
    mode: str | None = None  # None for folder reads
    blob: str | None = None  # None for folder reads
    refused: str | None = None  # missing, symlink, submodule, directory, access
    failed: str | None = None  # git or OS error


@dataclass(frozen=True)
class SourceBatch:
    """All sources of one call, read at one commit or from the local folder."""

    ref: str  # e.g. "origin/main" or "local folder"
    commit: str | None  # full SHA; None for folder reads
    notes: list[str]  # fetch-failure / fallback notes
    alternates: str | None  # the reference's objects directory; None for folder reads
    object_format: str | None  # "sha1" / "sha256"; None for folder reads
    items: list[SourceItem]  # same order as the sources


def _entry_item(snap: "RefSnapshot", root: Path, source: str) -> SourceItem:
    """Read one source at the snapshot's commit.

    Returns:
        The entry's bytes, mode and blob id; or the refusal (bad path, missing,
        directory, symlink, submodule); or the git failure.
    """
    # Lazy import: keeps GitPython off the server startup import path
    from mcp_workspace.git_operations.ref_snapshot import NotAFileError

    try:
        rel = ref_relative_path(source, root)
    except ValueError as exc:
        return SourceItem(refused=str(exc))
    try:
        entry = snap.read_entry(rel, source)
    except (FileNotFoundError, IsADirectoryError, NotAFileError) as exc:
        return SourceItem(refused=str(exc))
    except ValueError as exc:  # git failed
        return SourceItem(failed=str(exc))
    return SourceItem(data=entry.data, mode=entry.mode, blob=entry.blob)


def _folder_item(root: Path, name: str, source: str) -> SourceItem:
    """Read one source from a reference folder that is not a git repository.

    Returns:
        The file's raw bytes; or the refusal (outside the folder, hidden by the
        access rules, missing, symlink, directory); or the OS failure.
    """
    try:
        abs_path, _ = normalize_path(source, root)
        require_access(source, root, FileAccess.READ_ONLY, reference=True)
    except ValueError as exc:
        return SourceItem(refused=str(exc))
    # A link is never followed: checkout would write the link, not its target
    if abs_path.is_symlink():
        return SourceItem(
            refused=f"Source '{source}' of reference '{name}' is a symlink; not copied"
        )
    if not abs_path.exists():
        return SourceItem(
            refused=f"File '{source}' is not in the local folder of reference '{name}'"
        )
    if abs_path.is_dir():
        return SourceItem(refused=f"Path '{source}' is not a file")
    try:
        data = abs_path.read_bytes()
    except OSError as exc:
        return SourceItem(failed=f"Could not read '{source}': {exc}")
    return SourceItem(data=data)


def _read_once(
    ctx: WorkspaceContext, name: str, path: Path, sources: list[str], ref: str | None
) -> SourceBatch:
    """Open the reference once and read every source.

    Returns:
        The batch, items in the order of ``sources``.

    Raises:
        ValueError: If ``ref`` is given for a folder that is not a git
            repository, or the object format can't be read.
    """  # noqa: DOC502 - also re-raised from open_ref_snapshot
    # Lazy import: keeps GitPython off the server startup import path
    from mcp_workspace.git_operations.ref_snapshot import (
        RefFallback,
        RefSnapshot,
        open_ref_snapshot,
    )

    with open_ref_snapshot(path, name, ref) as snap:
        if isinstance(snap, RefSnapshot):
            notes = reference_notes(ctx, name, snap.where, no_default=False)
            object_format = snap.object_format
            return SourceBatch(
                ref=snap.ref,
                commit=snap.sha,
                notes=notes,
                alternates=f"{snap.common_dir}/objects",
                object_format=object_format,
                items=[_entry_item(snap, path, source) for source in sources],
            )
        if ref is not None:
            raise ValueError(
                f"ref given, but reference '{name}' is not a git repository"
            )
        return SourceBatch(
            ref=_FOLDER_LABEL,
            commit=None,
            notes=reference_notes(
                ctx, name, None, no_default=snap is RefFallback.NO_DEFAULT
            ),
            alternates=None,
            object_format=None,
            items=[_folder_item(path, name, source) for source in sources],
        )


def _read_with_refetch(
    ctx: WorkspaceContext, name: str, path: Path, sources: list[str], ref: str | None
) -> SourceBatch:
    """Read the sources; an unresolved ref gets one forced fetch and one retry.

    Returns:
        The batch.

    Raises:
        RefNotFoundError: If the ref is still unresolved after the forced
            fetch, or auto-fetch is off (then the message says so).
    """  # noqa: DOC502 - raised by open_ref_snapshot
    # Lazy import: keeps GitPython off the server startup import path
    from mcp_workspace.git_operations.ref_snapshot import RefNotFoundError

    try:
        return _read_once(ctx, name, path, sources, ref)
    except RefNotFoundError as exc:
        if ctx.reference_fetch_interval_minutes == 0:
            raise RefNotFoundError(f"{exc}; {_AUTO_FETCH_OFF}") from None
    # The ref may be newer than the last fetch, which the throttle let stand
    fetch_if_stale(ctx, name, path, force=True)
    return _read_once(ctx, name, path, sources, ref)


def read_sources(
    ctx: WorkspaceContext, name: str, path: Path, sources: list[str], ref: str | None
) -> SourceBatch:
    """Read every source of one call from a reference project (sync).

    Run it in a worker thread with no locks held. Per-source problems become
    the item's ``refused`` or ``failed``; they never abort the batch.

    Args:
        ctx: Context holding the reference state.
        name: Reference project name.
        path: Local folder of the reference project.
        sources: Source paths as the caller wrote them.
        ref: Branch, tag or commit to read; None for ``origin/<default>``.

    Returns:
        The batch, items in the order of ``sources``.

    Raises:
        ValueError: For whole-call errors: an option-like or unresolved ref,
            a ref on a folder that is not a git repository, or git failing
            to open the ref. Carries the fetch-failure note when there is one.
    """  # noqa: DOC502 - re-raised from _read_with_refetch
    fetch_if_stale(ctx, name, path)
    try:
        batch = _read_with_refetch(ctx, name, path, sources, ref)
    except Exception as exc:  # pylint: disable=broad-exception-caught  # re-raised with the notes
        notes = reference_notes(ctx, name, None, no_default=False)
        if not notes:
            raise
        error = with_notes(exc, notes)
    else:
        return batch
    raise error  # outside the except block: no unscrubbed __context__
