"""Tests for ``github_security_rows`` and its local-file checks and row mapping.

The probe tests call the real ``verify_github_security`` with only
``BaseGitHubManager`` patched, so they pin the probe's value strings and the
no-token outcome that ``_map_security_row`` relies on. No live calls.
"""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from mcp_coder_utils.verify_render import STATUS_SYMBOLS, render_rows

from mcp_workspace.cli.verify_formatting import format_github_security_section
from mcp_workspace.github_operations import GithubException
from mcp_workspace.github_operations._types import CheckResult
from mcp_workspace.github_operations.security_rows import (
    _check_dependabot_config,
    _combine_codeql,
    _find_codeql_workflow,
    _map_security_row,
    github_security_rows,
)

_SECURITY_ROWS = "mcp_workspace.github_operations.security_rows"
_PROBES = "mcp_workspace.github_operations._security_probes"


def _write_dependabot(project_dir: Path, content: str) -> None:
    github_dir = project_dir / ".github"
    github_dir.mkdir(parents=True, exist_ok=True)
    (github_dir / "dependabot.yml").write_text(content, encoding="utf-8")


class TestCheckDependabotConfig:
    """``_check_dependabot_config`` reads ``.github/dependabot.yml``."""

    def test_missing_file_returns_false(self, tmp_path: Path) -> None:
        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is False
        assert result["value"] == "not present"
        assert result["severity"] == "warning"

    def test_invalid_yaml_returns_false(self, tmp_path: Path) -> None:
        _write_dependabot(tmp_path, "updates: [unterminated")

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is False
        assert "invalid YAML" in result["value"]

    def test_no_updates_key_returns_false(self, tmp_path: Path) -> None:
        _write_dependabot(tmp_path, "version: 2\n")

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is False
        assert result["value"] == "no ecosystems configured"

    def test_empty_updates_list_returns_false(self, tmp_path: Path) -> None:
        _write_dependabot(tmp_path, "version: 2\nupdates: []\n")

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is False
        assert result["value"] == "no ecosystems configured"

    def test_single_ecosystem(self, tmp_path: Path) -> None:
        _write_dependabot(
            tmp_path,
            "version: 2\n"
            "updates:\n"
            '  - package-ecosystem: "pip"\n'
            '    directory: "/"\n'
            "    schedule:\n"
            '      interval: "weekly"\n',
        )

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is True
        assert "pip: weekly" in result["value"]

    def test_multi_ecosystem_uniform_schedule(self, tmp_path: Path) -> None:
        _write_dependabot(
            tmp_path,
            "version: 2\n"
            "updates:\n"
            '  - package-ecosystem: "pip"\n'
            '    directory: "/"\n'
            "    schedule:\n"
            '      interval: "weekly"\n'
            '  - package-ecosystem: "npm"\n'
            '    directory: "/"\n'
            "    schedule:\n"
            '      interval: "weekly"\n',
        )

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is True
        assert "pip, npm: weekly" in result["value"]

    def test_multi_ecosystem_mixed_schedule(self, tmp_path: Path) -> None:
        _write_dependabot(
            tmp_path,
            "version: 2\n"
            "updates:\n"
            '  - package-ecosystem: "pip"\n'
            '    directory: "/"\n'
            "    schedule:\n"
            '      interval: "weekly"\n'
            '  - package-ecosystem: "npm"\n'
            '    directory: "/"\n'
            "    schedule:\n"
            '      interval: "daily"\n',
        )

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is True
        assert "pip: weekly, npm: daily" in result["value"]

    def test_unreadable_file_returns_false(self, tmp_path: Path) -> None:
        github_dir = tmp_path / ".github"
        github_dir.mkdir()
        (github_dir / "dependabot.yml").write_bytes(b"\xff\xfe\x00bad\x80")

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is False
        assert result["value"] == "unreadable"

    def test_yaml_extension_accepted(self, tmp_path: Path) -> None:
        github_dir = tmp_path / ".github"
        github_dir.mkdir()
        (github_dir / "dependabot.yaml").write_text(
            "version: 2\nupdates:\n"
            '  - package-ecosystem: "pip"\n'
            "    schedule:\n"
            '      interval: "weekly"\n',
            encoding="utf-8",
        )

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is True
        assert ".github/dependabot.yaml (pip: weekly)" in result["value"]

    def test_yml_preferred_over_yaml(self, tmp_path: Path) -> None:
        _write_dependabot(
            tmp_path,
            "version: 2\nupdates:\n"
            '  - package-ecosystem: "pip"\n'
            "    schedule:\n"
            '      interval: "weekly"\n',
        )
        (tmp_path / ".github" / "dependabot.yaml").write_text(
            "version: 2\n", encoding="utf-8"
        )

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is True
        assert "dependabot.yml (pip" in result["value"]

    def test_updates_without_valid_entries_returns_false(self, tmp_path: Path) -> None:
        _write_dependabot(tmp_path, "version: 2\nupdates:\n  - foo\n  - 42\n")

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is False
        assert result["value"] == "no ecosystems configured"

    def test_null_schedule_does_not_crash(self, tmp_path: Path) -> None:
        _write_dependabot(
            tmp_path,
            "version: 2\n"
            "updates:\n"
            '  - package-ecosystem: "pip"\n'
            '    directory: "/"\n'
            "    schedule:\n",
        )

        result = _check_dependabot_config(tmp_path)

        assert result["ok"] is True
        assert "pip: ?" in result["value"]


