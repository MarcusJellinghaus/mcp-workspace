"""The label helpers save under the cache lock and never raise on lock failure."""

import contextlib
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from mcp_workspace.github_operations.caching._store import cache_file_path
from mcp_workspace.github_operations.issues._cache_io import _save_cache_file
from mcp_workspace.github_operations.issues.cache_labels import (
    set_issue_labels_in_cache,
    update_issue_labels_in_cache,
)
from mcp_workspace.utils.file_lock import FileLockTimeout
from mcp_workspace.utils.repo_identifier import RepoIdentifier

_REPO = RepoIdentifier.from_full_name("o/r")
_CACHE_LOCK_TARGET = "mcp_workspace.github_operations.caching._store.cache_lock"
_SAVE_TARGET = "mcp_workspace.github_operations.issues.cache_labels._save_cache_file"
_SRC_DIR = str(Path(__file__).resolve().parents[3] / "src")

_WRITER = """
import sys
from mcp_workspace.github_operations.issues.cache_labels import set_issue_labels_in_cache
from mcp_workspace.utils.repo_identifier import RepoIdentifier

repo = RepoIdentifier.from_full_name("o/r")
start = int(sys.argv[1])
for n in range(start, start + 50):
    set_issue_labels_in_cache(repo, n, [f"label-{n}"])
"""


def _issue(number: int, labels: list[str]) -> dict[str, Any]:
    """Build a minimal cached issue entry."""
    return {"number": number, "state": "open", "labels": labels}


def _seed(path: Path, numbers: range) -> None:
    """Write a cache file holding the given issues with ``labels == ["old"]``."""
    data = {
        "last_checked": None,
        "issues": {str(n): _issue(n, ["old"]) for n in numbers},
    }
    assert _save_cache_file(path, data)


def _set_labels() -> None:
    set_issue_labels_in_cache(_REPO, 1, ["new"])


def _update_labels() -> None:
    update_issue_labels_in_cache(_REPO, 1, "old", "new")


_HELPERS = pytest.mark.parametrize(
    "call", [_set_labels, _update_labels], ids=["set", "update"]
)


class TestLabelHelpersUnderLock:
    """Both label helpers save while the cache lock is held."""

    @_HELPERS
    def test_save_runs_inside_lock(self, call: Callable[[], None]) -> None:
        path = cache_file_path(_REPO, "issues")
        _seed(path, range(1, 2))
        held = {"now": False}
        seen: list[bool] = []

        @contextlib.contextmanager
        def recording_lock(_path: Path) -> Iterator[None]:
            held["now"] = True
            try:
                yield
            finally:
                held["now"] = False

        def recording_save(_path: Path, _data: Any) -> bool:
            seen.append(held["now"])
            return True

        with (
            patch(_CACHE_LOCK_TARGET, side_effect=recording_lock),
            patch(_SAVE_TARGET, side_effect=recording_save),
        ):
            call()

        assert seen == [True]
        assert held["now"] is False

    @_HELPERS
    @pytest.mark.parametrize(
        "error",
        [FileLockTimeout("held"), OSError("denied")],
        ids=["timeout", "oserror"],
    )
    def test_lock_failure_skips_save_without_raising(
        self,
        call: Callable[[], None],
        error: OSError,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.WARNING)
        path = cache_file_path(_REPO, "issues")
        _seed(path, range(1, 2))
        before = path.read_bytes()

        with patch(_CACHE_LOCK_TARGET, side_effect=error):
            call()

        assert path.read_bytes() == before
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert any("save skipped" in msg for msg in warnings)


@pytest.mark.time_limit(60, reason="spawns 2 Python interpreters")
def test_two_processes_lose_no_label_update(tmp_path: Path) -> None:
    """Two processes setting labels on one cache file keep every update."""
    path = (
        tmp_path
        / ".mcp_coder"
        / "coordinator_cache"
        / f"{_REPO.cache_safe_name}.issues.json"
    )
    data = {
        "last_checked": None,
        "issues": {str(n): _issue(n, []) for n in range(1, 101)},
    }
    assert _save_cache_file(path, data)

    existing = os.environ.get("PYTHONPATH", "")
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        "PYTHONPATH": _SRC_DIR + (os.pathsep + existing if existing else ""),
    }
    children = [
        subprocess.Popen(  # noqa: S603 -- fixed interpreter and script  # nosec B603
            [sys.executable, "-c", _WRITER, str(start)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for start in (1, 51)
    ]
    for child in children:
        _out, err = child.communicate(timeout=50)
        assert child.returncode == 0, err

    issues = json.loads(path.read_text(encoding="utf-8"))["issues"]
    assert {key: issue["labels"] for key, issue in issues.items()} == {
        str(n): [f"label-{n}"] for n in range(1, 101)
    }
