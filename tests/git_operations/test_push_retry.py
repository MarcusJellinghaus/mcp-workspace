"""Tests for retrying a git push that failed with a transient GitHub error."""

import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock, call, patch

import pytest
from git.exc import GitCommandError

from mcp_workspace.git_operations._push_retry import _match_transient, retry_push
from mcp_workspace.git_operations._subprocess_git import GitOutput
from mcp_workspace.git_operations.branches import delete_branch
from mcp_workspace.git_operations.remotes import (
    git_push,
    push_branch,
    push_current_branch,
)

MODULE = "mcp_workspace.git_operations._push_retry"
REMOTES = "mcp_workspace.git_operations.remotes"
BRANCHES = "mcp_workspace.git_operations.branches"

REJECTED_500 = (
    "remote: Internal Server Error\n"
    " ! [remote rejected] b -> b (Internal Server Error)\n"
    "error: failed to push some refs to 'https://github.com/o/r.git'"
)
FATAL_500 = (
    "remote: Internal Server Error\n"
    "fatal: unable to access 'https://github.com/o/r.git/': "
    "The requested URL returned error: 500"
)
NON_FAST_FORWARD = " ! [rejected]        b -> b (non-fast-forward)"
STALE_LEASE = " ! [rejected] b -> b (stale info)"
AUTH_FAILED = "fatal: Authentication failed for 'https://github.com/o/r.git/'"

TRANSIENT_SHAPES = [
    " ! [remote rejected] b -> b (Internal Server Error)",
    " ! [remote rejected] b -> b (failed)",
    *[
        "fatal: unable to access 'https://github.com/o/r.git/': "
        f"The requested URL returned error: {code}"
        for code in (500, 502, 503, 504)
    ],
    *[f"error: RPC failed; HTTP {code} curl 22" for code in (500, 502, 503, 504)],
]
TRANSIENT_IDS = [
    "internal-server-error",
    "failed",
    *[f"returned-error-{code}" for code in (500, 502, 503, 504)],
    *[f"rpc-failed-{code}" for code in (500, 502, 503, 504)],
]


def _git_error(stderr: str) -> GitCommandError:
    """Build a GitCommandError the way GitPython raises it for a failed push."""
    return GitCommandError(["git", "push", "origin", "b"], 1, stderr=stderr)


def _failed(stderr: str | None) -> dict[str, Any]:
    """Build a failed run_git_timed-like result."""
    return {
        "success": False,
        "error": "push failed",
        "returncode": 1 if stderr is not None else None,
        "stderr": stderr,
        "stdout": "",
    }


def _ok() -> dict[str, Any]:
    """Build a successful run_git_timed-like result."""
    return {
        "success": True,
        "error": None,
        "returncode": 0,
        "stderr": "",
        "stdout": "",
    }


class TestMatchTransient:
    """The stderr matcher recognises only transient GitHub failure lines."""

    @pytest.mark.parametrize(
        ("stderr", "expected"),
        [
            (REJECTED_500, "! [remote rejected] b -> b (Internal Server Error)"),
            (
                FATAL_500,
                "fatal: unable to access 'https://github.com/o/r.git/': "
                "The requested URL returned error: 500",
            ),
            (
                " ! [remote rejected] b (Internal Server Error)",
                "! [remote rejected] b (Internal Server Error)",
            ),
        ],
        ids=["remote-rejected", "fatal-500", "remote-delete"],
    )
    def test_matches_transient_line(self, stderr: str, expected: str) -> None:
        """A transient failure line is returned stripped."""
        assert _match_transient(stderr) == expected

    @pytest.mark.parametrize(
        "stderr", [REJECTED_500, FATAL_500], ids=["remote-rejected", "fatal-500"]
    )
    def test_matches_gitpython_decorated_stderr(self, stderr: str) -> None:
        """GitPython's decorated stderr form still matches."""
        decorated = _git_error(stderr).stderr
        line = _match_transient(decorated)
        assert line is not None
        assert "Internal Server Error" in line or "error: 500" in line

    @pytest.mark.parametrize(
        "stderr",
        [
            "fatal: unable to access 'https://github.com/o/r.git/': "
            "The requested URL returned error: 5000",
            NON_FAST_FORWARD,
            None,
            "",
        ],
        ids=["error-5000", "non-fast-forward", "none", "empty"],
    )
    def test_no_match(self, stderr: str | None) -> None:
        """Anything other than a transient failure yields None."""
        assert _match_transient(stderr) is None


