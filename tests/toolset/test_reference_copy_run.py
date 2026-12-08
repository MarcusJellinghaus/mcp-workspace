"""Tests for phase 2 of ``copy_reference_files``: ``apply_items``."""

import dataclasses
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import git
import pytest

from mcp_workspace.file_tools.byte_writer import write_bytes_atomically
from mcp_workspace.git_operations.origin_fetch import FetchOutcome
from mcp_workspace.reference_projects import ReferenceProject
from mcp_workspace.toolset._context import WorkspaceContext
from mcp_workspace.toolset._reference_copy_run import DestPlan, apply_items
from mcp_workspace.toolset._reference_copy_source import SourceBatch, read_sources

pytestmark = pytest.mark.git_integration

_FETCH_TARGET = "mcp_workspace.git_operations.origin_fetch.fetch_origin"
NAME = "ref"
MakeClone = Callable[[str], Path]

LINE_ENDINGS_NOTE = "line endings differ from what checkout would write"
ROUND_TRIP_WARNING = (
    "blob can't round-trip: git status will show this file modified after the copy"
)
GITATTRIBUTES_NOTE = (
    "this batch changes .gitattributes; items were rendered with the attributes on disk"
)
NOT_GIT_NOTE = (
    "workspace is not a git repository: raw bytes copied, no hash check, no staging"
)
WS_ATTRIBUTES = b"*.bat text eol=crlf\n*.txt text eol=lf\n*.lfs filter=lfs\n"
STAGE_WARNING = (
    "git add --chmod stages content as well as mode; "
    "replaced any partial staging of this path"
)
NOT_ADDED_WARNING = "not staged: git add did not add this path (gitignored?)"
NOT_APPLIED_WARNING = (
    "mode 100755 not applied: this platform can't set the executable bit"
)
_RUN_MODULE = "mcp_workspace.toolset._reference_copy_run"


def _git(path: Path, *args: str) -> str:
    """Run a git command in ``path`` and return its stdout."""
    return str(git.Git(path).execute(["git", *args]))


@pytest.fixture
def ref(make_clone: MakeClone) -> Path:
    """Reference clone whose ``origin/main`` holds the copy sources."""
    up = make_clone("up")
    _git(up, "config", "core.autocrlf", "false")
    (up / "run.bat").write_bytes(b"@echo off\necho hi\n")
    (up / "crlf.txt").write_bytes(b"a\r\nb\r\n")
    (up / "run.sh").write_bytes(b"#!/bin/sh\necho new\n")
    (up / "plain.txt").write_bytes(b"one\ntwo\nthree\n")
    (up / ".gitattributes").write_bytes(b"# reference attributes\n")
    _git(
        up, "add", "--", "run.bat", "crlf.txt", "run.sh", "plain.txt", ".gitattributes"
    )
    _git(up, "update-index", "--chmod=+x", "run.sh")
    _git(up, "commit", "-q", "-m", "sources")
    _git(up, "push", "-q", "origin", "HEAD:refs/heads/main")
    return make_clone("ref")


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    """Git workspace with ``core.fileMode=false`` and eol / filter attributes."""
    path = tmp_path / "ws"
    git.Repo.init(path).close()
    _git(path, "config", "core.autocrlf", "false")
    _git(path, "config", "core.fileMode", "false")
    (path / ".gitattributes").write_bytes(WS_ATTRIBUTES)
    return path


def _ctx(ws_path: Path, ref_path: Path, max_lines: int | None) -> WorkspaceContext:
    return WorkspaceContext(
        ws_path,
        {NAME: ReferenceProject(name=NAME, path=ref_path)},
        max_lines,
        None,
        False,
        False,
    )


def _read(ctx: WorkspaceContext, ref_path: Path, sources: list[str]) -> SourceBatch:
    with patch(_FETCH_TARGET, return_value=FetchOutcome(True, None)):
        return read_sources(ctx, NAME, ref_path, sources, None)


def _plans(
    pairs: list[tuple[str, str]], read_only: tuple[str, ...] = ()
) -> list[DestPlan]:
    return [
        DestPlan(
            source=source,
            destination=dest,
            rel=dest,
            writable=dest not in read_only,
            refused=None,
        )
        for source, dest in pairs
    ]


