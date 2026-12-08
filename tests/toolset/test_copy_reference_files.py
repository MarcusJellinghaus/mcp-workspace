"""Acceptance tests for the copy_reference_files tool."""

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import git
import pytest
from mcp_coder_utils.tool_spec import ToolSpec

from mcp_workspace.file_tools.byte_writer import write_bytes_atomically
from mcp_workspace.git_operations.origin_fetch import FetchOutcome
from mcp_workspace.reference_projects import ReferenceProject
from mcp_workspace.toolset import tool_specs
from mcp_workspace.toolset.reference_copy import CopyItem

pytestmark = pytest.mark.git_integration

NAME = "ref"
SCRIPT = "tools/reinstall_local.sh"
SCRIPT_BYTES = b"#!/bin/sh\necho reinstall\n"
Files = list[dict[str, str]]

LINE_ENDINGS_NOTE = "line endings differ from what checkout would write"
_RUN_MODULE = "mcp_workspace.toolset._reference_copy_run"
_FETCH_TARGET = "mcp_workspace.git_operations.origin_fetch.fetch_origin"


def _git(path: Path, *args: str) -> str:
    """Run a git command in ``path`` and return its stdout."""
    return str(git.Git(path).execute(["git", *args]))


def _pair(source: str, destination: str | None = None) -> dict[str, str]:
    return {"source": source, "destination": destination or source}


def _configure(path: Path, file_mode: bool) -> None:
    """Set identity, no signing, no autocrlf and ``core.fileMode``, without git."""
    with git.Repo(path) as repo, repo.config_writer() as cfg:
        cfg.set_value("user", "name", "Test User")
        cfg.set_value("user", "email", "test@example.com")
        cfg.set_value("commit", "gpgsign", "false")
        cfg.set_value("core", "autocrlf", "false")
        cfg.set_value("core", "fileMode", str(file_mode).lower())


