"""The registered replace_in_files tool: defaults, file locks and call order."""

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from mcp_coder_utils.tool_spec import ToolSpec

from mcp_workspace.toolset import tool_specs
from mcp_workspace.toolset._context import WorkspaceContext
from tests.conftest import requires_symlinks

ORIGINAL = b"foo\n"
REPLACED = b"bar\n"


def _tool_and_context(root: Path) -> tuple[ToolSpec, WorkspaceContext]:
    """Build one factory; return the tool's spec and the context it is bound to."""
    contexts: list[WorkspaceContext] = []

    def _record(**kwargs: Any) -> WorkspaceContext:
        ctx = WorkspaceContext(**kwargs)
        contexts.append(ctx)
        return ctx

    with patch("mcp_workspace.toolset.WorkspaceContext", side_effect=_record):
        specs = {s.name: s for s in tool_specs(root)}
    return specs["replace_in_files"], contexts[0]


def _lock_key(root: Path, name: str) -> str:
    """Return the key of a file's lock."""
    return str((root / name).resolve())


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Two files with one match each."""
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_bytes(ORIGINAL)
    return tmp_path


@pytest.mark.asyncio
async def test_default_is_a_preview(project: Path) -> None:
    spec, ctx = _tool_and_context(project)

    reply = await spec.fn("foo", "bar", "*.txt")

    assert reply.startswith("Preview, nothing written: 2 matches in 2 files")
    assert (project / "a.txt").read_bytes() == ORIGINAL
    assert (project / "b.txt").read_bytes() == ORIGINAL
    assert not ctx.file_locks


@pytest.mark.asyncio
async def test_real_run_with_expected_count_writes(project: Path) -> None:
    spec, ctx = _tool_and_context(project)

    reply = await spec.fn("foo", "bar", "*.txt", dry_run=False, expected_count=2)

    assert reply.startswith("Replaced 2 matches, 2 files changed")
    assert (project / "a.txt").read_bytes() == REPLACED
    assert (project / "b.txt").read_bytes() == REPLACED
    assert sorted(ctx.file_locks) == [
        _lock_key(project, "a.txt"),
        _lock_key(project, "b.txt"),
    ]
    assert not any(lock.locked() for lock in ctx.file_locks.values())


@pytest.mark.asyncio
async def test_real_run_releases_locks_when_refused(project: Path) -> None:
    spec, ctx = _tool_and_context(project)

    with pytest.raises(ValueError, match="expected_count=1 differs"):
        await spec.fn("foo", "bar", "*.txt", dry_run=False, expected_count=1)

    assert len(ctx.file_locks) == 2
    assert not any(lock.locked() for lock in ctx.file_locks.values())


@pytest.mark.asyncio
async def test_real_run_waits_for_a_held_lock(project: Path) -> None:
    spec, ctx = _tool_and_context(project)
    lock = ctx.file_locks.setdefault(_lock_key(project, "b.txt"), asyncio.Lock())

    async with lock:
        task = asyncio.create_task(spec.fn("foo", "bar", "*.txt", dry_run=False))
        done, _ = await asyncio.wait({task}, timeout=0.05)
        assert not done
        # Nothing is written before every lock is held
        assert (project / "a.txt").read_bytes() == ORIGINAL
    await task

    assert (project / "a.txt").read_bytes() == REPLACED
    assert (project / "b.txt").read_bytes() == REPLACED


@pytest.mark.asyncio
async def test_preview_does_not_wait_for_a_held_lock(project: Path) -> None:
    spec, ctx = _tool_and_context(project)
    lock = ctx.file_locks.setdefault(_lock_key(project, "a.txt"), asyncio.Lock())

    async with lock:
        reply = await asyncio.wait_for(spec.fn("foo", "bar", "*.txt"), timeout=5)

    assert reply.startswith("Preview, nothing written")


@requires_symlinks
@pytest.mark.asyncio
async def test_real_run_takes_no_lock_for_a_symlink(project: Path) -> None:
    (project / "link.txt").symlink_to(project / "other.md")
    (project / "other.md").write_bytes(ORIGINAL)
    spec, ctx = _tool_and_context(project)

    await spec.fn("foo", "bar", "*.txt", dry_run=False)

    assert _lock_key(project, "other.md") not in ctx.file_locks
    assert (project / "other.md").read_bytes() == ORIGINAL


@pytest.mark.parametrize(
    "pattern, replacement, message",
    [
        ("(", "bar", "Invalid regular expression"),
        ("foo", r"\1", "Invalid replacement"),
    ],
)
@pytest.mark.asyncio
async def test_compile_error_comes_before_listing(
    project: Path, pattern: str, replacement: str, message: str
) -> None:
    spec, _ = _tool_and_context(project)

    with patch("mcp_workspace.toolset.write.list_targets") as listing:
        with pytest.raises(ValueError, match=message):
            await spec.fn(pattern, replacement, "*.txt", dry_run=False)

    listing.assert_not_called()
