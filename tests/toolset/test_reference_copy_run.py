"""Tests for phase 2 of ``copy_reference_files``: ``apply_items`` in a dry run."""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import git
import pytest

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


def _order(plans: list[DestPlan]) -> list[int]:
    """Indices with the ``.gitattributes`` destinations first."""
    return sorted(
        range(len(plans)), key=lambda i: (plans[i].rel or "") != ".gitattributes"
    )


def _apply(  # pylint: disable=too-many-arguments
    ws_path: Path,
    ref_path: Path,
    pairs: list[tuple[str, str]],
    *,
    read_only: tuple[str, ...] = (),
    max_lines: int | None = None,
    dry_run: bool = True,
) -> tuple[list[dict[str, Any]], list[str]]:
    ctx = _ctx(ws_path, ref_path, max_lines)
    batch = _read(ctx, ref_path, [source for source, _ in pairs])
    plans = _plans(pairs, read_only)
    return apply_items(
        ctx, batch, plans, _order(plans), overwrite=False, dry_run=dry_run
    )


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
        items, _ = apply_items(ctx, batch, plans, [0, 1], overwrite=False, dry_run=True)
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
            items, _ = apply_items(
                ctx, batch, plans, [0, 1], overwrite=False, dry_run=True
            )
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
            apply_items(ctx, batch, plans, [0], overwrite=False, dry_run=True)

    def test_real_run_not_implemented(self, ws: Path, ref: Path) -> None:
        """Only the dry run exists so far."""
        with pytest.raises(NotImplementedError):
            _apply(ws, ref, [("plain.txt", "plain.txt")], dry_run=False)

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