def _apply(  # pylint: disable=too-many-arguments
    ws_path: Path,
    ref_path: Path,
    pairs: list[tuple[str, str]],
    *,
    read_only: tuple[str, ...] = (),
    max_lines: int | None = None,
    dry_run: bool = True,
    overwrite: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    ctx = _ctx(ws_path, ref_path, max_lines)
    batch = _read(ctx, ref_path, [source for source, _ in pairs])
    plans = _plans(pairs, read_only)
    return apply_items(ctx, batch, plans, overwrite=overwrite, dry_run=dry_run)


def _index_line(ws_path: Path, rel: str) -> str:
    """The ``ls-files -s`` line of ``rel``; empty when it isn't in the index."""
    return _git(ws_path, "ls-files", "-s", "--", rel)


def _snapshot(path: Path) -> dict[str, bytes]:
    """Every file under ``path``, ``.git`` included, with its bytes."""
    return {
        str(file.relative_to(path)): file.read_bytes()
        for file in path.rglob("*")
        if file.is_file()
    }


class TestRenderAndCompare:
    """R is what checkout writes; identity is decided on it."""

    def test_bat_rendered_with_crlf(self, ws: Path, ref: Path) -> None:
        """An LF blob at an ``eol=crlf`` path: would_create, then identical on CRLF."""
        items, notes = _apply(ws, ref, [("run.bat", "run.bat")])
        assert notes == []
        assert items[0]["outcome"] == "would_create"
        assert items[0]["reason"] is None
        assert items[0]["diff"] is None
        assert items[0]["warnings"] == []
        assert items[0]["staged"] is None
        assert items[0]["mode"] == "100644"
        assert items[0]["blob"] == _git(ref, "rev-parse", "origin/main:run.bat")

        (ws / "run.bat").write_bytes(b"@echo off\r\necho hi\r\n")
        items, _ = _apply(ws, ref, [("run.bat", "run.bat")])
        assert items[0]["outcome"] == "identical"
        assert LINE_ENDINGS_NOTE not in items[0]["notes"]
        assert not any(n.startswith("line endings:") for n in items[0]["notes"])
        assert items[0]["warnings"] == []

    def test_lf_on_disk_tracked_is_identical(self, ws: Path, ref: Path) -> None:
        """A tracked LF copy hashes to the blob: identical, with a line-ending note."""
        (ws / "run.bat").write_bytes(b"@echo off\necho hi\n")
        _git(ws, "add", "--", "run.bat")
        items, _ = _apply(ws, ref, [("run.bat", "run.bat")])
        assert items[0]["outcome"] == "identical"
        assert LINE_ENDINGS_NOTE in items[0]["notes"]

    def test_non_round_trippable_blob(self, ws: Path, ref: Path) -> None:
        """A CRLF blob at an ``eol=lf`` path warns; identity uses the rendered bytes."""
        items, _ = _apply(ws, ref, [("crlf.txt", "crlf.txt")])
        assert items[0]["outcome"] == "would_create"
        assert items[0]["warnings"] == [ROUND_TRIP_WARNING]

        (ws / "crlf.txt").write_bytes(b"a\r\nb\r\n")
        items, _ = _apply(ws, ref, [("crlf.txt", "crlf.txt")])
        assert items[0]["outcome"] == "identical"
        assert items[0]["warnings"] == [ROUND_TRIP_WARNING]
        assert LINE_ENDINGS_NOTE not in items[0]["notes"]


class TestRefusals:
    """Destinations that are never written, and refusals carried in."""

    def test_directory_filter_and_conflict(self, ws: Path, ref: Path) -> None:
        """A directory, a ``filter=lfs`` path and a conflict entry are refused."""
        (ws / "adir").mkdir()
        (ws / "seed.txt").write_bytes(b"x\n")
        blob = _git(ws, "hash-object", "-w", "--", "seed.txt")
        info = "".join(
            f"100644 {blob} {stage}\tconf.txt\n" for stage in (1, 2, 3)
        ).encode()
        info_file = ws.parent / "index-info.txt"
        info_file.write_bytes(info)
        with info_file.open("rb") as stdin:
            git.Repo(ws).git.update_index("--index-info", istream=stdin)

        items, _ = _apply(
            ws,
            ref,
            [
                ("plain.txt", "adir"),
                ("plain.txt", "data.lfs"),
                ("plain.txt", "conf.txt"),
                ("plain.txt", "ok.txt"),
            ],
        )
        outcomes = [(item["outcome"], item["reason"]) for item in items]
        assert outcomes == [
            ("refused", "destination is a directory"),
            (
                "refused",
                "filter=lfs attribute: content would pass through "
                "the workspace's smudge filter",
            ),
            ("refused", "has conflict stages in the index; resolve the conflict first"),
            ("would_create", None),
        ]

    def test_refused_plan_and_source(self, ws: Path, ref: Path) -> None:
        """A refusal from planning or from phase 1 is copied into the item."""
        ctx = _ctx(ws, ref, None)
        batch = _read(ctx, ref, ["plain.txt", "missing.txt"])
        plans = [
            DestPlan("plain.txt", "dup.txt", None, True, "duplicate destination"),
            DestPlan("missing.txt", "missing.txt", "missing.txt", True, None),
        ]
        items, _ = apply_items(ctx, batch, plans, overwrite=False, dry_run=True)
        assert (items[0]["outcome"], items[0]["reason"]) == (
            "refused",
            "duplicate destination",
        )
        assert items[1]["outcome"] == "refused"
        assert "missing.txt" in items[1]["reason"]
        assert items[1]["blob"] is None

    def test_unreadable_destination(self, ws: Path, ref: Path) -> None:
        """An unreadable destination fails; the other item still gets its outcome."""
        (ws / "run.bat").write_bytes(b"other\r\n")
        (ws / "plain.txt").write_bytes(b"other\n")
        ctx = _ctx(ws, ref, None)
        batch = _read(ctx, ref, ["run.bat", "plain.txt"])
        plans = _plans([("run.bat", "run.bat"), ("plain.txt", "plain.txt")])
        unreadable = ws / "run.bat"
        original = Path.read_bytes

        def fake_read_bytes(self: Path) -> bytes:
            if self == unreadable:
                raise PermissionError("denied")
            return original(self)

        with patch.object(Path, "read_bytes", fake_read_bytes):
            items, _ = apply_items(ctx, batch, plans, overwrite=False, dry_run=True)
        assert items[0]["outcome"] == "failed"
        assert "cannot read destination" in items[0]["reason"]
        assert "denied" in items[0]["reason"]
        assert items[1]["outcome"] == "would_overwrite"


class TestDryRun:
    """A dry run changes nothing and reports what a real run would do."""

    def test_no_side_effects_and_report(self, ws: Path, ref: Path) -> None:
        """No file, index or object changes; create, overwrite and attributes note."""
        (ws / "plain.txt").write_bytes(b"old\n")
        _git(ws, "add", "--", ".gitattributes", "plain.txt")
        before = _snapshot(ws)

        items, notes = _apply(
            ws,
            ref,
            [
                ("run.bat", "run.bat"),
                ("plain.txt", "plain.txt"),
                (".gitattributes", ".gitattributes"),
            ],
        )
        assert _snapshot(ws) == before
        assert notes == [GITATTRIBUTES_NOTE]
        assert [item["destination"] for item in items] == [
            "run.bat",
            "plain.txt",
            ".gitattributes",
        ]
        assert items[0]["outcome"] == "would_create"
        assert items[1]["outcome"] == "would_overwrite"
        assert items[1]["reason"] == "a real copy needs overwrite=True"
        assert "+one" in items[1]["diff"]
        assert "-old" in items[1]["diff"]
        assert items[2]["outcome"] == "would_overwrite"

    def test_read_only_tracked_with_mode_change(self, ws: Path, ref: Path) -> None:
        """Read-only keeps decide()'s reason; the mode change is a note."""
        (ws / "run.sh").write_bytes(b"#!/bin/sh\necho old\n")
        _git(ws, "add", "--", "run.sh")
        items, _ = _apply(ws, ref, [("run.sh", "run.sh")], read_only=("run.sh",))
        item = items[0]
        assert item["outcome"] == "would_overwrite"
        assert item["reason"] == "read-only — a real copy would be refused"
        assert "mode 100644 → 100755" in item["notes"]
        assert item["diff"]
        assert item["mode"] == "100755"

    def test_diffs_are_capped(self, ws: Path, ref: Path) -> None:
        """With a small line cap a later item's diff is dropped with a warning."""
        (ws / "p1.txt").write_bytes(b"x\n")
        (ws / "p2.txt").write_bytes(b"x\n")
        items, _ = _apply(
            ws, ref, [("plain.txt", "p1.txt"), ("plain.txt", "p2.txt")], max_lines=3
        )
        assert items[0]["diff"].endswith("[diff truncated]\n")
        assert items[1]["diff"] is None
        assert "diff truncated" in items[1]["warnings"]


class TestWholeCall:
    """Errors and settings that apply to the whole call."""

    def test_object_format_mismatch(self, ws: Path, ref: Path) -> None:
        """A sha256 reference against a sha1 workspace is a ValueError."""
        ctx = _ctx(ws, ref, None)
        batch = dataclasses.replace(
            _read(ctx, ref, ["plain.txt"]), object_format="sha256"
        )
        plans = _plans([("plain.txt", "plain.txt")])
        with pytest.raises(ValueError, match="Object format mismatch"):
            apply_items(ctx, batch, plans, overwrite=False, dry_run=True)

    def test_non_git_workspace(self, tmp_path: Path, ref: Path) -> None:
        """A plain workspace compares raw bytes and says so."""
        plain = tmp_path / "plainws"
        plain.mkdir()
        items, notes = _apply(plain, ref, [("run.bat", "run.bat")])
        assert notes == [NOT_GIT_NOTE]
        assert items[0]["outcome"] == "would_create"

        (plain / "run.bat").write_bytes(b"@echo off\necho hi\n")
        items, _ = _apply(plain, ref, [("run.bat", "run.bat")])
        assert items[0]["outcome"] == "identical"


class TestRealRunWrite:
    """A real run writes what checkout would write and stages the mode."""

    def test_executable_into_untracked_is_staged(self, ws: Path, ref: Path) -> None:
        """A 100755 source under core.fileMode=false is created and staged +x."""
        items, notes = _apply(ws, ref, [("run.sh", "run.sh")], dry_run=False)
        item = items[0]
        assert notes == []
        assert "diff" not in item
        assert item["outcome"] == "created"
        assert item["staged"] is True
        assert STAGE_WARNING in item["warnings"]
        assert (ws / "run.sh").read_bytes() == b"#!/bin/sh\necho new\n"
        assert _index_line(ws, "run.sh").startswith("100755 ")
        assert _git(ws, "hash-object", "--path=run.sh", "--", "run.sh") == item["blob"]

    def test_bat_written_with_crlf(self, ws: Path, ref: Path) -> None:
        """An LF blob at an ``eol=crlf`` path is written CRLF; a dry run is identical."""
        items, _ = _apply(ws, ref, [("run.bat", "run.bat")], dry_run=False)
        assert items[0]["outcome"] == "created"
        assert items[0]["staged"] is None
        assert (ws / "run.bat").read_bytes() == b"@echo off\r\necho hi\r\n"

        items, _ = _apply(ws, ref, [("run.bat", "run.bat")])
        assert items[0]["outcome"] == "identical"
        assert LINE_ENDINGS_NOTE not in items[0]["notes"]

    def test_gitattributes_written_first(self, ws: Path, ref: Path) -> None:
        """Later items are rendered with the ``.gitattributes`` the batch wrote."""
        items, notes = _apply(
            ws,
            ref,
            [("run.bat", "run.bat"), (".gitattributes", ".gitattributes")],
            dry_run=False,
            overwrite=True,
        )
        assert notes == []
        assert [item["outcome"] for item in items] == ["created", "overwritten"]
        assert (ws / ".gitattributes").read_bytes() == b"# reference attributes\n"
        assert (ws / "run.bat").read_bytes() == b"@echo off\necho hi\n"

    def test_tracked_overwrite_and_mode(self, ws: Path, ref: Path) -> None:
        """Different content is overwritten; a mode-only difference is staged."""
        (ws / "plain.txt").write_bytes(b"old\n")
        (ws / "run.sh").write_bytes(b"#!/bin/sh\necho new\n")
        _git(ws, "add", "--", "plain.txt", "run.sh")

        items, _ = _apply(
            ws,
            ref,
            [("plain.txt", "plain.txt"), ("run.sh", "run.sh")],
            dry_run=False,
            overwrite=True,
        )
        assert items[0]["outcome"] == "overwritten"
        assert items[0]["staged"] is None
        assert (ws / "plain.txt").read_bytes() == b"one\ntwo\nthree\n"
        assert items[1]["outcome"] == "mode_set"
        assert items[1]["staged"] is True
        assert _index_line(ws, "run.sh").startswith("100755 ")

    @pytest.mark.skipif(
        sys.platform != "win32", reason="case-insensitive Windows paths"
    )
    def test_case_variant_keeps_index_spelling(self, ws: Path, ref: Path) -> None:
        """``X.sh`` for a tracked ``x.sh``: staged, and the file keeps its name."""
        (ws / "x.sh").write_bytes(b"#!/bin/sh\necho old\n")
        _git(ws, "add", "--", "x.sh")

        items, _ = _apply(ws, ref, [("run.sh", "X.sh")], dry_run=False, overwrite=True)

        item = items[0]
        assert item["outcome"] == "overwritten"
        assert item["staged"] is True
        assert _index_line(ws, "x.sh").startswith("100755 ")
        names = os.listdir(ws)
        assert "x.sh" in names
        assert "X.sh" not in names
        assert (ws / "x.sh").read_bytes() == b"#!/bin/sh\necho new\n"

    def test_tracked_without_overwrite_is_refused(self, ws: Path, ref: Path) -> None:
        """Without overwrite a differing tracked file is left alone."""
        (ws / "plain.txt").write_bytes(b"old\n")
        _git(ws, "add", "--", "plain.txt")
        items, _ = _apply(ws, ref, [("plain.txt", "plain.txt")], dry_run=False)
        assert items[0]["outcome"] == "refused"
        assert (ws / "plain.txt").read_bytes() == b"old\n"


class TestRealRunStagingRefused:
    """git add refuses a path (ignored, safecrlf); the index check reports it."""

    def test_ignored_untracked_is_written_not_staged(self, ws: Path, ref: Path) -> None:
        """The file is created, not staged, and the other item completes."""
        (ws / ".gitignore").write_bytes(b"ignored.sh\n")
        items, _ = _apply(
            ws,
            ref,
            [("run.sh", "ignored.sh"), ("plain.txt", "plain.txt")],
            dry_run=False,
        )
        item = items[0]
        assert item["outcome"] == "created"
        assert item["staged"] is False
        assert (ws / "ignored.sh").read_bytes() == b"#!/bin/sh\necho new\n"
        assert NOT_ADDED_WARNING in item["warnings"]
        assert STAGE_WARNING not in item["warnings"]
        assert any("ignored" in w and w != NOT_ADDED_WARNING for w in item["warnings"])
        assert _index_line(ws, "ignored.sh") == ""
        assert items[1]["outcome"] == "created"
        assert (ws / "plain.txt").read_bytes() == b"one\ntwo\nthree\n"

    def test_ignored_identical_is_not_mode_set(self, ws: Path, ref: Path) -> None:
        """Nothing chmodded and nothing staged: identical, not mode_set."""
        (ws / ".gitignore").write_bytes(b"ignored.sh\n")
        (ws / "ignored.sh").write_bytes(b"#!/bin/sh\necho new\n")
        with patch(f"{_RUN_MODULE}.supports_exec_bit", return_value=False):
            items, _ = _apply(ws, ref, [("run.sh", "ignored.sh")], dry_run=False)
        item = items[0]
        assert item["outcome"] == "identical"
        assert item["staged"] is False
        assert NOT_ADDED_WARNING in item["warnings"]
        assert STAGE_WARNING not in item["warnings"]
        assert _index_line(ws, "ignored.sh") == ""

    def test_tracked_mode_only_staging_failure_is_failed(
        self, ws: Path, ref: Path
    ) -> None:
        """core.safecrlf=true makes git add die: the mode-only item fails."""
        dest = ws / "tool.bat"
        dest.write_bytes(b"#!/bin/sh\necho new\n")  # LF at an eol=crlf path
        _git(ws, "add", "--", "tool.bat")
        _git(ws, "config", "core.safecrlf", "true")
        # A changed mtime makes git add re-read the file, so the check runs
        mtime = dest.stat().st_mtime + 10
        os.utime(dest, (mtime, mtime))

        items, _ = _apply(
            ws, ref, [("run.sh", "tool.bat")], dry_run=False, overwrite=True
        )

        item = items[0]
        assert item["outcome"] == "failed"
        assert item["reason"] == "the mode change to 100755 could not be staged"
        assert item["staged"] is False
        assert STAGE_WARNING not in item["warnings"]
        assert any("CRLF" in w for w in item["warnings"])
        assert _index_line(ws, "tool.bat").startswith("100644 ")


class TestRealRunModes:
    """Executable bits on disk and modes a platform can't apply."""

    @pytest.mark.skipif(os.name == "nt", reason="POSIX executable bit")
    def test_posix_file_mode_true_writes_755(self, ws: Path, ref: Path) -> None:
        """core.fileMode=true: the file is 0o755 under umask 022, nothing staged."""
        _git(ws, "config", "core.fileMode", "true")
        old_umask = os.umask(0o022)
        try:
            items, _ = _apply(ws, ref, [("run.sh", "run.sh")], dry_run=False)
        finally:
            os.umask(old_umask)
        assert items[0]["outcome"] == "created"
        assert items[0]["staged"] is None
        assert os.stat(ws / "run.sh").st_mode & 0o777 == 0o755

    def test_windows_file_mode_true_warns(self, ws: Path, ref: Path) -> None:
        """No exec bit and core.fileMode=true: a 100755 create warns, 100644 not."""
        _git(ws, "config", "core.fileMode", "true")
        with patch(f"{_RUN_MODULE}.supports_exec_bit", return_value=False):
            items, _ = _apply(
                ws,
                ref,
                [("run.sh", "run.sh"), ("plain.txt", "plain.txt")],
                dry_run=False,
            )
        assert items[0]["outcome"] == "created"
        assert items[0]["warnings"] == [NOT_APPLIED_WARNING]
        assert items[0]["staged"] is None
        assert items[1]["outcome"] == "created"
        assert items[1]["warnings"] == []


class TestRealRunFailures:
    """Per-item failures and the non-git workspace."""

    def test_write_error_fails_one_item(self, ws: Path, ref: Path) -> None:
        """An OSError fails its item; the other items are written."""

        def fake_write(abs_path: Path, data: bytes, executable: bool) -> None:
            if abs_path.name == "run.bat":
                raise OSError("disk full")
            write_bytes_atomically(abs_path, data, executable)

        with patch(f"{_RUN_MODULE}.write_bytes_atomically", side_effect=fake_write):
            items, _ = _apply(
                ws,
                ref,
                [("run.bat", "run.bat"), ("plain.txt", "plain.txt")],
                dry_run=False,
            )
        assert items[0]["outcome"] == "failed"
        assert "disk full" in items[0]["reason"]
        assert items[0]["staged"] is None
        assert not (ws / "run.bat").exists()
        assert items[1]["outcome"] == "created"
        assert (ws / "plain.txt").read_bytes() == b"one\ntwo\nthree\n"

    def test_non_git_workspace_writes_raw_bytes(
        self, tmp_path: Path, ref: Path
    ) -> None:
        """A plain workspace gets the blob's raw bytes and nothing is staged."""
        plain = tmp_path / "plainws"
        plain.mkdir()
        items, notes = _apply(plain, ref, [("run.bat", "run.bat")], dry_run=False)
        assert notes == [NOT_GIT_NOTE]
        assert items[0]["outcome"] == "created"
        assert items[0]["staged"] is None
        assert (plain / "run.bat").read_bytes() == b"@echo off\necho hi\n"