class TestRetryPushGitPython:
    """retry_push with a function that raises GitCommandError."""

    def test_500_then_success(self) -> None:
        """A single transient failure is retried once after the first wait."""
        fn = MagicMock(side_effect=[_git_error(REJECTED_500), "ok"])
        with patch(f"{MODULE}.time.sleep") as sleep:
            assert retry_push(fn, "origin", "b") == "ok"
        assert fn.call_count == 2
        fn.assert_has_calls([call("origin", "b"), call("origin", "b")])
        sleep.assert_called_once_with(5.0)

    def test_500_every_attempt_raises_last_error(self) -> None:
        """After two transient failures the second error reaches the caller."""
        errors = [_git_error(REJECTED_500) for _ in range(2)]
        fn = MagicMock(side_effect=errors)
        with patch(f"{MODULE}.time.sleep") as sleep:
            with pytest.raises(GitCommandError) as exc_info:
                retry_push(fn)
        assert exc_info.value is errors[1]
        assert fn.call_count == 2
        assert [c.args[0] for c in sleep.call_args_list] == [5.0]


class TestRetryPushDict:
    """retry_push with a run_git_timed-like function returning a dict."""

    def test_500_then_success(self) -> None:
        """A failed transient result is retried and the success dict returned."""
        success = _ok()
        fn = MagicMock(side_effect=[_failed(FATAL_500), success])
        with patch(f"{MODULE}.time.sleep"):
            assert retry_push(fn) is success
        assert fn.call_count == 2

    def test_500_every_attempt_returns_last_result(self) -> None:
        """After two transient failures the second failed result is returned."""
        results = [_failed(FATAL_500) for _ in range(2)]
        fn = MagicMock(side_effect=results)
        with patch(f"{MODULE}.time.sleep"):
            assert retry_push(fn) is results[1]
        assert fn.call_count == 2

    def test_success_first_call(self) -> None:
        """A successful first result is returned without retry."""
        success = _ok()
        fn = MagicMock(return_value=success)
        with patch(f"{MODULE}.time.sleep") as sleep:
            assert retry_push(fn) is success
        fn.assert_called_once()
        sleep.assert_not_called()


class TestTransientShapes:
    """Each transient failure shape is retried by both push mechanisms."""

    @pytest.mark.parametrize("mode", ["gitpython", "dict"])
    @pytest.mark.parametrize("stderr", TRANSIENT_SHAPES, ids=TRANSIENT_IDS)
    def test_shape_retried(self, stderr: str, mode: str) -> None:
        """A transient failure is retried and the success value returned."""
        success: Any
        if mode == "gitpython":
            success = "ok"
            fn = MagicMock(side_effect=[_git_error(stderr), success])
        else:
            success = _ok()
            fn = MagicMock(side_effect=[_failed(stderr), success])
        with patch(f"{MODULE}.time.sleep"):
            assert retry_push(fn) is success
        assert fn.call_count == 2