@pytest.fixture(scope="module")
def ref(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Reference repo whose ``origin/main`` holds the copy sources.

    Module-scoped: the tests only read it, and the fetch is patched out.
    """
    base = tmp_path_factory.mktemp("reference")
    origin = base / "origin.git"
    git.Repo.init(origin, bare=True).close()
    up = base / "up"
    git.Repo.init(up).close()
    _configure(up, file_mode=True)
    (up / "tools").mkdir()
    (up / SCRIPT).write_bytes(SCRIPT_BYTES)
    (up / "run.bat").write_bytes(b"@echo off\necho hi\n")
    (up / "a.txt").write_bytes(b"alpha\n")
    (up / "b.txt").write_bytes(b"beta\n")
    _git(up, "add", "--", SCRIPT, "run.bat", "a.txt", "b.txt")
    _git(up, "update-index", "--chmod=+x", SCRIPT)
    _git(up, "commit", "-q", "-m", "sources")
    blob = _git(up, "rev-parse", "HEAD:a.txt")
    head = _git(up, "rev-parse", "HEAD")
    _git(up, "update-index", "--add", "--cacheinfo", f"120000,{blob},link")
    _git(up, "update-index", "--add", "--cacheinfo", f"160000,{head},sub")
    _git(up, "commit", "-q", "-m", "link and gitlink")
    _git(up, "remote", "add", "origin", str(origin))
    _git(up, "push", "-q", "origin", "HEAD:refs/heads/main")
    _git(up, "fetch", "-q", "origin")
    return up


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    """Committed git workspace, ``core.fileMode=false``, eol / filter / access rules."""
    path = tmp_path / "ws"
    git.Repo.init(path).close()
    _configure(path, file_mode=False)
    (path / ".gitattributes").write_bytes(b"*.bat text eol=crlf\n*.lfs filter=lfs\n")
    (path / ".gitignore").write_bytes(b"secret.txt\n")
    (path / ".mcp-file-access").write_bytes(b"read-only /locked.txt\n")
    _git(path, "add", "--", ".gitattributes", ".gitignore", ".mcp-file-access")
    _git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture
def specs(ws: Path, ref: Path) -> Iterator[dict[str, ToolSpec]]:
    """The tools of ``ws``, with ``ref`` and a reference folder inside ``ws``."""
    projects = {
        NAME: ReferenceProject(name=NAME, path=ref),
        "vendored": ReferenceProject(name="vendored", path=ws / "vendor"),
    }
    with (
        patch(
            "mcp_workspace.toolset.reference.ensure_available",
            new_callable=AsyncMock,
            return_value=False,
        ),
        patch(_FETCH_TARGET, return_value=FetchOutcome(True, None)),
    ):
        yield {s.name: s for s in tool_specs(ws, reference_projects=projects)}


def _copy(specs: dict[str, ToolSpec], files: Any, **kwargs: Any) -> dict[str, Any]:
    result: dict[str, Any] = asyncio.run(
        specs["copy_reference_files"].fn(reference_name=NAME, files=files, **kwargs)
    )
    return result


def _outcomes(result: dict[str, Any]) -> list[str]:
    return [item["outcome"] for item in result["items"]]


def _index_line(ws_path: Path, rel: str) -> str:
    return _git(ws_path, "ls-files", "-s", "--", rel)


def _snapshot(path: Path) -> dict[str, bytes]:
    """Every file under ``path``, ``.git`` included, with its bytes."""
    return {
        str(file.relative_to(path)): file.read_bytes()
        for file in path.rglob("*")
        if file.is_file()
    }


def _track(ws_path: Path, rel: str, data: bytes) -> None:
    """Write ``rel`` and stage it (mode 100644 under core.fileMode=false)."""
    (ws_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (ws_path / rel).write_bytes(data)
    _git(ws_path, "add", "--", rel)


def test_executable_is_written_staged_and_committed(
    specs: dict[str, ToolSpec], ws: Path
) -> None:
    """1. A 100755 script hashes to its blob, is staged 100755 and commits so."""
    result = _copy(specs, [_pair(SCRIPT)])

    item = result["items"][0]
    assert (item["outcome"], item["mode"], item["staged"]) == (
        "created",
        "100755",
        True,
    )
    assert _git(ws, "hash-object", f"--path={SCRIPT}", "--", SCRIPT) == item["blob"]
    assert _index_line(ws, SCRIPT).startswith("100755 ")

    asyncio.run(specs["git_commit"].fn(message="Add script", paths=[SCRIPT]))
    assert _git(ws, "ls-tree", "HEAD", "--", SCRIPT).startswith("100755 ")


def test_bat_written_crlf_then_identical(specs: dict[str, ToolSpec], ws: Path) -> None:
    """2. An LF .bat at ``eol=crlf`` is CRLF on disk; a dry run then is identical."""
    assert _outcomes(_copy(specs, [_pair("run.bat")])) == ["created"]
    assert (ws / "run.bat").read_bytes() == b"@echo off\r\necho hi\r\n"

    item = _copy(specs, [_pair("run.bat")], dry_run=True)["items"][0]
    assert item["outcome"] == "identical"
    assert LINE_ENDINGS_NOTE not in item["notes"]
    assert not any(note.startswith("line endings:") for note in item["notes"])


def test_one_commit_and_refusal_does_not_stop_the_rest(
    specs: dict[str, ToolSpec], ws: Path, ref: Path
) -> None:
    """3. All items come from one commit; a refused item leaves the others."""
    result = _copy(
        specs, [_pair("a.txt"), _pair("missing.txt", "m.txt"), _pair("b.txt")]
    )

    commit = _git(ref, "rev-parse", "origin/main")
    assert result["commit"] == commit
    assert result["ref"] == "origin/main"
    assert _outcomes(result) == ["created", "refused", "created"]
    assert "missing.txt" in result["items"][1]["reason"]
    assert result["items"][0]["blob"] == _git(ref, "rev-parse", f"{commit}:a.txt")
    assert result["items"][2]["blob"] == _git(ref, "rev-parse", f"{commit}:b.txt")
    assert (ws / "a.txt").read_bytes() == b"alpha\n"
    assert (ws / "b.txt").read_bytes() == b"beta\n"
    assert not (ws / "m.txt").exists()


def test_duplicate_destination(specs: dict[str, ToolSpec], ws: Path) -> None:
    """4. ``./x`` and ``x`` are one file: the second is refused."""
    result = _copy(specs, [_pair("a.txt", "./x"), _pair("b.txt", "x")])

    assert _outcomes(result) == ["created", "refused"]
    assert result["items"][1]["reason"] == (
        "duplicate destination (same file as item 1)"
    )
    assert (ws / "x").read_bytes() == b"alpha\n"


def test_dry_run_reports_identical_create_and_change(
    specs: dict[str, ToolSpec], ws: Path
) -> None:
    """5. Identical, would_create, and a change with diff, mode and line endings."""
    (ws / "a.txt").write_bytes(b"alpha\n")
    _track(ws, SCRIPT, b"#!/bin/sh\r\necho old\r\n")

    result = _copy(specs, [_pair("a.txt"), _pair("b.txt"), _pair(SCRIPT)], dry_run=True)

    assert _outcomes(result) == ["identical", "would_create", "would_overwrite"]
    assert result["items"][1]["diff"] is None
    changed = result["items"][2]
    assert changed["reason"] == "a real copy needs overwrite=True"
    assert "-echo old" in changed["diff"]
    assert "+echo reinstall" in changed["diff"]
    assert "mode 100644 → 100755" in changed["notes"]
    assert "line endings: destination CRLF, checkout writes LF" in changed["notes"]


def test_dry_run_writes_nothing(specs: dict[str, ToolSpec], ws: Path) -> None:
    """6. No file, no index entry and no object is written by a dry run."""
    _track(ws, "a.txt", b"old\n")
    files_before = _snapshot(ws)
    index_before = _git(ws, "ls-files", "-s")

    result = _copy(
        specs,
        [_pair("a.txt"), _pair(SCRIPT), _pair("run.bat")],
        dry_run=True,
        overwrite=True,
    )

    assert _outcomes(result) == ["would_overwrite", "would_create", "would_create"]
    assert _snapshot(ws) == files_before
    assert _git(ws, "ls-files", "-s") == index_before


def test_read_only_and_gitignored_destinations(
    specs: dict[str, ToolSpec], ws: Path
) -> None:
    """7. Read-only: refused for real, flagged in a dry run; gitignored: refused."""
    files = [_pair("a.txt", "locked.txt"), _pair("b.txt", "secret.txt")]

    dry = _copy(specs, files, dry_run=True)
    assert (dry["items"][0]["outcome"], dry["items"][0]["reason"]) == (
        "would_create",
        "read-only — a real copy would be refused",
    )
    assert dry["items"][1]["outcome"] == "refused"
    assert "gitignore" in dry["items"][1]["reason"]

    real = _copy(specs, files)
    assert (real["items"][0]["outcome"], real["items"][0]["reason"]) == (
        "refused",
        "read-only",
    )
    assert real["items"][1]["outcome"] == "refused"
    assert "gitignore" in real["items"][1]["reason"]
    assert not (ws / "locked.txt").exists()
    assert not (ws / "secret.txt").exists()


def test_differing_destinations_need_overwrite(
    specs: dict[str, ToolSpec], ws: Path
) -> None:
    """8. Tracked and untracked destinations that differ are refused without overwrite."""
    _track(ws, "t.txt", b"other\n")
    (ws / "u.txt").write_bytes(b"other\n")
    files = [_pair("a.txt", "t.txt"), _pair("a.txt", "u.txt")]

    dry = _copy(specs, files, dry_run=True)
    assert _outcomes(dry) == ["would_overwrite", "would_overwrite"]

    real = _copy(specs, files)
    assert _outcomes(real) == ["refused", "refused"]
    assert all("pass overwrite=True" in item["reason"] for item in real["items"])
    assert (ws / "t.txt").read_bytes() == b"other\n"
    assert (ws / "u.txt").read_bytes() == b"other\n"

    assert _outcomes(_copy(specs, files, overwrite=True)) == [
        "overwritten",
        "overwritten",
    ]
    assert (ws / "t.txt").read_bytes() == b"alpha\n"


def test_tracked_mode_only_difference(specs: dict[str, ToolSpec], ws: Path) -> None:
    """9. A tracked 100644 copy of a 100755 source: refused, then mode_set."""
    _track(ws, SCRIPT, SCRIPT_BYTES)
    files = [_pair(SCRIPT), _pair("a.txt")]

    refused = _copy(specs, files)
    assert _outcomes(refused) == ["refused", "created"]
    assert "mode 100644 → 100755" in refused["items"][0]["reason"]
    assert _index_line(ws, SCRIPT).startswith("100644 ")

    result = _copy(specs, files, overwrite=True)
    assert _outcomes(result) == ["mode_set", "identical"]
    assert result["items"][0]["staged"] is True
    assert _index_line(ws, SCRIPT).startswith("100755 ")


def test_untracked_identical_executable_is_mode_set(
    specs: dict[str, ToolSpec], ws: Path
) -> None:
    """10. An untracked identical copy of a 100755 source: mode_set without overwrite."""
    (ws / "tools").mkdir()
    (ws / SCRIPT).write_bytes(SCRIPT_BYTES)

    item = _copy(specs, [_pair(SCRIPT)])["items"][0]

    assert (item["outcome"], item["staged"]) == ("mode_set", True)
    assert _index_line(ws, SCRIPT).startswith("100755 ")


def test_write_error_fails_one_item(specs: dict[str, ToolSpec], ws: Path) -> None:
    """11. An OSError on one write fails that item; the others complete."""

    def fake_write(abs_path: Path, data: bytes, executable: bool) -> None:
        if abs_path.name == "a.txt":
            raise OSError("disk full")
        write_bytes_atomically(abs_path, data, executable)

    with patch(f"{_RUN_MODULE}.write_bytes_atomically", side_effect=fake_write):
        result = _copy(specs, [_pair("a.txt"), _pair("b.txt")])

    assert _outcomes(result) == ["failed", "created"]
    assert "disk full" in result["items"][0]["reason"]
    assert not (ws / "a.txt").exists()
    assert (ws / "b.txt").read_bytes() == b"beta\n"


def test_unsupported_sources_and_destinations(
    specs: dict[str, ToolSpec], ws: Path
) -> None:
    """12. Symlink, submodule, missing, directory and filter= items are refused."""
    (ws / "adir").mkdir()

    result = _copy(
        specs,
        [
            _pair("link"),
            _pair("sub"),
            _pair("missing.txt"),
            _pair("a.txt", "adir"),
            _pair("a.txt", "data.lfs"),
        ],
    )

    assert _outcomes(result) == ["refused"] * 5
    reasons = [item["reason"] for item in result["items"]]
    assert "is a symlink (120000)" in reasons[0]
    assert "is a submodule (160000)" in reasons[1]
    assert "File 'missing.txt' is not in" in reasons[2]
    assert reasons[3] == "destination is a directory"
    assert reasons[4].startswith("filter=lfs attribute")


def test_destination_inside_reference_folder(
    specs: dict[str, ToolSpec], ws: Path
) -> None:
    """A reference folder inside the workspace stays read-only."""
    result = _copy(specs, [_pair("a.txt", "vendor/a.txt"), _pair("b.txt")])

    assert _outcomes(result) == ["refused", "created"]
    assert result["items"][0]["reason"] == (
        "destination is inside reference project 'vendored', which stays read-only"
    )
    assert not (ws / "vendor" / "a.txt").exists()


def test_empty_files_is_an_error(specs: dict[str, ToolSpec]) -> None:
    with pytest.raises(ValueError, match="files must not be empty"):
        _copy(specs, [])


@pytest.mark.parametrize(
    "files",
    [
        [{"source": "a.txt", "destination": "a.txt"}],
        [CopyItem(source="a.txt", destination="a.txt")],
    ],
)
def test_plain_dicts_and_models_are_accepted(
    specs: dict[str, ToolSpec], ws: Path, files: Files | list[CopyItem]
) -> None:
    assert _outcomes(_copy(specs, files)) == ["created"]
    assert (ws / "a.txt").read_bytes() == b"alpha\n"


def test_malformed_item_is_an_error(specs: dict[str, ToolSpec]) -> None:
    with pytest.raises(ValueError):
        _copy(specs, [{"source": "a.txt"}])
