"""The server runs GitHub tools in worker threads; writes keep their order.

A slow GitHub call must not block the event loop, so other tools answer while
it runs. GitHub writes share one lock per server and run in send order. The
GitHub modules are imported once under a lock, so two parallel first calls in
a fresh process both succeed.
"""

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from mcp.server.fastmcp import FastMCP
from mcp_coder_utils.tool_spec import tool_spec

from mcp_workspace import traffic_log
from mcp_workspace.server import FastMCPSink, create_server
from mcp_workspace.toolset import tool_specs

REPO_ROOT = Path(__file__).resolve().parents[1]
# Upper bound for a held tool, so a regression fails instead of hanging.
HOLD_SECONDS = 30


def _text(result: Any) -> str:
    """Return the text of a FastMCP ``call_tool`` result."""
    content = result[0] if isinstance(result, tuple) else result
    return "".join(getattr(block, "text", "") for block in content)


def _hold_tool(
    name: str, started: threading.Event, release: threading.Event, read_only: bool
) -> Any:
    """Build a GitHub-group spec whose body blocks until ``release`` is set."""

    def hold() -> str:
        """Block until released."""
        started.set()
        release.wait(HOLD_SECONDS)
        return "held"

    return tool_spec(hold, group="workspace.github", read_only=read_only, name=name)


def _search_files_spec(project_dir: Path) -> Any:
    """Return the real search_files spec for ``project_dir``."""
    return next(s for s in tool_specs(project_dir) if s.name == "search_files")


@pytest.mark.asyncio
async def test_search_files_answers_while_github_tool_runs(tmp_path: Path) -> None:
    (tmp_path / "f.txt").write_text("needle\n", encoding="utf-8")
    started, release = threading.Event(), threading.Event()
    mcp = FastMCP("threads")
    sink = FastMCPSink(mcp)
    sink.add(_hold_tool("github_hold", started, release, read_only=True))
    sink.add(_search_files_spec(tmp_path))

    held = asyncio.create_task(mcp.call_tool("github_hold", {}))
    try:
        assert await asyncio.to_thread(started.wait, HOLD_SECONDS)
        found = await mcp.call_tool("search_files", {"pattern": "needle"})

        assert not release.is_set()
        assert "f.txt" in _text(found)
    finally:
        release.set()
    assert _text(await held) == "held"


def _write_tool(index: int, order: list[int]) -> Any:
    """Build a GitHub write spec that appends ``index`` after a short pause.

    Earlier writes pause longer, so without the lock they would finish last.
    """

    def write() -> str:
        """Record this write."""
        time.sleep((5 - index) * 0.02)
        order.append(index)
        return f"w{index}"

    return tool_spec(
        write, group="workspace.github", read_only=False, name=f"github_w{index}"
    )


@pytest.mark.asyncio
async def test_github_writes_run_in_order_reads_do_not_wait() -> None:
    order: list[int] = []
    mcp = FastMCP("writes")
    sink = FastMCPSink(mcp)
    for index in range(5):
        sink.add(_write_tool(index, order))

    results = await asyncio.gather(
        *(mcp.call_tool(f"github_w{index}", {}) for index in range(5))
    )

    assert order == [0, 1, 2, 3, 4]
    assert [_text(r) for r in results] == [f"w{index}" for index in range(5)]

    started, release = threading.Event(), threading.Event()
    sink.add(_hold_tool("github_write_hold", started, release, read_only=False))
    sink.add(
        tool_spec(
            lambda: "read",
            group="workspace.github",
            read_only=True,
            name="github_quick_read",
            description="Answer at once.",
        )
    )
    held = asyncio.create_task(mcp.call_tool("github_write_hold", {}))
    try:
        assert await asyncio.to_thread(started.wait, HOLD_SECONDS)
        read = await mcp.call_tool("github_quick_read", {})

        assert not release.is_set()
        assert _text(read) == "read"
    finally:
        release.set()
    assert _text(await held) == "held"


@pytest.mark.asyncio
async def test_github_tool_schemas_unchanged(tmp_path: Path) -> None:
    direct = FastMCP("direct")
    for spec in tool_specs(tmp_path):
        direct.add_tool(spec.fn, name=spec.name, description=spec.description)

    served = await create_server(tmp_path).list_tools()
    expected = await direct.list_tools()

    assert [t.model_dump() for t in served] == [t.model_dump() for t in expected]


