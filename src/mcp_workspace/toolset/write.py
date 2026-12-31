"""Tool group workspace.write: save_file, edit_file, append_file, replace_in_files."""

import asyncio
import contextlib
import logging
from typing import Annotated

from mcp_coder_utils.log_utils import log_function_call
from mcp_coder_utils.tool_spec import ToolSink, tool_spec
from pydantic import Field

from mcp_workspace.file_tools import append_file as append_file_util
from mcp_workspace.file_tools import edit_file as edit_file_util
from mcp_workspace.file_tools import save_file as save_file_util
from mcp_workspace.file_tools.replace import (
    compile_replacement,
    list_targets,
    run_replace,
)
from mcp_workspace.toolset._context import WorkspaceContext, check_writable

logger = logging.getLogger(__name__)


def register(sink: ToolSink, ctx: WorkspaceContext) -> None:
    """Register the workspace.write tools bound to ctx.

    Args:
        sink: Receives one ToolSpec per tool.
        ctx: Settings and state the tools are bound to.
    """

    @log_function_call
    def save_file(
        file_path: Annotated[
            str,
            Field(
                description=(
                    "Path to the file to write to (relative to project directory)"
                )
            ),
        ],
        content: Annotated[str, Field(description="Content to write to the file")],
    ) -> bool:
        """Write a file, creating parent directories as needed.

        Auto-creates parent directories if they do not exist.

        Line endings: overwriting a file with line breaks keeps its dominant
        ending; a new file, a tie, or no line breaks follows .gitattributes
        eol=, else LF.

        Returns:
            True if the file was written successfully

        Raises:
            ValueError: If file_path is not a non-empty string or content is
                not a string, or file_path is gitignored and
                not exposed read-write by .mcp-file-access, or read-only by it
                ("No write access to '<path>' (…)").
        """
        if not file_path or not isinstance(file_path, str):
            logger.error("Invalid file path parameter: %s", file_path)
            raise ValueError(
                f"File path must be a non-empty string, got {type(file_path)}"
            )

        if content is None:  # defense-in-depth for direct callers
            logger.warning("Content is None, treating as empty string")  # type: ignore[unreachable]
            content = ""
        elif not isinstance(content, str):
            logger.error("Invalid content type: %s", type(content))  # type: ignore[unreachable]
            raise ValueError(f"Content must be a string, got {type(content)}")

        check_writable(ctx, file_path)

        logger.info("Writing to file: %s", file_path)
        try:
            success = save_file_util(file_path, content, project_dir=ctx.project_dir)
            return success
        except Exception as e:
            logger.error("Error writing to file: %s", str(e))
            raise

    @log_function_call
    def append_file(
        file_path: Annotated[
            str,
            Field(
                description=(
                    "Path to the file to append to (relative to project directory)"
                )
            ),
        ],
        content: Annotated[str, Field(description="Content to append to the file")],
    ) -> bool:
        """Append content to the end of a file.

        Appends without touching existing bytes; the appended text uses the
        file's dominant ending (tie or no line breaks → .gitattributes eol=,
        else LF). No newline is inserted before it.

        Returns:
            True if the content was appended successfully

        Raises:
            ValueError: If file_path is not a non-empty string or content is
                not a string, or file_path is gitignored and
                not exposed read-write by .mcp-file-access, or read-only by it
                ("No write access to '<path>' (…)").
        """
        if not file_path or not isinstance(file_path, str):
            logger.error("Invalid file path parameter: %s", file_path)
            raise ValueError(
                f"File path must be a non-empty string, got {type(file_path)}"
            )

        if content is None:  # defense-in-depth for direct callers
            logger.warning("Content is None, treating as empty string")  # type: ignore[unreachable]
            content = ""
        elif not isinstance(content, str):
            logger.error("Invalid content type: %s", type(content))  # type: ignore[unreachable]
            raise ValueError(f"Content must be a string, got {type(content)}")

        check_writable(ctx, file_path)

        logger.info("Appending to file: %s", file_path)
        try:
            success = append_file_util(file_path, content, project_dir=ctx.project_dir)
            return success
        except Exception as e:
            logger.error("Error appending to file: %s", str(e))
            raise

    @log_function_call
    async def edit_file(
        file_path: Annotated[
            str,
            Field(
                description="Path to the file to edit (relative to project directory)"
            ),
        ],
        old_string: Annotated[str, Field(description="Exact text to find and replace")],
        new_string: Annotated[str, Field(description="Replacement text")],
        replace_all: Annotated[
            bool,
            Field(
                description=(
                    "Replace all occurrences instead of requiring unique match"
                )
            ),
        ] = False,
    ) -> str:
        """Edit a file by exact string match; replace_all for multiple matches.

        Finds old_string in the file and replaces it with new_string.
        Empty old_string inserts new_string at the beginning of the file.
        Raises ValueError if old_string matches multiple locations
        (use replace_all=True to replace all).

        Line endings: an existing file with line breaks keeps its dominant
        ending; a tie or no line breaks follows .gitattributes eol=, else LF.
        Matching and the returned diff use LF.

        Returns:
            Git-style unified diff showing the changes, or a message
            if the edit was already applied.

        Raises:
            ValueError: If file_path is not a non-empty string, or file_path
                is gitignored and not exposed read-write by .mcp-file-access,
                or read-only by it ("No write access to '<path>' (…)").
        """
        if not file_path or not isinstance(file_path, str):
            raise ValueError(
                f"File path must be a non-empty string, got {type(file_path)}"
            )

        check_writable(ctx, file_path)

        abs_path = str((ctx.project_dir / file_path).resolve())
        lock = ctx.file_locks.setdefault(abs_path, asyncio.Lock())
        async with lock:
            return edit_file_util(
                file_path, old_string, new_string, replace_all, ctx.project_dir
            )

    @log_function_call
    async def replace_in_files(
        pattern: Annotated[
            str,
            Field(description="Python regular expression, matched within each line"),
        ],
        replacement: Annotated[
            str,
            Field(
                description=(
                    "Replacement template; may refer to groups (\\1, \\g<name>). "
                    "Double a backslash that is meant literally."
                )
            ),
        ],
        glob: Annotated[
            str,
            Field(
                description=(
                    "Files to work on, with gitignore/wildmatch semantics as in "
                    "search_files"
                )
            ),
        ],
        dry_run: Annotated[
            bool,
            Field(description="Preview without writing (default); false writes"),
        ] = True,
        expected_count: Annotated[
            int | None,
            Field(
                description=(
                    "Number of matched places expected; a real run with another "
                    "number writes nothing"
                )
            ),
        ] = None,
    ) -> str:
        r"""Regex find and replace across the files matching a glob, line by line.

        Preview is the default, unlike copy_reference_files and move_symbol:
        pass dry_run=False to write.

        Matching:
        - Line by line: no replacement across lines; a line can be emptied
          but not removed.
        - The line break is not part of the line, so `foo\s` can match in
          search_files at a line end but not here.
        - An invalid regex is an error; inline flags such as (?i) work; any
          empty match refuses the call.
        - Backslashes in replacement need doubling; a line break in it is
          written as the file's main ending.
        - expected_count counts matched places, search_files counts matching
          lines.

        A real run is all or nothing on a failed write; a killed process can
        leave a partial result. Changed files that git diff does not show are
        marked.

        Returns:
            Preview: match counts per file, sample lines, skipped files, and
            why a real run would be refused. Real run: match counts per file.

        Raises:
            ValueError: If the pattern, replacement or glob is invalid, a match
                is empty, or a real run finds another count than
                expected_count. A real run is also refused, writing nothing,
                when a file with matches has no write permission, is
                not exposed read-write by .mcp-file-access, or is read-only by
                it ("No write access to '<path>' (…)").
            OSError: If a write fails.
        """  # noqa: DOC502 - raised by file_tools.replace
        regex = compile_replacement(pattern, replacement)
        targets = list_targets(ctx.project_dir, glob)

        async with contextlib.AsyncExitStack() as locks:
            if not dry_run:
                # A link is skipped by the run, so its target needs no lock
                paths = {
                    str((ctx.project_dir / rel).resolve())
                    for rel in targets.files
                    if not (ctx.project_dir / rel).is_symlink()
                }
                # One fixed order, so two runs never wait for each other
                for path in sorted(paths):
                    lock = ctx.file_locks.setdefault(path, asyncio.Lock())
                    await locks.enter_async_context(lock)
            return run_replace(
                ctx.project_dir,
                targets,
                regex,
                replacement,
                dry_run=dry_run,
                expected_count=expected_count,
            )

    for fn in (save_file, edit_file, append_file, replace_in_files):
        sink.add(tool_spec(fn, group="workspace.write", read_only=False))
