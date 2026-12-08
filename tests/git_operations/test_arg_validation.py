"""Tests for git argument validation against per-command allowlists."""

import pytest

from mcp_workspace.git_operations.arg_validation import (
    command_name_hint,
    split_args_pathspec,
    validate_args,
    validate_branch_has_read_flag,
)


class TestValidateArgsLogAllowed:
    """Allowed log flags pass through silently."""

    def test_oneline(self) -> None:
        validate_args("log", ["--oneline"])

    def test_format_with_value(self) -> None:
        validate_args("log", ["--format=short"])

    def test_short_n_with_value(self) -> None:
        validate_args("log", ["-n5"])

    def test_grep(self) -> None:
        validate_args("log", ["--grep", "fix"])

    def test_multiple_flags(self) -> None:
        validate_args("log", ["--oneline", "--graph", "--all", "-n10"])

    @pytest.mark.parametrize("flag", ["-g", "--walk-reflogs"])
    def test_reflog_walk(self, flag: str) -> None:
        validate_args("log", [flag, "--oneline", "-n", "8"])


class TestValidateArgsLogPickaxe:
    """Pickaxe flags take an attached value; the separate form is refused."""

    @pytest.mark.parametrize(
        "args",
        [
            ["-Sfoo"],
            ["-Gfo+o"],
            ["-Sline1\nline2"],
            ["-Sfoo", "--pickaxe-all"],
            ["-Gx", "--pickaxe-regex"],
        ],
    )
    def test_attached_value_passes(self, args: list[str]) -> None:
        validate_args("log", args)

    @pytest.mark.parametrize("flag", ["-S", "-G"])
    def test_separate_value_refused_with_attached_hint(self, flag: str) -> None:
        with pytest.raises(ValueError) as exc_info:
            validate_args("log", [flag, "foo"])
        message = str(exc_info.value)
        assert f"needs its value attached, e.g. '{flag}" in message
        assert "separate form is not accepted" in message
        assert "security allowlist" not in message

    def test_s_message_names_example(self) -> None:
        with pytest.raises(ValueError, match="'-SLINKED_VIA_PR'"):
            validate_args("log", ["-S", "foo"])

    def test_g_message_names_example(self) -> None:
        with pytest.raises(ValueError, match="'-G<regex>'"):
            validate_args("log", ["-G", "foo"])

    def test_diff_rejects_pickaxe(self) -> None:
        with pytest.raises(ValueError, match="security allowlist"):
            validate_args("diff", ["-Sfoo"])


class TestValidateArgsDiffAllowed:
    """Allowed diff flags pass through silently."""

    def test_staged(self) -> None:
        validate_args("diff", ["--staged"])

    def test_cached(self) -> None:
        validate_args("diff", ["--cached"])

    def test_rename_detection(self) -> None:
        validate_args("diff", ["-M"])

    def test_unified_with_value(self) -> None:
        validate_args("diff", ["--unified=3"])

    def test_diff_algorithm_equals(self) -> None:
        validate_args("diff", ["--diff-algorithm=patience"])


class TestValidateArgsStatusAllowed:
    """Allowed status flags pass through silently."""

    def test_short(self) -> None:
        validate_args("status", ["--short"])

    def test_short_alias(self) -> None:
        validate_args("status", ["-s"])

    def test_branch_short(self) -> None:
        validate_args("status", ["-b"])

    def test_porcelain(self) -> None:
        validate_args("status", ["--porcelain"])


class TestValidateArgsMergeBaseAllowed:
    """Allowed merge-base flags pass through silently."""

    def test_all(self) -> None:
        validate_args("merge_base", ["--all"])

    def test_is_ancestor(self) -> None:
        validate_args("merge_base", ["--is-ancestor"])

    def test_fork_point(self) -> None:
        validate_args("merge_base", ["--fork-point"])


class TestValidateArgsRefsPassThrough:
    """Non-flag args (refs, SHAs, ranges) pass through without validation."""

    def test_branch_name(self) -> None:
        validate_args("log", ["main"])

    def test_sha(self) -> None:
        validate_args("log", ["abc1234"])

    def test_range(self) -> None:
        validate_args("log", ["main..HEAD"])

    def test_remote_ref(self) -> None:
        validate_args("diff", ["origin/main"])

    def test_empty_args(self) -> None:
        validate_args("log", [])


