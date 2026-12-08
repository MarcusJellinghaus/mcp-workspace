"""Tool group workspace.reference: copy files from a reference project."""

import asyncio
from contextlib import AsyncExitStack
from pathlib import Path, PurePosixPath
from typing import Annotated, Any

from mcp_coder_utils.log_utils import log_function_call
from mcp_coder_utils.tool_spec import ToolSink, tool_spec
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from mcp_workspace.file_tools.path_utils import normalize_path
from mcp_workspace.toolset._context import (
    WorkspaceContext,
    check_readable,
    check_writable,
)
from mcp_workspace.toolset._reference_copy_run import DestPlan, apply_items
from mcp_workspace.toolset._reference_copy_source import read_sources
from mcp_workspace.toolset.reference import reference_project_path
from mcp_workspace.utils.git_paths import fold_path

_GITATTRIBUTES = ".gitattributes"


class CopyItem(BaseModel):
    """One file to copy: a reference path and the workspace path to write."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, description="Path in the reference project")
    destination: str = Field(min_length=1, description="Workspace path to write")


_ITEMS = TypeAdapter(list[CopyItem])


def _inside_reference(ctx: WorkspaceContext, abs_path: Path) -> str | None:
    """Name the reference project whose folder holds ``abs_path``, if any.

    Only a reference folder inside the workspace can hold a destination.

    Returns:
        The reference name, or None when ``abs_path`` is in none of them.
    """
    root = ctx.project_dir.resolve()
    target = abs_path.resolve()
    for name, project in ctx.reference_projects.items():
        ref_root = project.path.resolve()
        if ref_root.is_relative_to(root) and target.is_relative_to(ref_root):
            return name
    return None


def _plan_one(
    ctx: WorkspaceContext, item: CopyItem, seen: dict[str, int], index: int
) -> DestPlan:
    """Plan one destination: path, access, duplicates, reference folders.

    Records the destination in ``seen`` (folded path → item number) when it
    gets that far.

    Returns:
        The plan; ``refused`` set when the item is refused before phase 2.
    """
    dest = item.destination

    def refused(reason: str) -> DestPlan:
        return DestPlan(item.source, dest, None, False, reason)

    try:
        abs_path, rel = normalize_path(dest, ctx.project_dir)
        check_readable(ctx, dest)
    except ValueError as exc:
        return refused(str(exc))
    try:
        check_writable(ctx, dest)
        writable = True
    except ValueError:
        writable = False

    key = fold_path(rel)
    if key in seen:
        return refused(f"duplicate destination (same file as item {seen[key]})")
    seen[key] = index + 1
    name = _inside_reference(ctx, abs_path)
    if name is not None:
        return refused(
            f"destination is inside reference project '{name}', which stays read-only"
        )
    return DestPlan(item.source, dest, rel, writable, None)


def _plan(
    ctx: WorkspaceContext, items: list[CopyItem]
) -> tuple[list[DestPlan], list[int]]:
    """Plan every destination of one call, without git and without locks.

    Returns:
        ``(plans, order)``: one plan per item in input order, and the
        processing order, ``.gitattributes`` destinations first, each part in
        input order.
    """
    seen: dict[str, int] = {}
    plans = [_plan_one(ctx, item, seen, i) for i, item in enumerate(items)]
    first = [
        i
        for i, plan in enumerate(plans)
        if plan.rel is not None and PurePosixPath(plan.rel).name == _GITATTRIBUTES
    ]
    rest = [i for i in range(len(plans)) if i not in first]
    return plans, first + rest


def register(sink: ToolSink, ctx: WorkspaceContext) -> None:
    """Register copy_reference_files bound to ctx.

    Args:
        sink: Receives one ToolSpec per tool.
        ctx: Settings and state the tools are bound to.
    """

    @log_function_call
    async def copy_reference_files(
        reference_name: Annotated[
            str, Field(description="Name of the reference project to copy from")
        ],
        files: Annotated[
            list[CopyItem],
            Field(
                description=(
                    "Files to copy, each {source, destination}: source is a path "
                    "in the reference project, destination a workspace path"
                )
            ),
        ],
        dry_run: Annotated[
            bool,
            Field(
                description=(
                    "Write nothing; report each outcome and a diff for a file "
                    "that differs"
                )
            ),
        ] = False,
        overwrite: Annotated[
            bool,
            Field(
                description=(
                    "Replace an existing destination whose content or mode differs"
                )
            ),
        ] = False,
        ref: Annotated[
            str | None,
            Field(
                description=(
                    "Branch, tag or commit SHA in the reference clone; "
                    "defaults to origin/<default>"
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Copy files from a reference project into the workspace as git checkout would.

        All sources are read at one commit of the reference: origin/<default>,
        fetched automatically, or `ref` (a branch, tag or SHA in the reference
        clone; an unknown ref triggers one forced fetch). Each file is written
        with the bytes a checkout of the workspace writes (its .gitattributes
        decide line endings), gets the source's executable bit, and under
        core.fileMode=false the mode is staged. A reference folder that is not
        a git repo is copied as raw bytes.

        Outcomes per item: created, overwritten, mode_set, identical, refused,
        failed; a dry run reports would_create, would_overwrite,
        would_set_mode instead of the first three. A destination that differs
        is refused unless overwrite=True. One item's refusal or failure never
        stops the others.

        dry_run writes nothing and shows a diff for each differing file: use
        it to check whether workspace copies have drifted from the reference.

        Returns:
            Dict with "ref" (what was read), "commit" (full SHA; None for a
            folder read), "notes" (call-level notes) and "items", one per file
            in input order: source, destination, outcome, reason, blob, mode,
            staged, warnings, notes, and diff (dry run only).

        Raises:
            ValueError: If files is empty or malformed, the reference is
                unknown, the ref can't be resolved, or the reference and the
                workspace use different object formats.
        """  # noqa: DOC502 - also raised by read_sources / apply_items
        items = _ITEMS.validate_python(
            [i.model_dump() if isinstance(i, BaseModel) else i for i in files]
        )
        if not items:
            raise ValueError("files must not be empty")
        path = await reference_project_path(ctx, reference_name)
        plans, order = _plan(ctx, items)
        batch = await asyncio.to_thread(
            read_sources,
            ctx,
            reference_name,
            path,
            [item.source for item in items],
            ref,
        )
        async with AsyncExitStack() as stack:
            if not dry_run:
                keys = sorted(
                    {
                        str((ctx.project_dir / plan.rel).resolve())
                        for plan in plans
                        if plan.rel is not None
                    }
                )
                for key in keys:
                    await stack.enter_async_context(
                        ctx.file_locks.setdefault(key, asyncio.Lock())
                    )
                await stack.enter_async_context(ctx.git_write_lock)
            result_items, notes = await asyncio.to_thread(
                apply_items,
                ctx,
                batch,
                plans,
                order,
                overwrite=overwrite,
                dry_run=dry_run,
            )
        return {
            "ref": batch.ref,
            "commit": batch.commit,
            "notes": batch.notes + notes,
            "items": result_items,
        }

    sink.add(
        tool_spec(copy_reference_files, group="workspace.reference", read_only=False)
    )