def _write_workflow(project_dir: Path, filename: str, content: str) -> None:
    workflows_dir = project_dir / ".github" / "workflows"
    workflows_dir.mkdir(parents=True, exist_ok=True)
    (workflows_dir / filename).write_text(content, encoding="utf-8")


def _step_workflow(uses: str) -> str:
    """Return a one-job workflow whose single step uses ``uses``."""
    return f"name: W\non: push\njobs:\n  build:\n    steps:\n      - uses: {uses}\n"


class TestFindCodeqlWorkflow:
    """``_find_codeql_workflow`` returns the first workflow running a CodeQL analysis."""

    def test_no_workflows_dir_returns_none(self, tmp_path: Path) -> None:
        assert _find_codeql_workflow(tmp_path) is None

    def test_workflow_with_unrelated_content_returns_none(self, tmp_path: Path) -> None:
        _write_workflow(
            tmp_path,
            "ci.yml",
            "name: CI\non: push\njobs:\n  build:\n    steps:\n      - uses: actions/checkout@v4\n",
        )

        assert _find_codeql_workflow(tmp_path) is None

    def test_codeql_step_in_non_obvious_filename(self, tmp_path: Path) -> None:
        _write_workflow(
            tmp_path,
            "build.yml",
            "name: Build\non: push\njobs:\n  build:\n    steps:\n      - uses: github/codeql-action/analyze@v3\n",
        )

        assert _find_codeql_workflow(tmp_path) == "build.yml"

    def test_quoted_uses_value(self, tmp_path: Path) -> None:
        _write_workflow(
            tmp_path,
            "build.yml",
            'name: Build\non: push\njobs:\n  build:\n    steps:\n      - uses: "github/codeql-action/analyze@v3"\n',
        )

        assert _find_codeql_workflow(tmp_path) == "build.yml"

    def test_commented_out_uses_not_detected(self, tmp_path: Path) -> None:
        _write_workflow(
            tmp_path,
            "build.yml",
            "name: Build\non: push\njobs:\n  build:\n    steps:\n"
            "      # - uses: github/codeql-action/analyze@v3\n"
            "      - uses: actions/checkout@v4\n",
        )

        assert _find_codeql_workflow(tmp_path) is None

    def test_uses_text_inside_run_not_detected(self, tmp_path: Path) -> None:
        _write_workflow(
            tmp_path,
            "build.yml",
            "name: Build\non: push\njobs:\n  build:\n    steps:\n"
            "      - run: |\n"
            "          echo uses: github/codeql-action/analyze@v3\n",
        )

        assert _find_codeql_workflow(tmp_path) is None

    def test_invalid_yaml_workflow_skipped(self, tmp_path: Path) -> None:
        _write_workflow(tmp_path, "a.yml", "jobs: [unterminated")
        _write_workflow(tmp_path, "b.yml", "- just\n- a list\n")
        _write_workflow(tmp_path, "c.yml", "jobs:\n  x: null\n  y:\n    steps: 3\n")

        assert _find_codeql_workflow(tmp_path) is None

    def test_non_utf8_file_skipped_and_others_scanned(self, tmp_path: Path) -> None:
        workflows_dir = tmp_path / ".github" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "a.yml").write_bytes(b"\xff\xfe\x00bad\x80")
        _write_workflow(
            tmp_path,
            "b.yml",
            "jobs:\n  build:\n    steps:\n      - uses: github/codeql-action/analyze@v3\n",
        )

        assert _find_codeql_workflow(tmp_path) == "b.yml"

    def test_upload_sarif_only_not_detected(self, tmp_path: Path) -> None:
        """Uploading third-party SARIF (e.g. Scorecard) is not a CodeQL analysis."""
        _write_workflow(
            tmp_path,
            "scorecard.yml",
            _step_workflow("github/codeql-action/upload-sarif@v4"),
        )

        assert _find_codeql_workflow(tmp_path) is None

    def test_init_step_detected(self, tmp_path: Path) -> None:
        _write_workflow(
            tmp_path, "codeql.yml", _step_workflow("github/codeql-action/init@v3")
        )

        assert _find_codeql_workflow(tmp_path) == "codeql.yml"

    @pytest.mark.parametrize(
        "uses",
        [
            pytest.param("github/codeql-action/autobuild@v3", id="autobuild"),
            pytest.param("github/codeql-action@v3", id="bare"),
        ],
    )
    def test_other_codeql_actions_not_detected(self, uses: str, tmp_path: Path) -> None:
        _write_workflow(tmp_path, "codeql.yml", _step_workflow(uses))

        assert _find_codeql_workflow(tmp_path) is None

    def test_job_level_uses_not_detected(self, tmp_path: Path) -> None:
        """Only step-level ``uses:`` is read; a reusable-workflow call is ignored."""
        _write_workflow(
            tmp_path,
            "codeql.yml",
            "name: W\non: push\njobs:\n  x:\n    uses: github/codeql-action/analyze@v3\n",
        )

        assert _find_codeql_workflow(tmp_path) is None