class TestValidateArgsRejected:
    """Unknown or dangerous flags raise ValueError."""

    def test_rejects_unknown_flag(self) -> None:
        with pytest.raises(ValueError, match="--output"):
            validate_args("log", ["--output"])

    def test_rejects_exec_flag(self) -> None:
        with pytest.raises(ValueError, match="--exec"):
            validate_args("diff", ["--exec"])

    def test_rejects_double_dash(self) -> None:
        with pytest.raises(ValueError, match="merge_base does not accept"):
            validate_args("merge_base", ["--"])

    def test_error_message_contains_command(self) -> None:
        with pytest.raises(ValueError, match="git_log"):
            validate_args("log", ["--unknown"])

    def test_error_message_contains_github_url(self) -> None:
        with pytest.raises(ValueError, match="github.com"):
            validate_args("log", ["--unknown"])


class TestValidateArgsFetchAllowed:
    """Allowed fetch flags pass through silently."""

    def test_prune(self) -> None:
        validate_args("fetch", ["--prune"])

    def test_tags(self) -> None:
        validate_args("fetch", ["--tags"])

    def test_verbose(self) -> None:
        validate_args("fetch", ["--verbose"])

    @pytest.mark.parametrize(
        "flag", ["--depth=1", "--shallow-since=2020-01-01", "--shallow-exclude=v1"]
    )
    def test_shallow_flags_rejected(self, flag: str) -> None:
        with pytest.raises(ValueError, match=flag.split("=", maxsplit=1)[0]):
            validate_args("fetch", [flag])


class TestValidateArgsShowAllowed:
    """Allowed show flags pass through silently."""

    def test_format(self) -> None:
        validate_args("show", ["--format=short"])

    def test_stat(self) -> None:
        validate_args("show", ["--stat"])

    def test_oneline(self) -> None:
        validate_args("show", ["--oneline"])

    def test_patch(self) -> None:
        validate_args("show", ["-p"])

    def test_numstat(self) -> None:
        validate_args("show", ["--numstat"])


class TestValidateArgsBranchAllowed:
    """Allowed branch flags pass through silently."""

    def test_list(self) -> None:
        validate_args("branch", ["--list"])

    def test_all(self) -> None:
        validate_args("branch", ["-a"])

    def test_remote(self) -> None:
        validate_args("branch", ["-r"])

    def test_contains(self) -> None:
        validate_args("branch", ["--contains"])

    def test_show_current(self) -> None:
        validate_args("branch", ["--show-current"])


class TestValidateArgsRevParseAllowed:
    """Allowed rev-parse flags pass through silently."""

    def test_abbrev_ref(self) -> None:
        validate_args("rev_parse", ["--abbrev-ref"])

    def test_show_toplevel(self) -> None:
        validate_args("rev_parse", ["--show-toplevel"])

    def test_verify(self) -> None:
        validate_args("rev_parse", ["--verify"])


class TestValidateArgsDescribeAllowed:
    """Allowed describe flags pass through silently."""

    @pytest.mark.parametrize(
        "args",
        [
            ["--tags"],
            ["--all"],
            ["--long"],
            ["--always"],
            ["--abbrev=7"],
            ["--exact-match"],
            ["--first-parent"],
            ["--contains"],
            ["--candidates=5"],
            ["--match=v*"],
            ["--match", "v*"],
            ["--exclude=rc*"],
        ],
    )
    def test_allowed(self, args: list[str]) -> None:
        validate_args("describe", args)


class TestValidateArgsDescribeRejected:
    """describe flags that write or run other commands are refused."""

    @pytest.mark.parametrize("flag", ["--dirty", "--dirty=-x", "--broken", "--debug"])
    def test_rejected(self, flag: str) -> None:
        with pytest.raises(ValueError, match="not in the security allowlist"):
            validate_args("describe", [flag])


class TestValidateArgsLsTreeAllowed:
    """Allowed ls-tree flags pass through silently."""

    def test_recursive(self) -> None:
        validate_args("ls_tree", ["-r"])

    def test_name_only(self) -> None:
        validate_args("ls_tree", ["--name-only"])

    def test_long(self) -> None:
        validate_args("ls_tree", ["--long"])


class TestValidateArgsLsFilesAllowed:
    """Allowed ls-files flags pass through silently."""

    def test_cached(self) -> None:
        validate_args("ls_files", ["--cached"])

    def test_others(self) -> None:
        validate_args("ls_files", ["--others"])

    def test_exclude_standard(self) -> None:
        validate_args("ls_files", ["--exclude-standard"])


class TestValidateArgsLsRemoteAllowed:
    """Allowed ls-remote flags pass through silently."""

    def test_heads(self) -> None:
        validate_args("ls_remote", ["--heads"])

    def test_tags(self) -> None:
        validate_args("ls_remote", ["--tags"])

    def test_get_url(self) -> None:
        validate_args("ls_remote", ["--get-url"])