@pytest.mark.asyncio
async def test_tool_frame_runs_in_worker_thread(tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    def record(*_args: Any, **_kwargs: Any) -> Any:
        seen["chain"] = traffic_log._call_chain()  # pylint: disable=protected-access
        seen["thread"] = threading.current_thread()
        raise ValueError("stop here")

    mcp = create_server(tmp_path)
    with patch("mcp_workspace.toolset.github_read.issue_manager", record):
        result = await mcp.call_tool("github_issue_list", {})

    assert "stop here" in _text(result)
    assert seen["thread"] is not threading.main_thread()
    assert "github_read.register.<locals>.github_issue_list" in seen["chain"]


_FRESH_SCRIPT = """
import asyncio
import json
import logging
import subprocess
import sys
from pathlib import Path

tmp = Path(sys.argv[1])
logging.basicConfig(filename=str(tmp / "debug.log"), level=logging.DEBUG)

repo = tmp / "repo"
repo.mkdir()


def git(*args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def commit(name):
    (repo / name).write_text(name + "\\n", encoding="utf-8")
    git("add", name)
    git("commit", "-m", name)


git("init")
git("symbolic-ref", "HEAD", "refs/heads/main")
git("config", "user.name", "Test User")
git("config", "user.email", "test@example.com")
git("config", "commit.gpgsign", "false")
git("remote", "add", "origin", "https://github.com/owner/repo.git")
# Fetches (check_branch_status) go to a local bare repo; the configured URL,
# which names the GitHub repository, stays as it is.
bare = tmp / "origin.git"
subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
git("config", f"url.{bare.as_posix()}.insteadOf", "https://github.com/owner/repo.git")
commit("a.txt")
git("checkout", "-b", "develop")
commit("b.txt")
git("checkout", "-b", "5-x")
commit("c.txt")
git("push", "origin", "main", "develop")

from tests._fake_github_api import FakeGitHubApi

api_repo = "https://api.github.com/repos/owner/repo"
fake = FakeGitHubApi()
fake.route("GET", "/repos/owner/repo", 200, {
    "id": 1,
    "name": "repo",
    "full_name": "owner/repo",
    "owner": {"login": "owner", "type": "User"},
    "url": api_repo,
    "html_url": "https://github.com/owner/repo",
    "default_branch": "main",
})
fake.route("GET", "/repos/owner/repo/issues/5", 200, {
    "id": 5,
    "number": 5,
    "title": "Fresh process issue",
    "body": "Plain body without sections.",
    "state": "open",
    "labels": [],
    "assignees": [],
    "user": {"login": "owner", "type": "User"},
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-01-01T00:00:00Z",
    "closed_at": None,
    "html_url": "https://github.com/owner/repo/issues/5",
    "url": api_repo + "/issues/5",
    "repository_url": api_repo,
    "locked": False,
    "author_association": "OWNER",
    "comments": 0,
})
fake.route("GET", "/repos/owner/repo/issues/5/comments", 200, [])
fake.route("POST", "/graphql", 200, {"data": {"repository": {"issue": None}}})
fake.install_global()

from mcp_workspace.server import create_server


def text(result):
    content = result[0] if isinstance(result, tuple) else result
    return "".join(getattr(block, "text", "") for block in content)


async def main():
    mcp = create_server(repo)
    base, view, status = await asyncio.gather(
        mcp.call_tool("get_base_branch", {}),
        mcp.call_tool("github_issue_view", {"number": 5}),
        mcp.call_tool("check_branch_status", {"ci_timeout": 0, "pr_timeout": 0}),
    )
    (tmp / "result.json").write_text(
        json.dumps({"base": text(base), "view": text(view), "status": text(status)}),
        encoding="utf-8",
    )


asyncio.run(main())
"""


@pytest.mark.git_integration
def test_fresh_process_first_calls_both_succeed(tmp_path: Path) -> None:
    script = tmp_path / "fresh_first_calls.py"
    script.write_text(_FRESH_SCRIPT, encoding="utf-8")
    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": os.pathsep.join([str(REPO_ROOT / "src"), str(REPO_ROOT)]),
            "GITHUB_TOKEN": "dummy",
            "HOME": str(tmp_path),
            "USERPROFILE": str(tmp_path),
        }
    )

    proc = subprocess.run(
        [sys.executable, str(script), str(tmp_path)],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=180,
        check=False,
    )

    output = proc.stdout + proc.stderr
    assert proc.returncode == 0, output
    debug_log = (tmp_path / "debug.log").read_text(encoding="utf-8")
    for text in (output, debug_log):
        assert "partially initialized" not in text
        assert "cannot import name" not in text
    result = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    assert result["base"] == "develop"
    assert not result["view"].startswith("Error:")
    assert "#5" in result["view"]
    assert result["status"]
    assert "partially initialized" not in result["status"]
    assert "cannot import name" not in result["status"]