def _check(ok: bool | None, value: str, error: str | None = None) -> CheckResult:
    result = CheckResult(ok=ok, value=value, severity="warning")
    if error is not None:
        result["error"] = error
    return result


class TestMapSecurityRow:
    """``_map_security_row`` passes probe rows through, applying three rules."""

    @pytest.mark.parametrize(
        ("key", "row", "expected_ok", "expected_value"),
        [
            pytest.param(
                "code_scanning_alerts",
                _check(True, "scope present"),
                True,
                "scope present",
                id="code-scanning-200",
            ),
            pytest.param(
                "code_scanning_alerts",
                _check(False, "scope missing or Advanced Security not enabled"),
                False,
                "scope missing or Advanced Security not enabled",
                id="code-scanning-403",
            ),
            pytest.param(
                "code_scanning_alerts",
                _check(False, "scope missing or not configured"),
                None,
                "scope missing or not configured",
                id="code-scanning-404",
            ),
            pytest.param(
                "secret_scanning",
                _check(False, "scope missing or not configured"),
                False,
                "scope missing or not configured",
                id="404-demotion-is-code-scanning-only",
            ),
            pytest.param(
                "code_scanning_alerts",
                _check(None, "not accessible", error="network error: boom"),
                None,
                "not accessible (network error: boom)",
                id="code-scanning-error",
            ),
            pytest.param(
                "dependabot_alerts",
                _check(None, "not checked", error="repository not accessible"),
                None,
                "not accessible (repository not accessible)",
                id="repo-unresolvable",
            ),
            pytest.param(
                "code_scanning_alerts",
                _check(False, "something reworded"),
                False,
                "something reworded",
                id="code-scanning-unrecognised",
            ),
        ],
    )
    def test_mapping(
        self,
        key: str,
        row: CheckResult,
        expected_ok: bool | None,
        expected_value: str,
    ) -> None:
        result = _map_security_row(key, row)

        assert result["ok"] is expected_ok
        assert result["value"] == expected_value
        assert result["severity"] == "warning"

    def test_input_row_not_mutated(self) -> None:
        row = _check(None, "not checked", error="repository not accessible")

        _map_security_row("dependabot_alerts", row)

        assert row["value"] == "not checked"