class TestRetrySchedule:
    """The attempts keyword sets the number of calls and the waits."""

    @pytest.mark.parametrize(
        ("kwargs", "sleeps"),
        [
            ({}, [5.0]),
            ({"attempts": 1}, []),
            ({"attempts": 4}, [5.0, 15.0, 30.0]),
            ({"attempts": 6}, [5.0, 15.0, 30.0, 60.0, 60.0]),
        ],
        ids=["default", "one", "four", "six"],
    )
    def test_schedule(self, kwargs: dict[str, Any], sleeps: list[float]) -> None:
        """Every attempt fails; the last result is returned after the waits."""
        failed = _failed(FATAL_500)
        fn = MagicMock(return_value=failed)
        with patch(f"{MODULE}.time.sleep") as sleep:
            assert retry_push(fn, **kwargs) is failed
        assert fn.call_count == len(sleeps) + 1
        assert [c.args[0] for c in sleep.call_args_list] == sleeps
        assert all(not c.kwargs for c in fn.call_args_list)

    def test_zero_attempts_rejected(self) -> None:
        """attempts below 1 raises ValueError before fn is called."""
        fn = MagicMock()
        with pytest.raises(ValueError):
            retry_push(fn, attempts=0)
        fn.assert_not_called()

    @pytest.mark.parametrize(
        ("push", "args"),
        [
            (git_push, (Path("repo"),)),
            (push_branch, ("feature", Path("repo"))),
            (push_current_branch, (Path("repo"),)),
        ],
        ids=["git_push", "push_branch", "push_current_branch"],
    )
    def test_push_functions_reject_zero_attempts(
        self, push: Callable[..., Any], args: tuple[Any, ...]
    ) -> None:
        """Each push function raises ValueError before any git call."""
        repo = Mock()
        run = MagicMock()

        @contextmanager
        def fake_safe_repo_context(_path: Path) -> Iterator[Mock]:
            yield repo

        with (
            patch(f"{REMOTES}.is_git_repository", return_value=False),
            patch(f"{REMOTES}.safe_repo_context", fake_safe_repo_context),
            patch(f"{REMOTES}.run_git_timed", run),
        ):
            with pytest.raises(ValueError):
                push(*args, attempts=0)
        repo.git.push.assert_not_called()
        run.assert_not_called()


class TestNoRetry:
    """Failures other than transient ones are passed through after one call."""

    @pytest.mark.parametrize(
        "stderr",
        [
            NON_FAST_FORWARD,
            STALE_LEASE,
            AUTH_FAILED,
            " ! [remote rejected] b -> b (pre-receive hook declined)",
            " ! [remote rejected] b -> b (protected branch hook declined)",
            " ! [rejected]        b -> b (fetch first)",
            " ! [remote rejected] b -> b (failed to lock)",
            " ! [remote rejected] b -> b (failed to update ref)",
        ],
        ids=[
            "non-fast-forward",
            "stale-lease",
            "auth-failure",
            "hook-declined",
            "protected-branch",
            "fetch-first",
            "failed-to-lock",
            "failed-to-update-ref",
        ],
    )
    def test_git_error_raised_once(self, stderr: str) -> None:
        """A non-transient GitCommandError propagates on the first attempt."""
        error = _git_error(stderr)
        fn = MagicMock(side_effect=error)
        with patch(f"{MODULE}.time.sleep") as sleep:
            with pytest.raises(GitCommandError) as exc_info:
                retry_push(fn)
        assert exc_info.value is error
        fn.assert_called_once()
        sleep.assert_not_called()

    def test_timeout_result_returned_once(self) -> None:
        """A timeout result (stderr None) is returned without retry."""
        timeout = _failed(None)
        fn = MagicMock(return_value=timeout)
        with patch(f"{MODULE}.time.sleep") as sleep:
            assert retry_push(fn) is timeout
        fn.assert_called_once()
        sleep.assert_not_called()

    def test_other_exception_propagates(self) -> None:
        """An exception other than GitCommandError is not caught."""
        fn = MagicMock(side_effect=OSError("boom"))
        with patch(f"{MODULE}.time.sleep") as sleep:
            with pytest.raises(OSError, match="boom"):
                retry_push(fn)
        fn.assert_called_once()
        sleep.assert_not_called()


