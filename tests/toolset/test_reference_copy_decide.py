"""Unit tests for the pure outcome decision of copy_reference_files."""

from dataclasses import replace

import pytest

from mcp_workspace.toolset._reference_copy_run import (
    Decision,
    DestState,
    decide,
    destination_mode,
)

_BASE = DestState(
    exists=True,
    tracked=True,
    conflicted=False,
    writable=True,
    content_same=True,
    current_mode="100644",
    source_mode="100644",
    chmod_needed=False,
    stage_needed=False,
    mode_settable=True,
)

_MISSING = replace(_BASE, exists=False, tracked=False, current_mode=None)
_DIFFERS = replace(_BASE, content_same=False)
_TRACKED_MODE_DIFFERS = replace(_BASE, source_mode="100755")
_UNTRACKED_STAGE = replace(
    _BASE, tracked=False, source_mode="100755", stage_needed=True
)
_UNTRACKED_CHMOD = replace(
    _BASE, tracked=False, source_mode="100755", chmod_needed=True
)
_MODE_UNSETTABLE = replace(_TRACKED_MODE_DIFFERS, mode_settable=False)

_MODE_REASON = "exists and differs (mode 100644 → 100755)"
_UNSETTABLE_REASON = (
    "mode 100644 → 100755 not applied: this platform can't set the executable bit"
)
_CONFLICT_REASON = "has conflict stages in the index; resolve the conflict first"


@pytest.mark.parametrize(
    ("state", "overwrite", "dry_run", "expected"),
    [
        pytest.param(
            _MISSING, False, False, Decision("write", "created", None), id="missing"
        ),
        pytest.param(
            _MISSING,
            False,
            True,
            Decision("write", "would_create", None),
            id="missing-dry",
        ),
        pytest.param(
            _DIFFERS,
            False,
            False,
            Decision("none", "refused", "exists and differs; pass overwrite=True"),
            id="differs-no-overwrite",
        ),
        pytest.param(
            _DIFFERS,
            True,
            False,
            Decision("write", "overwritten", None),
            id="differs-overwrite",
        ),
        pytest.param(
            _DIFFERS,
            False,
            True,
            Decision("write", "would_overwrite", "a real copy needs overwrite=True"),
            id="differs-dry-no-overwrite",
        ),
        pytest.param(
            _DIFFERS,
            True,
            True,
            Decision("write", "would_overwrite", None),
            id="differs-dry-overwrite",
        ),
        pytest.param(
            _TRACKED_MODE_DIFFERS,
            False,
            False,
            Decision("none", "refused", f"{_MODE_REASON}; pass overwrite=True"),
            id="tracked-mode-differs-no-overwrite",
        ),
        pytest.param(
            _TRACKED_MODE_DIFFERS,
            True,
            False,
            Decision("mode", "mode_set", None),
            id="tracked-mode-differs-overwrite",
        ),
        pytest.param(
            _TRACKED_MODE_DIFFERS,
            False,
            True,
            Decision("mode", "would_set_mode", "a real copy needs overwrite=True"),
            id="tracked-mode-differs-dry",
        ),
        pytest.param(
            _UNTRACKED_STAGE,
            False,
            False,
            Decision("mode", "mode_set", None),
            id="untracked-stage-needed",
        ),
        pytest.param(
            _UNTRACKED_STAGE,
            False,
            True,
            Decision("mode", "would_set_mode", "would stage mode 100755"),
            id="untracked-stage-needed-dry",
        ),
        pytest.param(
            _UNTRACKED_CHMOD,
            False,
            False,
            Decision("mode", "mode_set", None),
            id="untracked-chmod-needed",
        ),
        pytest.param(
            _UNTRACKED_CHMOD,
            False,
            True,
            Decision("mode", "would_set_mode", None),
            id="untracked-chmod-needed-dry",
        ),
        pytest.param(
            _BASE, False, False, Decision("none", "identical", None), id="identical"
        ),
        pytest.param(
            _BASE,
            False,
            True,
            Decision("none", "identical", None),
            id="identical-dry",
        ),
        pytest.param(
            replace(_BASE, writable=False),
            False,
            False,
            Decision("none", "identical", None),
            id="identical-read-only",
        ),
        pytest.param(
            replace(_BASE, conflicted=True),
            True,
            False,
            Decision("none", "refused", _CONFLICT_REASON),
            id="conflicted",
        ),
        pytest.param(
            replace(_BASE, conflicted=True),
            True,
            True,
            Decision("none", "refused", _CONFLICT_REASON),
            id="conflicted-dry",
        ),
        pytest.param(
            replace(_DIFFERS, writable=False),
            True,
            False,
            Decision("none", "refused", "read-only"),
            id="read-only-differs",
        ),
        pytest.param(
            replace(_DIFFERS, writable=False),
            False,
            True,
            Decision(
                "write",
                "would_overwrite",
                "read-only — a real copy would be refused",
            ),
            id="read-only-differs-dry",
        ),
        pytest.param(
            replace(_MISSING, writable=False),
            False,
            False,
            Decision("none", "refused", "read-only"),
            id="read-only-missing",
        ),
        pytest.param(
            replace(_BASE, current_mode=None, source_mode="100755"),
            False,
            False,
            Decision("none", "identical", None),
            id="unknown-current-mode-is-a-match",
        ),
        pytest.param(
            replace(_BASE, source_mode=None),
            False,
            False,
            Decision("none", "identical", None),
            id="folder-read-no-source-mode",
        ),
        pytest.param(
            replace(
                _BASE,
                current_mode="100755",
                source_mode="100755",
                chmod_needed=True,
            ),
            False,
            False,
            Decision("none", "identical", None),
            id="tracked-file-mode-false-index-matches-disk-differs",
        ),
        pytest.param(
            _MODE_UNSETTABLE,
            False,
            False,
            Decision("none", "refused", _UNSETTABLE_REASON),
            id="mode-unsettable",
        ),
        pytest.param(
            _MODE_UNSETTABLE,
            True,
            False,
            Decision("none", "refused", _UNSETTABLE_REASON),
            id="mode-unsettable-overwrite",
        ),
        pytest.param(
            _MODE_UNSETTABLE,
            False,
            True,
            Decision("none", "refused", _UNSETTABLE_REASON),
            id="mode-unsettable-dry",
        ),
        pytest.param(
            _MODE_UNSETTABLE,
            True,
            True,
            Decision("none", "refused", _UNSETTABLE_REASON),
            id="mode-unsettable-dry-overwrite",
        ),
    ],
)
def test_decide(
    state: DestState, overwrite: bool, dry_run: bool, expected: Decision
) -> None:
    assert decide(state, overwrite=overwrite, dry_run=dry_run) == expected