class TestCombineCodeql:
    """``_combine_codeql`` merges the default-setup probe with the workflow scan."""

    @pytest.mark.parametrize(
        ("default_setup", "workflow_file", "expected_ok", "expected_value"),
        [
            pytest.param(
                _check(True, "python"),
                "codeql.yml",
                True,
                "default setup (python)",
                id="default-setup-with-workflow",
            ),
            pytest.param(
                _check(False, "not configured"),
                "codeql.yml",
                True,
                "found in codeql.yml",
                id="no-default-setup-with-workflow",
            ),
            pytest.param(
                _check(False, "not configured"),
                None,
                False,
                "no default setup and no CodeQL analyze workflow",
                id="neither",
            ),
            pytest.param(
                _check(None, "not accessible", error="HTTP 403"),
                "codeql.yml",
                True,
                "found in codeql.yml",
                id="probe-unknown-with-workflow",
            ),
            pytest.param(
                _check(None, "not accessible", error="HTTP 403"),
                None,
                None,
                "not accessible (HTTP 403)",
                id="probe-unknown-no-workflow",
            ),
            pytest.param(
                _check(None, "not checked", error="repository not accessible"),
                None,
                None,
                "not accessible (repository not accessible)",
                id="repo-unresolvable",
            ),
        ],
    )
    def test_combine(
        self,
        default_setup: CheckResult,
        workflow_file: str | None,
        expected_ok: bool | None,
        expected_value: str,
    ) -> None:
        result = _combine_codeql(default_setup, workflow_file)

        assert result["ok"] is expected_ok
        assert result["value"] == expected_value
        assert result["severity"] == "warning"

    def test_err_row_has_no_error_key(self) -> None:
        result = _combine_codeql(
            _check(False, "not configured", error="stale detail"), None
        )

        assert result["ok"] is False
        assert "error" not in result


class TestGithubSecurityRows:
    """``github_security_rows`` assembles local and API rows in display order."""

    def test_key_order(self, tmp_path: Path) -> None:
        api = {
            key: _check(True, "enabled")
            for key in (
                "dependabot_alerts",
                "dependabot_security_updates",
                "secret_scanning",
                "secret_scanning_push_protection",
                "code_scanning_alerts",
                "codeql_default_setup",
            )
        }
        with patch(f"{_SECURITY_ROWS}.verify_github_security", return_value=api):
            result = github_security_rows(tmp_path)

        assert list(result) == [
            "dependabot_config",
            "dependabot_alerts",
            "dependabot_security_updates",
            "secret_scanning",
            "secret_scanning_push_protection",
            "codeql",
            "code_scanning_alerts",
        ]
        assert all(row["severity"] == "warning" for row in result.values())


def _render(project_dir: Path, repo: MagicMock | None) -> str:
    """Render GITHUB SECURITY through the real probe; return the text."""
    with patch(f"{_PROBES}.BaseGitHubManager") as mock_cls:
        if repo is None:
            mock_cls.side_effect = ValueError("no token")
        else:
            mock_cls.return_value._get_repository.return_value = repo
        rows = github_security_rows(project_dir)
    return "\n".join(render_rows(format_github_security_section(rows, STATUS_SYMBOLS)))


def _line(output: str, label: str) -> str:
    """Return the single output line whose label column is ``label``."""
    rows = [
        line for line in output.splitlines() if line.lstrip().startswith(f"{label} ")
    ]
    assert len(rows) == 1, f"expected one {label!r} row, got {rows}"
    return rows[0]


def _make_repo(
    code_scanning_effect: BaseException | None = None,
    default_setup: dict[str, Any] | None = None,
    default_setup_effect: BaseException | None = None,
) -> MagicMock:
    """Return a mock repository whose ``requestJsonAndCheck`` dispatches by URL.

    The default-setup endpoint raises ``default_setup_effect`` or returns
    ``default_setup`` (default ``{"state": "not-configured"}``); any other URL
    raises ``code_scanning_effect`` or returns an empty list.
    """
    setup_body = {"state": "not-configured"} if default_setup is None else default_setup

    def _request(_verb: str, url: str, **_kwargs: Any) -> tuple[dict[str, Any], Any]:
        if url.endswith("/code-scanning/default-setup"):
            if default_setup_effect is not None:
                raise default_setup_effect
            return {}, setup_body
        if code_scanning_effect is not None:
            raise code_scanning_effect
        return {}, []

    repo = MagicMock()
    repo.url = "https://api.github.com/repos/o/r"
    repo.requester.requestJson.return_value = (204, {}, None)
    repo.security_and_analysis = None
    repo.requester.requestJsonAndCheck.side_effect = _request
    return repo


