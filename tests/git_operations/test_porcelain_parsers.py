"""Tests for the pure porcelain ``-z`` parsers (no git, no repos)."""

from mcp_workspace.git_operations.porcelain_parsers import (
    DiffRawEntry,
    StatusEntry,
    UnmergedEntry,
    parse_diff_raw_z,
    parse_ls_files_u_z,
    parse_ls_remote_heads,
    parse_ls_tree_z,
    parse_merge_tree_z,
    parse_status_z,
)

TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


class TestParseStatusZ:
    """Tests for parse_status_z."""

    def test_empty_output(self) -> None:
        """Empty output parses to an empty list."""
        assert not parse_status_z(b"")

    def test_modified(self) -> None:
        """A worktree modification keeps X and Y apart."""
        assert parse_status_z(b" M src/a.py\0") == [
            StatusEntry(" ", "M", "src/a.py", None)
        ]

    def test_added(self) -> None:
        """A staged addition."""
        assert parse_status_z(b"A  new.txt\0") == [
            StatusEntry("A", " ", "new.txt", None)
        ]

    def test_deleted(self) -> None:
        """A staged deletion and a worktree deletion."""
        assert parse_status_z(b"D  gone.txt\0 D lost.txt\0") == [
            StatusEntry("D", " ", "gone.txt", None),
            StatusEntry(" ", "D", "lost.txt", None),
        ]

    def test_untracked(self) -> None:
        """An untracked file."""
        assert parse_status_z(b"?? notes.txt\0") == [
            StatusEntry("?", "?", "notes.txt", None)
        ]

    def test_rename_with_orig_path(self) -> None:
        """A rename carries its source path in the following field."""
        output = b"R  new name.txt\0old name.txt\0 M other.txt\0"
        assert parse_status_z(output) == [
            StatusEntry("R", " ", "new name.txt", "old name.txt"),
            StatusEntry(" ", "M", "other.txt", None),
        ]

    def test_worktree_rename_with_orig_path(self) -> None:
        """A worktree rename (Y=R) also carries its source path."""
        output = b" R new.txt\0old.txt\0 M other.txt\0"
        assert parse_status_z(output) == [
            StatusEntry(" ", "R", "new.txt", "old.txt"),
            StatusEntry(" ", "M", "other.txt", None),
        ]

    def test_non_ascii_path(self) -> None:
        """A non-ASCII path is decoded as UTF-8."""
        name = "üñíçødé_日本.txt"
        output = b"?? " + name.encode("utf-8") + b"\0"
        assert parse_status_z(output) == [StatusEntry("?", "?", name, None)]

    def test_without_trailing_nul(self) -> None:
        """A missing trailing NUL (stripped newline) still parses."""
        assert parse_status_z(b"M  a.txt") == [StatusEntry("M", " ", "a.txt", None)]


class TestParseMergeTreeZ:
    """Tests for parse_merge_tree_z."""

    def test_tree_and_two_paths(self) -> None:
        """The tree oid comes first, then the conflicted paths."""
        output = TREE.encode() + b"\0a.txt\0dir/b.txt\0"
        assert parse_merge_tree_z(output) == (TREE, ["a.txt", "dir/b.txt"])

    def test_non_ascii_path(self) -> None:
        """A non-ASCII path is decoded as UTF-8."""
        output = TREE.encode() + b"\0" + "dätei.txt".encode() + b"\0"
        assert parse_merge_tree_z(output) == (TREE, ["dätei.txt"])

    def test_tree_only(self) -> None:
        """A tree without paths parses to an empty path list."""
        assert parse_merge_tree_z(TREE.encode() + b"\0") == (TREE, [])

    def test_empty_output(self) -> None:
        """Empty output has no tree."""
        assert parse_merge_tree_z(b"") == (None, [])


