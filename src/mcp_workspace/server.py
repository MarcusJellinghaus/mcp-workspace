"""MCP server exposing workspace file, search, git, and GitHub tools."""

import asyncio
import functools
import inspect
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp_coder_utils.log_utils import log_function_call
from mcp_coder_utils.tool_spec import ToolSpec

from mcp_workspace.file_tools import DEFAULT_READ_MAX_LINES
from mcp_workspace.reference_projects import (
    DEFAULT_REFERENCE_FETCH_INTERVAL_MINUTES,
    ReferenceProject,
)
from mcp_workspace.toolset import tool_specs
from mcp_workspace.toolset._github_common import preload_github_modules

# Initialize loggers
logger = logging.getLogger(__name__)

_INSTRUCTIONS = (
    "This server provides file operations in one workspace directory. It "
    "also exposes reference projects: sibling codebases configured at "
    "startup, whose files are readable and searchable read-only. A git "
    "reference project's files are read from its upstream default branch, "
    "fetched automatically, not from the local working tree. Most are "
    "local checkouts of GitHub repositories, so their history is available "
    "through git() and their GitHub issues and pull requests are reachable, "
    "with issues writable. Answer questions about another repo from its "
    "reference project instead of asking the user; call get_reference_projects() "
    "for the names, then pass one as reference_name. Gitignored paths are "
    "refused unless the project's .mcp-file-access exposes them; its rules can "
    "also make paths read-only, and only the user can change that file."
)


_GITHUB_GROUP = "workspace.github"
# Sync tools outside the GitHub group that also wait on GitHub requests.
_THREADED_EXTRA = frozenset({"get_base_branch"})


def _runs_in_thread(spec: ToolSpec) -> bool:
    """GitHub group or get_base_branch, and not already async.

    Args:
        spec: The spec to check.

    Returns:
        True when the sink must run the tool in a worker thread.
    """
    if inspect.iscoroutinefunction(spec.fn):
        return False
    return spec.group == _GITHUB_GROUP or spec.name in _THREADED_EXTRA


class FastMCPSink:
    """ToolSink that registers each spec on a FastMCP server.

    GitHub tools are sync and wait on the network, so the sink runs them in a
    worker thread: a slow GitHub call no longer blocks the event loop and the
    other tools. GitHub writes run one at a time, in the order sent.
    """

    def __init__(self, mcp: FastMCP) -> None:
        self._mcp = mcp
        # Created here, bound to the running loop on first use (Python 3.10+).
        self._github_write_lock = asyncio.Lock()

    def add(self, spec: ToolSpec) -> None:
        """Register one spec under its name and description.

        Args:
            spec: The spec to register.
        """
        fn = self._threaded(spec) if _runs_in_thread(spec) else spec.fn
        self._mcp.add_tool(fn, name=spec.name, description=spec.description)

    def _threaded(self, spec: ToolSpec) -> Callable[..., Awaitable[Any]]:
        """Wrap a sync tool so it runs in a worker thread.

        ``functools.wraps`` keeps name, docstring and ``__wrapped__``, so
        ``inspect.signature`` and FastMCP's schema stay those of ``spec.fn``.
        Writes wait on the sink's asyncio lock without holding a pool thread.

        Args:
            spec: Sync spec to wrap.

        Returns:
            An async callable taking the tool's keyword arguments.
        """
        fn = spec.fn
        lock = self._github_write_lock

        @functools.wraps(fn)
        async def wrapper(**kwargs: Any) -> Any:
            def run() -> Any:
                # Parallel first calls would otherwise import the GitHub
                # modules concurrently: "partially initialized module".
                preload_github_modules()
                return fn(**kwargs)

            if spec.read_only:
                return await asyncio.to_thread(run)
            async with lock:
                return await asyncio.to_thread(run)

        return wrapper


def create_server(project_dir: Path, **settings: Any) -> FastMCP:
    """Build a FastMCP server with every workspace tool registered.

    Args:
        project_dir: Workspace root the tools operate in.
        **settings: Keyword settings forwarded to tool_specs.

    Returns:
        A new FastMCP server.
    """
    mcp = FastMCP("File System Service", instructions=_INSTRUCTIONS)
    sink = FastMCPSink(mcp)
    for spec in tool_specs(project_dir, **settings):
        sink.add(spec)
    return mcp


@log_function_call
def run_server(
    project_dir: Path,
    reference_projects: dict[str, ReferenceProject] | None = None,
    file_size_limit: int | None = None,
    fail_on_reviews: bool = False,
    enforce_base_branch_format: bool = True,
    read_max_lines: int | None = DEFAULT_READ_MAX_LINES,
    reference_fetch_interval_minutes: int = DEFAULT_REFERENCE_FETCH_INTERVAL_MINUTES,
) -> None:
    """Run the MCP server with the given project directory and optional reference projects.

    Args:
        project_dir: Path to the project directory
        reference_projects: Optional dictionary mapping project names to directory paths
        file_size_limit: Optional per-project default line limit for check_file_size
        fail_on_reviews: Per-server default for check_branch_status' review gate
        enforce_base_branch_format: Server-wide default for rejecting a malformed
            Base Branch section in github_issue_create / github_issue_edit
        read_max_lines: Full-read line limit for read_file and
            read_reference_file; None or 0 means no limit
        reference_fetch_interval_minutes: Minutes between automatic fetches
            of a reference project before it is read; 0 turns auto-fetch off
    """
    logger.debug("Entering run_server function")

    logger.info(
        "Server settings: project_dir=%s, file_size_limit=%s, read_max_lines=%s, "
        "fail_on_reviews=%s, enforce_base_branch_format=%s, "
        "reference_fetch_interval_minutes=%s",
        project_dir,
        file_size_limit,
        read_max_lines,
        fail_on_reviews,
        enforce_base_branch_format,
        reference_fetch_interval_minutes,
    )
    for project_name, project in (reference_projects or {}).items():
        logger.info("Reference project '%s' set to: %s", project_name, project.path)

    mcp = create_server(
        project_dir,
        reference_projects=reference_projects,
        file_size_limit=file_size_limit,
        fail_on_reviews=fail_on_reviews,
        enforce_base_branch_format=enforce_base_branch_format,
        read_max_lines=read_max_lines,
        reference_fetch_interval_minutes=reference_fetch_interval_minutes,
    )

    # Run the server
    logger.info("Starting MCP server")
    logger.debug("About to call mcp.run()")
    mcp.run()
    logger.debug(
        "After mcp.run() call - this line will only execute if mcp.run() returns"
    )