class TestValidateArgsCheckIgnoreAllowed:
    """Allowed check-ignore flags pass through silently."""

    def test_verbose_short(self) -> None:
        validate_args("check_ignore", ["-v"])

    def test_verbose_long(self) -> None:
        validate_args("check_ignore", ["--verbose"])

    def test_non_matching_short(self) -> None:
        validate_args("check_ignore", ["-n"])

    def test_non_matching_long(self) -> None:
        validate_args("check_ignore", ["--non-matching"])

    def test_no_index(self) -> None:
        validate_args("check_ignore", ["--no-index"])

    def test_combined_verbose_non_matching(self) -> None:
        validate_args("check_ignore", ["-v", "-n"])


class TestValidateArgsCheckIgnoreRejected:
    """Disallowed check-ignore flags raise ValueError."""

    def test_unknown_flag_raises(self) -> None:
        with pytest.raises(ValueError, match="not in the security allowlist"):
            validate_args("check_ignore", ["--stdin"])

    def test_quiet_rejected(self) -> None:
        with pytest.raises(ValueError, match="not in the security allowlist"):
            validate_args("check_ignore", ["-q"])


class TestSupportsPathspecCheckIgnore:
    """check_ignore is registered as a pathspec-supporting command."""

    def test_check_ignore_in_supports_pathspec(self) -> None:
        from mcp_workspace.git_operations.arg_validation import _SUPPORTS_PATHSPEC

        assert "check_ignore" in _SUPPORTS_PATHSPEC


class TestAllowlistsCheckIgnore:
    """check_ignore is registered in the per-command allowlist registry."""

    def test_check_ignore_in_allowlists(self) -> None:
        from mcp_workspace.git_operations.arg_validation import (
            _ALLOWLISTS,
            CHECK_IGNORE_ALLOWED_FLAGS,
        )

        assert "check_ignore" in _ALLOWLISTS
        assert _ALLOWLISTS["check_ignore"] == CHECK_IGNORE_ALLOWED_FLAGS


class TestValidateArgsCrossCommandIsolation:
    """Flags valid for one command must not work in another."""

    def test_staged_rejected_in_log(self) -> None:
        with pytest.raises(ValueError, match="--staged"):
            validate_args("log", ["--staged"])

    def test_graph_rejected_in_diff(self) -> None:
        with pytest.raises(ValueError, match="--graph"):
            validate_args("diff", ["--graph"])

    def test_porcelain_rejected_in_merge_base(self) -> None:
        with pytest.raises(ValueError, match="--porcelain"):
            validate_args("merge_base", ["--porcelain"])

    def test_prune_rejected_in_show(self) -> None:
        with pytest.raises(ValueError, match="--prune"):
            validate_args("show", ["--prune"])

    def test_cached_rejected_in_branch(self) -> None:
        with pytest.raises(ValueError, match="--cached"):
            validate_args("branch", ["--cached"])

    def test_heads_rejected_in_ls_files(self) -> None:
        with pytest.raises(ValueError, match="--heads"):
            validate_args("ls_files", ["--heads"])


class TestValidateBranchHasReadFlag:
    """validate_branch_has_read_flag rejects bare args, accepts read-only flags."""

    def test_bare_args_rejected(self) -> None:
        with pytest.raises(ValueError, match="read-only flag"):
            validate_branch_has_read_flag(["new-branch"])

    def test_empty_args_rejected(self) -> None:
        with pytest.raises(ValueError, match="read-only flag"):
            validate_branch_has_read_flag([])

    def test_list_passes(self) -> None:
        validate_branch_has_read_flag(["--list"])

    def test_all_passes(self) -> None:
        validate_branch_has_read_flag(["-a"])

    def test_show_current_passes(self) -> None:
        validate_branch_has_read_flag(["--show-current"])

    def test_verbose_passes(self) -> None:
        validate_branch_has_read_flag(["-v"])

    def test_sort_with_value_passes(self) -> None:
        validate_branch_has_read_flag(["--sort=committerdate"])


class TestValidateArgsUnknownCommand:
    """Unknown commands raise ValueError."""

    def test_push_rejected(self) -> None:
        with pytest.raises(ValueError, match="push"):
            validate_args("push", [])

    def test_reset_rejected(self) -> None:
        with pytest.raises(ValueError, match="reset"):
            validate_args("reset", ["--hard"])

    @pytest.mark.parametrize(
        ("command", "suggestion"),
        [
            ("ls-remote", "ls_remote"),
            ("rev-parse", "rev_parse"),
            ("merge-base", "merge_base"),
            ("check-ignore", "check_ignore"),
        ],
    )
    def test_hyphenated_name_suggests_underscore(
        self, command: str, suggestion: str
    ) -> None:
        with pytest.raises(ValueError) as exc_info:
            validate_args(command, [])
        assert str(exc_info.value) == (
            f"Unknown command: '{command}' — did you mean '{suggestion}'?"
        )

    @pytest.mark.parametrize("command", ["push", "ls-foo", "cherry-pick"])
    def test_no_hint_without_supported_underscore_form(self, command: str) -> None:
        with pytest.raises(ValueError) as exc_info:
            validate_args(command, [])
        assert str(exc_info.value) == f"Unknown command: '{command}'"


