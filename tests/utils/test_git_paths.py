"""Unit tests for ``fold_path``."""

import os

import pytest

from mcp_workspace.utils.git_paths import fold_path


def test_fold_path_casefolds_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows, case variants fold to one key."""
    monkeypatch.setattr(os, "name", "nt")
    assert fold_path("Src/X.SH") == "src/x.sh"
    assert fold_path("Straße") == fold_path("STRASSE")


def test_fold_path_unchanged_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    """Elsewhere, case variants are distinct paths."""
    monkeypatch.setattr(os, "name", "posix")
    assert fold_path("Src/X.SH") == "Src/X.SH"