class TestRetryLogging:
    """Each retry logs one WARNING with credentials scrubbed."""

    def test_one_warning_per_retry(self, caplog: pytest.LogCaptureFixture) -> None:
        """Two transient failures then success log exactly two warnings."""
        fn = MagicMock(
            side_effect=[_git_error(REJECTED_500), _git_error(REJECTED_500), "ok"]
        )
        with patch(f"{MODULE}.time.sleep"):
            with caplog.at_level(logging.WARNING):
                assert retry_push(fn, attempts=3) == "ok"
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 2
        assert "attempt 1 of 3" in warnings[0].getMessage()
        assert "5 s" in warnings[0].getMessage()
        assert "attempt 2 of 3" in warnings[1].getMessage()
        assert "15 s" in warnings[1].getMessage()

    def test_warning_scrubs_credentials(self, caplog: pytest.LogCaptureFixture) -> None:
        """A URL with userinfo in the matched line is logged without it."""
        stderr = (
            "fatal: unable to access 'https://user:secret@github.com/o/r.git/': "
            "The requested URL returned error: 500"
        )
        fn = MagicMock(side_effect=[_failed(stderr), _ok()])
        with patch(f"{MODULE}.time.sleep"):
            with caplog.at_level(logging.WARNING):
                retry_push(fn)
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "secret" not in warnings[0].getMessage()
        assert "error: 500" in warnings[0].getMessage()


# Copied from mcp_coder src/mcp_coder/workflow_steps/commit.py::_REJECTED_STATUS_LINE;
# git_push's error text must stay parseable by it.
_REJECTED_STATUS_LINE = re.compile(
    r"^[ \t]*! \[rejected\] .*\((?:fetch first|non-fast-forward)\)", re.MULTILINE
)

NON_FAST_FORWARD_PUSH = (
    "To https://github.com/o/r.git\n"
    " ! [rejected]        b -> b (non-fast-forward)\n"
    "error: failed to push some refs to 'https://github.com/o/r.git'"
)


def _origin() -> Mock:
    """Build an origin remote mock (``Mock(name=...)`` does not set ``.name``)."""
    origin = Mock()
    origin.name = "origin"
    return origin


