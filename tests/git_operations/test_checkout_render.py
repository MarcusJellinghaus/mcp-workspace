"""Tests for ``open_checkout``, ``CheckoutRepo.read_index`` and ``filter_drivers``."""

import os
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from git import Repo

from mcp_workspace.git_operations.checkout_render import (
    CheckoutRepo,
    IndexEntry,
    open_checkout,
)

pytestmark = pytest.mark.git_integration

_RUN_GIT_RAW = "mcp_workspace.git_operations.checkout_render.run_git_raw"


@pytest.fixture
def checkout(git_repo: tuple[Repo, Path]) -> Iterator[tuple[CheckoutRepo, Repo]]:
    """An opened checkout of an empty repository, with the raw repo."""
    repo, project_dir = git_repo
    repo.git.config("core.autocrlf", "false")
    with open_checkout(project_dir, None) as opened:
        assert opened is not None
        yield opened, repo


class TestOpenCheckout:
    """Opening the workspace and reading its settings."""

    def test_not_a_repo(self, tmp_path: Path) -> None:
        """A plain folder yields None."""
        with open_checkout(tmp_path, None) as opened:
            assert opened is None

    def test_subfolder_of_a_repo(self, git_repo: tuple[Repo, Path]) -> None:
        """Parents are not searched: a folder inside a checkout yields None."""
        _, project_dir = git_repo
        sub = project_dir / "sub"
        sub.mkdir()
        with open_checkout(sub, None) as opened:
            assert opened is None

    def test_settings(self, git_repo: tuple[Repo, Path]) -> None:
        """Object format and alternates are carried on the checkout."""
        _, project_dir = git_repo
        with open_checkout(project_dir, "/ref/.git/objects") as opened:
            assert opened is not None
            assert opened.object_format == "sha1"
            assert opened.alternates == "/ref/.git/objects"

    def test_file_mode_unset_is_true(self, git_repo: tuple[Repo, Path]) -> None:
        """An unset ``core.fileMode`` is git's default, True."""
        repo, project_dir = git_repo
        repo.git.config("--unset-all", "core.fileMode")
        with open_checkout(project_dir, None) as opened:
            assert opened is not None
            assert opened.file_mode is True

    @pytest.mark.parametrize(("value", "expected"), [("false", False), ("yes", True)])
    def test_file_mode_set(
        self, git_repo: tuple[Repo, Path], value: str, expected: bool
    ) -> None:
        """A set ``core.fileMode`` is read as git reads a boolean."""
        repo, project_dir = git_repo
        repo.git.config("core.fileMode", value)
        with open_checkout(project_dir, None) as opened:
            assert opened is not None
            assert opened.file_mode is expected

    def test_file_mode_invalid(self, git_repo: tuple[Repo, Path]) -> None:
        """An invalid ``core.fileMode`` is a ``ValueError`` naming git's stderr."""
        repo, project_dir = git_repo
        repo.git.config("core.fileMode", "maybe")
        with pytest.raises(ValueError, match="core.fileMode.*maybe"):
            with open_checkout(project_dir, None):
                pass  # pragma: no cover


