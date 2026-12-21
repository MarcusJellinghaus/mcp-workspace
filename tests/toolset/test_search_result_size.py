"""End to end: search_files text stays within 30,000 characters.

The engine measures results as ``json.dumps(indent=2)``; FastMCP serializes
them with ``pydantic_core.to_json(indent=2)``. These tests pin that the text a
client receives stays within the limit, whatever the parameters.
"""

from pathlib import Path
from typing import Any

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult, TextContent

from mcp_workspace.server import create_server

LIMIT = 30_000

# Quotes, backslashes and tabs are escaped in JSON; non-ASCII characters are
# escaped by json.dumps but written raw by pydantic_core.
_LINE = 'hit "quoted" \\back\\slash\\ \ttab äöü € 日本語 ' + "x" * 40


@pytest.fixture
def big_project(tmp_path: Path) -> Path:
    """Many files in several folders, every line matching ``hit``."""
    for folder in range(6):
        directory = tmp_path / f"folder_{folder}" / "nested_package"
        directory.mkdir(parents=True)
        for index in range(250):
            name = f"a_rather_long_module_name_{index:04d}_ä.txt"
            (directory / name).write_text(
                "\n".join(f"{_LINE} {n}" for n in range(12)) + "\n",
                encoding="utf-8",
            )
    return tmp_path


async def _search(project: Path, arguments: dict[str, Any]) -> CallToolResult:
    mcp = create_server(project)
    async with create_connected_server_and_client_session(mcp) as session:
        result = await session.call_tool("search_files", arguments)
    assert not result.isError
    return result


def _text(result: CallToolResult) -> str:
    content = result.content[0]
    assert isinstance(content, TextContent)
    return content.text


@pytest.mark.asyncio
async def test_content_search_with_lifted_limits_fits(big_project: Path) -> None:
    result = await _search(
        big_project,
        {
            "pattern": "hit",
            "max_results": 100_000,
            "max_result_lines": 100_000,
            "context_lines": 5,
        },
    )

    assert len(_text(result)) <= LIMIT
    assert result.structuredContent is not None
    assert result.structuredContent["truncated"] is True
    assert result.structuredContent["hints"]


@pytest.mark.asyncio
async def test_output_files_fits(big_project: Path) -> None:
    result = await _search(
        big_project,
        {"pattern": "hit", "max_results": 100_000, "output": "files"},
    )

    assert len(_text(result)) <= LIMIT
    assert result.structuredContent is not None
    assert result.structuredContent["truncated"] is True


@pytest.mark.asyncio
async def test_glob_only_fits(big_project: Path) -> None:
    result = await _search(big_project, {"glob": "**/*.txt", "max_results": 100_000})

    assert len(_text(result)) <= LIMIT
    assert result.structuredContent is not None
    assert result.structuredContent["truncated"] is True