def _run_with_repo(target: str, repo: Mock, fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Run fn with the repo access in module ``target`` faked to yield repo."""

    @contextmanager
    def fake_safe_repo_context(_path: Path) -> Iterator[Mock]:
        yield repo

    with (
        patch(f"{target}.is_git_repository", return_value=True),
        patch(f"{target}.safe_repo_context", fake_safe_repo_context),
        patch(f"{MODULE}.time.sleep"),
    ):
        return fn(*args, **kwargs)


def _push_repo(*push_effects: Any) -> Mock:
    """Build a repo mock on branch ``b`` whose push yields push_effects."""
    repo = Mock()
    repo.active_branch.name = "b"
    repo.git.push.side_effect = list(push_effects)
    return repo


class TestGitPushRetry:
    """git_push retries a push that failed with a transient GitHub error."""

    def test_500_then_success(self) -> None:
        """A single transient failure is retried and the push succeeds."""
        repo = _push_repo(_git_error(REJECTED_500), None)
        result = _run_with_repo(REMOTES, repo, git_push, Path("repo"))
        assert result == {"success": True, "error": None}
        assert repo.git.push.call_args_list == [call("origin", "b")] * 2

    def test_force_with_lease_500_then_success(self) -> None:
        """A force-with-lease push is retried with the same arguments."""
        repo = _push_repo(_git_error(REJECTED_500), None)
        result = _run_with_repo(
            REMOTES, repo, git_push, Path("repo"), force_with_lease=True
        )
        assert result == {"success": True, "error": None}
        assert (
            repo.git.push.call_args_list
            == [call("--force-with-lease", "origin", "b")] * 2
        )

    def test_500_every_attempt(self, caplog: pytest.LogCaptureFixture) -> None:
        """After two transient failures the second error is reported and logged once."""
        errors = [_git_error(REJECTED_500) for _ in range(2)]
        repo = _push_repo(*errors)
        with caplog.at_level(logging.WARNING):
            result = _run_with_repo(REMOTES, repo, git_push, Path("repo"))
        assert result["success"] is False
        assert repo.git.push.call_count == 2
        assert result["error"].startswith("Git error during push: ")
        assert result["error"] == f"Git error during push: {errors[1]}"
        error_records = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert len(error_records) == 1

    def test_attempts_reaches_helper_not_git(self) -> None:
        """attempts=3 gives three pushes with unchanged arguments."""
        repo = _push_repo(*[_git_error(REJECTED_500) for _ in range(3)])
        result = _run_with_repo(REMOTES, repo, git_push, Path("repo"), attempts=3)
        assert result["success"] is False
        assert repo.git.push.call_args_list == [call("origin", "b")] * 3

    def test_500_then_non_fast_forward(self) -> None:
        """A rejection after a transient failure stays parseable for mcp_coder."""
        repo = _push_repo(
            _git_error(REJECTED_500), _git_error(NON_FAST_FORWARD_PUSH), None
        )
        result = _run_with_repo(REMOTES, repo, git_push, Path("repo"))
        assert result["success"] is False
        assert repo.git.push.call_count == 2
        assert _REJECTED_STATUS_LINE.search(result["error"]) is not None

    def test_non_fast_forward_not_retried(self) -> None:
        """A non-fast-forward rejection is reported after one attempt."""
        repo = _push_repo(_git_error(NON_FAST_FORWARD_PUSH), None)
        result = _run_with_repo(REMOTES, repo, git_push, Path("repo"))
        assert result["success"] is False
        assert repo.git.push.call_count == 1


class TestPushBranchRetry:
    """push_branch retries a push that failed with a transient GitHub error."""

    @staticmethod
    def _push(repo: Mock, **kwargs: Any) -> bool:
        repo.remotes = [_origin()]
        with patch(f"{REMOTES}.branch_exists", return_value=True):
            result: bool = _run_with_repo(
                REMOTES,
                repo,
                push_branch,
                "feature",
                Path("repo"),
                set_upstream=True,
                **kwargs,
            )
        return result

    def test_500_then_success(self) -> None:
        """A single transient failure is retried and the push succeeds."""
        repo = _push_repo(_git_error(REJECTED_500), None)
        assert self._push(repo) is True
        assert (
            repo.git.push.call_args_list
            == [call("--set-upstream", "origin", "feature")] * 2
        )

    def test_500_every_attempt(self) -> None:
        """After two transient failures the push fails."""
        repo = _push_repo(*[_git_error(REJECTED_500) for _ in range(2)])
        assert self._push(repo) is False
        assert repo.git.push.call_count == 2

    def test_attempts_reaches_helper_not_git(self) -> None:
        """attempts=3 gives three pushes with unchanged arguments."""
        repo = _push_repo(*[_git_error(REJECTED_500) for _ in range(3)])
        assert self._push(repo, attempts=3) is False
        assert (
            repo.git.push.call_args_list
            == [call("--set-upstream", "origin", "feature")] * 3
        )


class TestDeleteBranchRetry:
    """delete_branch retries a remote delete that failed with a transient error."""

    @staticmethod
    def _delete(*push_effects: Any) -> tuple[bool, Mock]:
        repo = _push_repo(*push_effects)
        branches = [Mock(), Mock()]
        branches[0].name = "main"
        branches[1].name = "feature"
        repo.branches = branches
        repo.active_branch.name = "main"
        repo.remotes = [_origin()]
        repo.git.branch = Mock()
        result: bool = _run_with_repo(
            BRANCHES, repo, delete_branch, "feature", Path("repo"), delete_remote=True
        )
        return result, repo

    def test_500_then_success(self) -> None:
        """A single transient failure is retried and the remote branch deleted."""
        result, repo = self._delete(_git_error(REJECTED_500), None)
        assert result is True
        assert (
            repo.git.push.call_args_list == [call("origin", "--delete", "feature")] * 2
        )

    def test_500_every_attempt_still_succeeds(self) -> None:
        """Remote deletion stays best-effort after two transient failures."""
        result, repo = self._delete(*[_git_error(REJECTED_500) for _ in range(2)])
        assert result is True
        assert repo.git.push.call_count == 2


REFSPEC = "refs/heads/b:refs/heads/b"
SUBPROCESS_REJECTED_500 = (
    " ! [remote rejected] refs/heads/b -> b (Internal Server Error)"
)


def _git_output(
    success: bool,
    returncode: int | None,
    stderr: str | None,
    error: str | None = None,
) -> GitOutput:
    """Build a run_git_timed result."""
    return GitOutput(
        success=success,
        error=error if error is not None or success else "git push failed",
        returncode=returncode,
        stderr=stderr,
        stdout="",
    )


def _push_current(
    project_dir: Path, *results: GitOutput, force: bool = False, **kwargs: Any
) -> tuple[Any, MagicMock]:
    """Run push_current_branch with run_git_timed yielding results."""
    run = MagicMock(side_effect=list(results))

    @contextmanager
    def fake_safe_repo_context(_path: Path) -> Iterator[Mock]:
        yield Mock()

    with (
        patch(f"{REMOTES}.is_git_repository", return_value=True),
        patch(f"{REMOTES}.get_current_branch_name", return_value="b"),
        patch(f"{REMOTES}.run_git_timed", run),
        patch(f"{REMOTES}.safe_repo_context", fake_safe_repo_context),
        patch(f"{REMOTES}._force_push_precondition", return_value=None),
        patch(f"{MODULE}.time.sleep"),
    ):
        return push_current_branch(project_dir, force=force, **kwargs), run


class TestPushCurrentBranchRetry:
    """push_current_branch retries a push that failed with a transient error."""

    def test_500_then_success(self) -> None:
        """A single transient failure is retried with the same argv."""
        project_dir = Path("repo")
        result, run = _push_current(
            project_dir,
            _git_output(False, 1, SUBPROCESS_REJECTED_500),
            _git_output(True, 0, ""),
        )
        assert result["success"] is True
        assert (
            run.call_args_list
            == [call(project_dir, "push", "-u", "origin", REFSPEC)] * 2
        )

    def test_force_500_then_success(self) -> None:
        """A force push is retried with the lease flags kept."""
        project_dir = Path("repo")
        result, run = _push_current(
            project_dir,
            _git_output(False, 128, FATAL_500),
            _git_output(True, 0, ""),
            force=True,
        )
        assert result["success"] is True
        expected = call(
            project_dir,
            "push",
            "-u",
            "--force-with-lease",
            "--force-if-includes",
            "origin",
            REFSPEC,
        )
        assert run.call_args_list == [expected] * 2

    def test_500_every_attempt_returns_last_result(self) -> None:
        """After two transient failures the second result is returned."""
        last_stderr = f"{SUBPROCESS_REJECTED_500}\nattempt 2"
        result, run = _push_current(
            Path("repo"),
            _git_output(False, 1, SUBPROCESS_REJECTED_500),
            _git_output(False, 128, last_stderr),
        )
        assert result["success"] is False
        assert result["stderr"] == last_stderr
        assert result["returncode"] == 128
        assert run.call_count == 2

    def test_attempts_reaches_helper_not_git(self) -> None:
        """attempts=3 gives three pushes with unchanged argv."""
        project_dir = Path("repo")
        result, run = _push_current(
            project_dir,
            *[_git_output(False, 1, SUBPROCESS_REJECTED_500) for _ in range(3)],
            attempts=3,
        )
        assert result["success"] is False
        assert (
            run.call_args_list
            == [call(project_dir, "push", "-u", "origin", REFSPEC)] * 3
        )

    def test_timeout_not_retried(self) -> None:
        """A timeout result is returned as is after one attempt."""
        error = "git push timed out after 120 s"
        result, run = _push_current(
            Path("repo"), _git_output(False, None, None, error=error)
        )
        assert result == {
            "success": False,
            "error": error,
            "returncode": None,
            "stderr": None,
        }
        assert run.call_count == 1

    def test_stale_lease_not_retried(self) -> None:
        """A stale-lease rejection is returned after one attempt."""
        result, run = _push_current(
            Path("repo"), _git_output(False, 1, STALE_LEASE), force=True
        )
        assert result["success"] is False
        assert result["stderr"] == STALE_LEASE
        assert run.call_count == 1