class TestReadIndex:
    """Reading the whole index keyed by folded path."""

    def test_executable_entry(self, checkout: tuple[CheckoutRepo, Repo]) -> None:
        """An entry staged with ``--chmod=+x`` reports ``100755``."""
        opened, repo = checkout
        (Path(repo.working_dir) / "run.sh").write_bytes(b"#!/bin/sh\n")
        repo.git.add("--", "run.sh")
        repo.git.update_index("--chmod=+x", "run.sh")
        assert opened.read_index() == {
            "run.sh": IndexEntry(path="run.sh", mode="100755", stages=(0,))
        }

    def test_intent_to_add_is_stage_zero(
        self, checkout: tuple[CheckoutRepo, Repo]
    ) -> None:
        """An intent-to-add entry is stage 0, so it counts as tracked."""
        opened, repo = checkout
        (Path(repo.working_dir) / "new.txt").write_bytes(b"new\n")
        repo.git.add("-N", "--", "new.txt")
        entry = opened.read_index()["new.txt"]
        assert entry.stages == (0,)
        assert entry.mode == "100644"

    def test_conflict_stages(self, checkout: tuple[CheckoutRepo, Repo]) -> None:
        """A conflicted path lists every stage and the first stage's mode."""
        opened, repo = checkout
        root = Path(repo.working_dir)
        (root / "blob.txt").write_bytes(b"x\n")
        blob = repo.git.hash_object("-w", "--", "blob.txt")
        info = "".join(
            f"{mode} {blob} {stage}\tc.txt\n"
            for mode, stage in (("100755", 1), ("100644", 2), ("100644", 3))
        )
        info_file = root.parent / "index-info.txt"
        info_file.write_bytes(info.encode())
        with info_file.open("rb") as stdin:
            repo.git.update_index("--index-info", istream=stdin)
        assert opened.read_index()["c.txt"] == IndexEntry(
            path="c.txt", mode="100755", stages=(1, 2, 3)
        )

    def test_empty_index(self, checkout: tuple[CheckoutRepo, Repo]) -> None:
        """An empty index reads as an empty mapping."""
        opened, _ = checkout
        assert opened.read_index() == {}

    @pytest.mark.skipif(os.name != "nt", reason="case-insensitive filesystem")
    def test_case_variant_finds_index_spelling(
        self, checkout: tuple[CheckoutRepo, Repo]
    ) -> None:
        """On Windows, ``X.sh`` finds the ``x.sh`` entry through ``fold_path``."""
        from mcp_workspace.utils.git_paths import (  # pylint: disable=import-outside-toplevel
            fold_path,
        )

        opened, repo = checkout
        (Path(repo.working_dir) / "x.sh").write_bytes(b"x\n")
        repo.git.add("--", "x.sh")
        assert opened.read_index()[fold_path("X.sh")].path == "x.sh"

    def test_git_failure(self, checkout: tuple[CheckoutRepo, Repo]) -> None:
        """A failing ``ls-files`` is a ``ValueError`` naming git's stderr."""
        opened, _ = checkout
        with patch(_RUN_GIT_RAW, return_value=(128, b"", "fatal: index broken")):
            with pytest.raises(ValueError, match="fatal: index broken"):
                opened.read_index()


class TestFilterDrivers:
    """Finding paths with a real ``filter`` driver."""

    @pytest.fixture
    def attributed(
        self, checkout: tuple[CheckoutRepo, Repo]
    ) -> tuple[CheckoutRepo, Repo]:
        """A checkout whose ``.gitattributes`` sets, unsets and names filters."""
        opened, repo = checkout
        (Path(repo.working_dir) / ".gitattributes").write_bytes(
            b"*.bin filter=lfs\n*.off -filter\n*.on filter\n"
        )
        return opened, repo

    def test_only_real_drivers(self, attributed: tuple[CheckoutRepo, Repo]) -> None:
        """``set``, ``unset`` and unspecified filters are absent."""
        opened, _ = attributed
        assert opened.filter_drivers(["a.bin", "b.off", "c.on", "d.txt"]) == {
            "a.bin": "lfs"
        }

    def test_literal_paths(self, attributed: tuple[CheckoutRepo, Repo]) -> None:
        """A path with ``*`` and spaces is matched and reported literally."""
        opened, _ = attributed
        assert opened.filter_drivers(["sub dir/a *.bin", "sub dir/*.txt"]) == {
            "sub dir/a *.bin": "lfs"
        }

    def test_no_paths(self, attributed: tuple[CheckoutRepo, Repo]) -> None:
        """No paths, no git call, no drivers."""
        opened, _ = attributed
        assert opened.filter_drivers([]) == {}

    def test_git_failure(self, attributed: tuple[CheckoutRepo, Repo]) -> None:
        """A failing ``check-attr`` is a ``ValueError`` naming git's stderr."""
        opened, _ = attributed
        with patch(_RUN_GIT_RAW, return_value=(128, b"", "fatal: bad attr")):
            with pytest.raises(ValueError, match="fatal: bad attr"):
                opened.filter_drivers(["a.bin"])