class TestParseLsRemoteHeads:
    """Tests for parse_ls_remote_heads."""

    def test_two_heads(self) -> None:
        """Branch names are returned in output order."""
        output = (
            TREE.encode()
            + b"\trefs/heads/main\n"
            + TREE.encode()
            + b"\trefs/heads/team/feature\n"
        )
        assert parse_ls_remote_heads(output) == ["main", "team/feature"]

    def test_non_ascii_branch(self) -> None:
        """A non-ASCII branch name is decoded as UTF-8."""
        output = TREE.encode() + b"\trefs/heads/" + "zweig-ä".encode()
        assert parse_ls_remote_heads(output) == ["zweig-ä"]

    def test_empty_output(self) -> None:
        """Empty output parses to an empty list."""
        assert not parse_ls_remote_heads(b"")


SHA1 = "1111111111111111111111111111111111111111"
SHA2 = "2222222222222222222222222222222222222222"
SHA3 = "3333333333333333333333333333333333333333"


def _ls_files_u(mode: str, sha: str, stage: int, path: str) -> bytes:
    """Build one ``git ls-files -u -z`` record."""
    return f"{mode} {sha} {stage}\t{path}\0".encode()


class TestParseLsFilesUZ:
    """Tests for parse_ls_files_u_z."""

    def test_three_stages_of_one_path(self) -> None:
        """Each stage of a conflicted path is its own entry."""
        output = (
            _ls_files_u("100644", SHA1, 1, "a.txt")
            + _ls_files_u("100644", SHA2, 2, "a.txt")
            + _ls_files_u("100755", SHA3, 3, "a.txt")
        )
        assert parse_ls_files_u_z(output) == [
            UnmergedEntry("100644", SHA1, 1, "a.txt"),
            UnmergedEntry("100644", SHA2, 2, "a.txt"),
            UnmergedEntry("100755", SHA3, 3, "a.txt"),
        ]

    def test_two_paths(self) -> None:
        """Entries of different paths keep output order."""
        output = _ls_files_u("100644", SHA2, 2, "a.txt") + _ls_files_u(
            "100644", SHA3, 3, "dir/b c.txt"
        )
        assert parse_ls_files_u_z(output) == [
            UnmergedEntry("100644", SHA2, 2, "a.txt"),
            UnmergedEntry("100644", SHA3, 3, "dir/b c.txt"),
        ]

    def test_non_ascii_path(self) -> None:
        """A non-ASCII path is decoded as UTF-8."""
        output = _ls_files_u("100644", SHA1, 1, "dätei_日本.txt")
        assert parse_ls_files_u_z(output) == [
            UnmergedEntry("100644", SHA1, 1, "dätei_日本.txt")
        ]

    def test_empty_output(self) -> None:
        """Empty output parses to an empty list."""
        assert not parse_ls_files_u_z(b"")


def _ls_tree(mode: str, kind: str, sha: str, path: str) -> bytes:
    """Build one ``git ls-tree -z`` record."""
    return f"{mode} {kind} {sha}\t{path}\0".encode()


class TestParseLsTreeZ:
    """Tests for parse_ls_tree_z."""

    def test_blob_and_tree(self) -> None:
        """Blob and tree entries keep output order."""
        output = _ls_tree("100644", "blob", SHA1, "pr_info/a.md") + _ls_tree(
            "040000", "tree", SHA2, "pr_info/sub"
        )
        assert parse_ls_tree_z(output) == [
            {"mode": "100644", "type": "blob", "sha": SHA1, "path": "pr_info/a.md"},
            {"mode": "040000", "type": "tree", "sha": SHA2, "path": "pr_info/sub"},
        ]

    def test_non_ascii_path(self) -> None:
        """A non-ASCII path (with a space) is decoded as UTF-8."""
        output = _ls_tree("100644", "blob", SHA1, "dir/dätei 日本.md")
        assert parse_ls_tree_z(output) == [
            {"mode": "100644", "type": "blob", "sha": SHA1, "path": "dir/dätei 日本.md"}
        ]

    def test_empty_output(self) -> None:
        """Empty output parses to an empty list."""
        assert not parse_ls_tree_z(b"")