@pytest.mark.parametrize(
    ("posix", "git", "file_mode", "index_mode", "disk_mode", "expected"),
    [
        # Non-git workspace: the disk mode on POSIX, unknown on Windows.
        pytest.param(True, False, False, None, "100755", "100755", id="posix-nogit"),
        pytest.param(False, False, False, None, None, None, id="windows-nogit"),
        # core.fileMode=true: the disk mode on POSIX, the index mode on Windows.
        pytest.param(
            True, True, True, "100644", "100755", "100755", id="posix-fm-tracked"
        ),
        pytest.param(
            True, True, True, None, "100755", "100755", id="posix-fm-untracked"
        ),
        pytest.param(
            False, True, True, "100755", None, "100755", id="windows-fm-tracked"
        ),
        pytest.param(False, True, True, None, None, None, id="windows-fm-untracked"),
        # core.fileMode=false: the index mode if tracked, else the disk mode on POSIX.
        pytest.param(
            True, True, False, "100644", "100755", "100644", id="posix-nofm-tracked"
        ),
        pytest.param(
            True, True, False, None, "100755", "100755", id="posix-nofm-untracked"
        ),
        pytest.param(
            False, True, False, "100755", None, "100755", id="windows-nofm-tracked"
        ),
        pytest.param(False, True, False, None, None, None, id="windows-nofm-untracked"),
    ],
)
def test_destination_mode(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    posix: bool,
    git: bool,
    file_mode: bool,
    index_mode: str | None,
    disk_mode: str | None,
    expected: str | None,
) -> None:
    assert (
        destination_mode(
            posix=posix,
            git=git,
            file_mode=file_mode,
            index_mode=index_mode,
            disk_mode=disk_mode,
        )
        == expected
    )