class TestCommandNameHint:
    """The hint names a supported command only."""

    def test_hyphenated_supported(self) -> None:
        assert command_name_hint("ls-tree") == " — did you mean 'ls_tree'?"

    def test_already_underscored_gets_no_hint(self) -> None:
        assert command_name_hint("ls_remote") == ""

    def test_unsupported_gets_no_hint(self) -> None:
        assert command_name_hint("cherry-pick") == ""


class TestValidateArgsFlagEqualsValue:
    """Flags with = values are matched by prefix."""

    def test_format_equals_oneline(self) -> None:
        validate_args("log", ["--format=oneline"])

    def test_diff_algorithm_equals_patience(self) -> None:
        validate_args("diff", ["--diff-algorithm=patience"])

    def test_date_equals_relative(self) -> None:
        validate_args("log", ["--date=relative"])


class TestValidateArgsShortFlagWithValue:
    """Short flags with attached values matched by 2-char prefix."""

    def test_n5(self) -> None:
        validate_args("log", ["-n5"])

    def test_u3(self) -> None:
        validate_args("diff", ["-U3"])

    def test_short_untracked(self) -> None:
        validate_args("status", ["-u"])


class TestValidateArgsNumericFlags:
    """Bare numeric flags like -10 are allowed for opted-in commands."""

    def test_log_numeric_flag(self) -> None:
        validate_args("log", ["--oneline", "-10"])

    def test_show_numeric_flag(self) -> None:
        validate_args("show", ["-3"])

    def test_diff_numeric_flag(self) -> None:
        validate_args("diff", ["-5"])

    def test_log_numeric_zero(self) -> None:
        validate_args("log", ["-0"])

    def test_status_rejects_numeric_flag(self) -> None:
        with pytest.raises(ValueError, match="-10"):
            validate_args("status", ["-10"])

    def test_branch_rejects_numeric_flag(self) -> None:
        with pytest.raises(ValueError, match="-5"):
            validate_args("branch", ["-5"])

    def test_non_numeric_flag_still_rejected(self) -> None:
        with pytest.raises(ValueError, match="-abc"):
            validate_args("log", ["-abc"])

    def test_mixed_alphanumeric_flag_rejected(self) -> None:
        with pytest.raises(ValueError, match="-12abc"):
            validate_args("log", ["-12abc"])


class TestSplitArgsPathspec:
    """split_args_pathspec splits args on '--' for pathspec commands."""

    def test_no_op_for_non_pathspec_command(self) -> None:
        assert split_args_pathspec("merge_base", ["--", "x"], None) == (
            ["--", "x"],
            None,
        )

    def test_no_op_when_no_double_dash(self) -> None:
        assert split_args_pathspec("log", ["--oneline"], None) == (
            ["--oneline"],
            None,
        )

    def test_split_with_one_path(self) -> None:
        assert split_args_pathspec("diff", ["main", "--", "README.md"], None) == (
            ["main"],
            ["README.md"],
        )

    def test_split_with_multiple_paths(self) -> None:
        assert split_args_pathspec("log", ["--", "a.py", "b.py"], None) == (
            [],
            ["a.py", "b.py"],
        )

    def test_empty_tail_is_noop(self) -> None:
        assert split_args_pathspec("log", ["--"], None) == ([], None)

    def test_empty_tail_preserves_explicit_pathspec(self) -> None:
        assert split_args_pathspec("log", ["--"], ["x"]) == ([], ["x"])

    def test_multiple_double_dash_rejected(self) -> None:
        with pytest.raises(ValueError, match="Multiple '--'"):
            split_args_pathspec("diff", ["--", "a", "--", "b"], None)

    def test_conflict_with_explicit_pathspec_rejected(self) -> None:
        with pytest.raises(ValueError, match="either '--' in args or the 'pathspec'"):
            split_args_pathspec("diff", ["--", "x"], ["y"])

    def test_preserves_pathspec_when_no_double_dash(self) -> None:
        assert split_args_pathspec("log", ["main"], ["README.md"]) == (
            ["main"],
            ["README.md"],
        )