ZERO_SHA = "0" * 40
EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


def _diff_raw(
    src_mode: str, dst_mode: str, src_sha: str, dst_sha: str, status: str, path: str
) -> bytes:
    """Build one ``git diff --raw -z --no-renames --no-abbrev`` record."""
    return (
        f":{src_mode} {dst_mode} {src_sha} {dst_sha} {status}\0".encode()
        + path.encode("utf-8")
        + b"\0"
    )


class TestParseDiffRawZ:
    """Tests for parse_diff_raw_z."""

    def test_empty_output(self) -> None:
        """Empty output parses to an empty list."""
        assert not parse_diff_raw_z(b"")

    def test_mode_change(self) -> None:
        """An M entry carries both modes, the destination SHA and the path."""
        output = _diff_raw("100644", "100755", SHA1, SHA1, "M", "x.sh")
        assert parse_diff_raw_z(output) == [
            DiffRawEntry("100644", "100755", SHA1, "M", "x.sh")
        ]

    def test_type_change(self) -> None:
        """A T entry (regular file to symlink)."""
        output = _diff_raw("100644", "120000", SHA1, SHA2, "T", "link")
        assert parse_diff_raw_z(output) == [
            DiffRawEntry("100644", "120000", SHA2, "T", "link")
        ]

    def test_added(self) -> None:
        """An A entry has a zero source mode and SHA."""
        output = _diff_raw("000000", "100755", ZERO_SHA, SHA1, "A", "new.sh")
        assert parse_diff_raw_z(output) == [
            DiffRawEntry("000000", "100755", SHA1, "A", "new.sh")
        ]

    def test_intent_to_add(self) -> None:
        """An intent-to-add entry carries the empty-blob SHA."""
        output = _diff_raw("000000", "100644", ZERO_SHA, EMPTY_BLOB, "A", "ita.txt")
        assert parse_diff_raw_z(output) == [
            DiffRawEntry("000000", "100644", EMPTY_BLOB, "A", "ita.txt")
        ]

    def test_deleted(self) -> None:
        """A D entry has a zero destination mode and SHA."""
        output = _diff_raw("100644", "000000", SHA1, ZERO_SHA, "D", "gone.txt")
        assert parse_diff_raw_z(output) == [
            DiffRawEntry("100644", "000000", ZERO_SHA, "D", "gone.txt")
        ]

    def test_unmerged(self) -> None:
        """A U entry keeps a non-zero source SHA and a zero destination."""
        output = _diff_raw("100644", "000000", SHA1, ZERO_SHA, "U", "conflict.txt")
        assert parse_diff_raw_z(output) == [
            DiffRawEntry("100644", "000000", ZERO_SHA, "U", "conflict.txt")
        ]

    def test_several_entries_keep_order(self) -> None:
        """Entries keep output order."""
        output = (
            _diff_raw("100644", "100755", SHA1, SHA1, "M", "b.sh")
            + _diff_raw("000000", "100644", ZERO_SHA, SHA2, "A", "a.txt")
            + _diff_raw("100644", "000000", SHA3, ZERO_SHA, "D", "dir/c d.txt")
        )
        assert parse_diff_raw_z(output) == [
            DiffRawEntry("100644", "100755", SHA1, "M", "b.sh"),
            DiffRawEntry("000000", "100644", SHA2, "A", "a.txt"),
            DiffRawEntry("100644", "000000", ZERO_SHA, "D", "dir/c d.txt"),
        ]

    def test_non_ascii_path(self) -> None:
        """A non-ASCII path is decoded as UTF-8."""
        output = _diff_raw("100644", "100755", SHA1, SHA1, "M", "dätei_日本.sh")
        assert parse_diff_raw_z(output) == [
            DiffRawEntry("100644", "100755", SHA1, "M", "dätei_日本.sh")
        ]