class TestRealProbeCodeScanning:
    """The code-scanning row for each probe outcome."""

    @pytest.mark.parametrize(
        ("side_effect", "marker", "value"),
        [
            pytest.param(None, "[OK]", "scope present", id="200"),
            pytest.param(
                GithubException(403, {"message": "x"}, None),
                "[WARN]",
                "scope missing or Advanced Security not enabled",
                id="403",
            ),
            pytest.param(
                GithubException(404, {"message": "x"}, None),
                "[WARN]",
                "scope missing or not configured",
                id="404",
            ),
            pytest.param(
                ConnectionError("boom"),
                "[WARN]",
                "not accessible (network error: boom)",
                id="error",
            ),
        ],
    )
    def test_code_scanning_row(
        self,
        side_effect: BaseException | None,
        marker: str,
        value: str,
        tmp_path: Path,
    ) -> None:
        """The probe's result maps to the expected marker and value."""
        output = _render(tmp_path, _make_repo(code_scanning_effect=side_effect))

        line = _line(output, "Code scanning alerts")
        assert marker in line
        assert value in line


@pytest.mark.parametrize(
    "effect",
    [
        None,
        GithubException(403, {"message": "x"}, None),
        GithubException(404, {"message": "x"}, None),
        ConnectionError("boom"),
        "no-token",
    ],
    ids=["200", "403", "404", "error", "no-token"],
)
def test_security_section_never_err(
    effect: BaseException | str | None, tmp_path: Path
) -> None:
    """GITHUB SECURITY rows are all warning severity, so none renders [ERR]."""
    repo: MagicMock | None = None
    if effect != "no-token":
        assert not isinstance(effect, str)
        repo = _make_repo(code_scanning_effect=effect)

    assert "[ERR]" not in _render(tmp_path, repo)


class TestRealProbeCodeql:
    """The combined CodeQL row through the real default-setup probe."""

    def test_default_setup_configured(self, tmp_path: Path) -> None:
        repo = _make_repo(
            default_setup={"state": "configured", "languages": ["python"]}
        )

        line = _line(_render(tmp_path, repo), "CodeQL")

        assert "[OK]" in line
        assert "default setup (python)" in line

    def test_upload_sarif_only_is_warn(self, tmp_path: Path) -> None:
        _write_workflow(
            tmp_path,
            "scorecard.yml",
            _step_workflow("github/codeql-action/upload-sarif@v4"),
        )

        line = _line(_render(tmp_path, _make_repo()), "CodeQL")

        assert "[WARN]" in line
        assert "no default setup and no CodeQL analyze workflow" in line

    def test_analyze_workflow_when_probe_forbidden(self, tmp_path: Path) -> None:
        _write_workflow(
            tmp_path, "codeql.yml", _step_workflow("github/codeql-action/analyze@v3")
        )
        repo = _make_repo(
            default_setup_effect=GithubException(403, {"message": "x"}, None)
        )

        line = _line(_render(tmp_path, repo), "CodeQL")

        assert "[OK]" in line
        assert "found in codeql.yml" in line

    def test_no_workflow_when_probe_forbidden(self, tmp_path: Path) -> None:
        repo = _make_repo(
            default_setup_effect=GithubException(403, {"message": "x"}, None)
        )

        line = _line(_render(tmp_path, repo), "CodeQL")

        assert "[WARN]" in line
        assert "not accessible (HTTP 403)" in line


class TestRealProbeRepoUnresolvable:
    """All API-backed rows when the repository cannot be resolved."""

    def test_all_api_rows_not_accessible(self, tmp_path: Path) -> None:
        """Every API-backed row, CodeQL included, renders as not accessible."""
        output = _render(tmp_path, None)

        for label in (
            "Dependabot alerts",
            "Dependabot security",
            "Secret scanning",
            "Secret push protection",
            "CodeQL",
            "Code scanning alerts",
        ):
            line = _line(output, label)
            assert "[WARN]" in line
            assert "not accessible (repository not accessible)" in line
