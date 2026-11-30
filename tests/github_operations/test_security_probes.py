"""Tests for _security_probes: classifiers, probes and verify_github_security."""

from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from github import Consts
from github.GithubException import GithubException

from mcp_workspace.github_operations._security_probes import (
    _SECURITY_KEYS,
    _classify_security_feature,
    _classify_vulnerability_alerts,
    _probe_default_setup,
    _probe_dependabot_alerts,
    verify_github_security,
)
from tests.github_operations.conftest import make_retry_error

MODULE = "mcp_workspace.github_operations._security_probes"


class TestClassifyVulnerabilityAlerts:
    """Tests for _classify_vulnerability_alerts."""

    def test_204_is_enabled(self) -> None:
        result = _classify_vulnerability_alerts(204)
        assert result["ok"] is True
        assert result["value"] == "enabled"

    def test_404_is_disabled(self) -> None:
        result = _classify_vulnerability_alerts(404)
        assert result["ok"] is False
        assert result["value"] == "disabled"

    @pytest.mark.parametrize("status", [401, 403, 500])
    def test_other_status_not_accessible(self, status: int) -> None:
        result = _classify_vulnerability_alerts(status)
        assert result["ok"] is None
        assert result["value"] == "not accessible"
        assert f"HTTP {status}" in result["error"]


class TestClassifySecurityFeature:
    """Tests for _classify_security_feature."""

    def test_none_feature_not_accessible(self) -> None:
        result = _classify_security_feature(None, "Dependabot security updates")
        assert result["ok"] is None
        assert result["value"] == "not accessible"
        assert "Dependabot security updates" in result["error"]

    def test_enabled_feature(self) -> None:
        feature = Mock(status="enabled")
        result = _classify_security_feature(feature, "Secret scanning")
        assert result["ok"] is True
        assert result["value"] == "enabled"
        assert "error" not in result

    def test_disabled_feature(self) -> None:
        feature = Mock(status="disabled")
        result = _classify_security_feature(feature, "Secret scanning")
        assert result["ok"] is False
        assert result["value"] == "disabled"


def test_security_keys_order() -> None:
    assert _SECURITY_KEYS == (
        "dependabot_alerts",
        "dependabot_security_updates",
        "secret_scanning",
        "secret_scanning_push_protection",
        "code_scanning_alerts",
        "codeql_default_setup",
    )


class TestProbeDependabotAlerts:
    """Tests for _probe_dependabot_alerts."""

    def _make_repo(self) -> Mock:
        repo = Mock()
        repo.url = "https://api.github.com/repos/owner/repo"
        return repo

    def test_204_is_enabled(self) -> None:
        repo = self._make_repo()
        repo.requester.requestJson.return_value = (204, {}, "")
        result = _probe_dependabot_alerts(repo)
        assert result["ok"] is True
        assert result["value"] == "enabled"

    def test_404_is_disabled(self) -> None:
        repo = self._make_repo()
        repo.requester.requestJson.return_value = (404, {}, "")
        result = _probe_dependabot_alerts(repo)
        assert result["ok"] is False
        assert result["value"] == "disabled"

    def test_403_not_accessible(self) -> None:
        repo = self._make_repo()
        repo.requester.requestJson.return_value = (403, {}, "")
        result = _probe_dependabot_alerts(repo)
        assert result["ok"] is None
        assert result["value"] == "not accessible"
        assert "403" in result["error"]

    def test_network_error_not_accessible(self) -> None:
        repo = self._make_repo()
        repo.requester.requestJson.side_effect = ConnectionError("boom")
        result = _probe_dependabot_alerts(repo)
        assert result["ok"] is None
        assert result["value"] == "not accessible"
        assert "boom" in result["error"]

    def test_calls_requestJson_directly_not_get_vulnerability_alert(self) -> None:
        repo = self._make_repo()
        repo.requester.requestJson.return_value = (204, {}, "")
        _probe_dependabot_alerts(repo)
        args, kwargs = repo.requester.requestJson.call_args
        assert args[0] == "GET"
        assert kwargs["headers"]["Accept"] == Consts.vulnerabilityAlertsPreview
        repo.get_vulnerability_alert.assert_not_called()


class TestVerifyGithubSecurity:
    """Tests for verify_github_security."""

    def _make_repo(
        self,
        *,
        security_and_analysis: Any,
        dependabot_status: int,
        default_setup: Any = None,
    ) -> Mock:
        if default_setup is None:
            default_setup = {"state": "configured", "languages": ["python"]}
        repo = Mock()
        repo.url = "https://api.github.com/repos/owner/repo"
        repo.security_and_analysis = security_and_analysis
        repo.requester.requestJson.return_value = (dependabot_status, {}, "")

        def respond(_verb: str, url: str, **_kwargs: Any) -> tuple[dict[str, Any], Any]:
            if url.endswith("/code-scanning/default-setup"):
                return ({}, default_setup)
            return ({}, [])

        repo.requester.requestJsonAndCheck.side_effect = respond
        return repo

    @staticmethod
    def _call_for(repo: Mock, suffix: str) -> Any:
        """Return the single requestJsonAndCheck call whose URL ends with suffix."""
        calls = [
            c
            for c in repo.requester.requestJsonAndCheck.call_args_list
            if c.args[1].endswith(suffix)
        ]
        assert len(calls) == 1
        return calls[0]

    def test_repo_not_accessible(self, tmp_path: Path) -> None:
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_manager = Mock()
            mock_manager._get_repository.return_value = None
            mock_mgr_cls.return_value = mock_manager
            result = verify_github_security(tmp_path)

        assert tuple(result.keys()) == _SECURITY_KEYS
        for key in _SECURITY_KEYS:
            check = result[key]
            assert check["ok"] is None
            assert check["value"] == "not checked"
            assert check["error"] == "repository not accessible"

    def test_manager_construction_raises(self, tmp_path: Path) -> None:
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_mgr_cls.side_effect = ValueError("no token")
            result = verify_github_security(tmp_path)

        assert tuple(result.keys()) == _SECURITY_KEYS
        for key in _SECURITY_KEYS:
            check = result[key]
            assert check["ok"] is None
            assert check["value"] == "not checked"
            assert check["error"] == "repository not accessible"

    def test_security_and_analysis_none(self, tmp_path: Path) -> None:
        repo = self._make_repo(security_and_analysis=None, dependabot_status=204)
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_manager = Mock()
            mock_manager._get_repository.return_value = repo
            mock_mgr_cls.return_value = mock_manager
            result = verify_github_security(tmp_path)

        assert result["dependabot_alerts"]["ok"] is True
        for key in (
            "dependabot_security_updates",
            "secret_scanning",
            "secret_scanning_push_protection",
        ):
            assert result[key]["ok"] is None
            assert result[key]["value"] == "not accessible"

    def test_all_enabled(self, tmp_path: Path) -> None:
        security_and_analysis = Mock(
            dependabot_security_updates=Mock(status="enabled"),
            secret_scanning=Mock(status="enabled"),
            secret_scanning_push_protection=Mock(status="enabled"),
        )
        repo = self._make_repo(
            security_and_analysis=security_and_analysis, dependabot_status=204
        )
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_manager = Mock()
            mock_manager._get_repository.return_value = repo
            mock_mgr_cls.return_value = mock_manager
            result = verify_github_security(tmp_path)

        for key in _SECURITY_KEYS:
            assert result[key]["ok"] is True
        assert tuple(result.keys()) == _SECURITY_KEYS

    def test_mixed_results_classified_independently(self, tmp_path: Path) -> None:
        security_and_analysis = Mock(
            dependabot_security_updates=Mock(status="disabled"),
            secret_scanning=Mock(status="enabled"),
            secret_scanning_push_protection=Mock(status="enabled"),
        )
        repo = self._make_repo(
            security_and_analysis=security_and_analysis, dependabot_status=404
        )
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_manager = Mock()
            mock_manager._get_repository.return_value = repo
            mock_mgr_cls.return_value = mock_manager
            result = verify_github_security(tmp_path)

        assert result["dependabot_alerts"]["ok"] is False
        assert result["dependabot_security_updates"]["ok"] is False
        assert result["secret_scanning"]["ok"] is True
        assert result["secret_scanning_push_protection"]["ok"] is True

    @pytest.mark.parametrize(
        ("side_effect", "ok", "value", "error_part"),
        [
            pytest.param(None, True, "scope present", None, id="200"),
            pytest.param(
                GithubException(403, {"message": "Forbidden"}, {}),
                False,
                "scope missing or Advanced Security not enabled",
                None,
                id="403_scope",
            ),
            pytest.param(
                GithubException(403, {"message": "x"}, {"X-RateLimit-Remaining": "0"}),
                None,
                "not accessible",
                "rate limit",
                id="403_rate_limit",
            ),
            pytest.param(
                make_retry_error(403),
                None,
                "not accessible",
                "rate limit",
                id="retry_error",
            ),
            pytest.param(
                GithubException(404, {"message": "Not Found"}, {}),
                False,
                "scope missing or not configured",
                None,
                id="404",
            ),
            pytest.param(
                GithubException(500, {"message": "x"}, {}),
                None,
                "not accessible",
                "HTTP 500",
                id="other_status",
            ),
            pytest.param(
                ConnectionError("boom"),
                None,
                "not accessible",
                "network error: boom",
                id="network",
            ),
        ],
    )
    def test_code_scanning_alerts_probe(
        self,
        tmp_path: Path,
        side_effect: BaseException | None,
        ok: bool | None,
        value: str,
        error_part: str | None,
    ) -> None:
        repo = self._make_repo(security_and_analysis=None, dependabot_status=204)
        if side_effect is not None:
            repo.requester.requestJsonAndCheck.side_effect = side_effect
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_manager = Mock()
            mock_manager._get_repository.return_value = repo
            mock_mgr_cls.return_value = mock_manager
            result = verify_github_security(tmp_path)

        check = result["code_scanning_alerts"]
        assert check["ok"] is ok
        assert check["value"] == value
        if error_part is None:
            assert "error" not in check
        else:
            assert error_part in check["error"]

    def test_code_scanning_alerts_request_shape(self, tmp_path: Path) -> None:
        repo = self._make_repo(security_and_analysis=None, dependabot_status=204)
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_manager = Mock()
            mock_manager._get_repository.return_value = repo
            mock_mgr_cls.return_value = mock_manager
            verify_github_security(tmp_path)

        args, kwargs = self._call_for(repo, "/code-scanning/alerts")
        assert args[0] == "GET"
        assert kwargs["parameters"] == {"per_page": 1}

    def test_default_setup_request_shape(self, tmp_path: Path) -> None:
        repo = self._make_repo(security_and_analysis=None, dependabot_status=204)
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_manager = Mock()
            mock_manager._get_repository.return_value = repo
            mock_mgr_cls.return_value = mock_manager
            verify_github_security(tmp_path)

        args, _ = self._call_for(repo, "/code-scanning/default-setup")
        assert args[0] == "GET"
        assert args[1] == f"{repo.url}/code-scanning/default-setup"

    def test_default_setup_entry_from_probe(self, tmp_path: Path) -> None:
        repo = self._make_repo(
            security_and_analysis=None,
            dependabot_status=204,
            default_setup={"state": "not-configured"},
        )
        with patch(f"{MODULE}.BaseGitHubManager") as mock_mgr_cls:
            mock_manager = Mock()
            mock_manager._get_repository.return_value = repo
            mock_mgr_cls.return_value = mock_manager
            result = verify_github_security(tmp_path)

        assert result["codeql_default_setup"]["ok"] is False
        assert result["codeql_default_setup"]["value"] == "not configured"


class TestProbeDefaultSetup:
    """Tests for _probe_default_setup: body shapes and failure classification."""

    @pytest.mark.parametrize(
        ("body", "side_effect", "ok", "value", "error_part"),
        [
            pytest.param(
                {"state": "configured", "languages": ["python", "actions"]},
                None,
                True,
                "python, actions",
                None,
                id="configured",
            ),
            pytest.param(
                {"state": "configured", "languages": []},
                None,
                True,
                "no languages",
                None,
                id="configured_no_languages",
            ),
            pytest.param(
                {"state": "not-configured"},
                None,
                False,
                "not configured",
                None,
                id="not_configured",
            ),
            pytest.param(
                None,
                GithubException(403, {"message": "Forbidden"}, {}),
                None,
                "not accessible",
                "HTTP 403",
                id="403",
            ),
            pytest.param(
                None,
                GithubException(404, {"message": "Not Found"}, {}),
                None,
                "not accessible",
                "HTTP 404",
                id="404",
            ),
            pytest.param(
                None,
                GithubException(503, {"message": "x"}, {}),
                None,
                "not accessible",
                "HTTP 503",
                id="503",
            ),
            pytest.param(
                None,
                make_retry_error(503),
                None,
                "not accessible",
                "network error",
                id="retry_error_5xx",
            ),
            pytest.param(
                None,
                GithubException(403, {"message": "x"}, {"X-RateLimit-Remaining": "0"}),
                None,
                "not accessible",
                "rate limit",
                id="rate_limit",
            ),
            pytest.param(
                None,
                ConnectionError("boom"),
                None,
                "not accessible",
                "network error: boom",
                id="network",
            ),
            pytest.param(
                [], None, None, "not accessible", "unexpected response", id="list"
            ),
            pytest.param(
                None, None, None, "not accessible", "unexpected response", id="none"
            ),
            pytest.param(
                {}, None, None, "not accessible", "unexpected response", id="empty"
            ),
            pytest.param(
                {"state": "weird"},
                None,
                None,
                "not accessible",
                "unexpected response",
                id="unknown_state",
            ),
            pytest.param(
                {"state": "configured"},
                None,
                None,
                "not accessible",
                "unexpected response",
                id="missing_languages",
            ),
            pytest.param(
                {"state": "configured", "languages": "python"},
                None,
                None,
                "not accessible",
                "unexpected response",
                id="languages_not_list",
            ),
            pytest.param(
                {"state": "configured", "languages": ["python", 1]},
                None,
                None,
                "not accessible",
                "unexpected response",
                id="languages_not_str",
            ),
        ],
    )
    def test_probe(
        self,
        body: Any,
        side_effect: BaseException | None,
        ok: bool | None,
        value: str,
        error_part: str | None,
    ) -> None:
        repo = Mock()
        repo.url = "https://api.github.com/repos/owner/repo"
        if side_effect is not None:
            repo.requester.requestJsonAndCheck.side_effect = side_effect
        else:
            repo.requester.requestJsonAndCheck.return_value = ({}, body)

        result = _probe_default_setup(repo)

        assert result["ok"] is ok
        assert result["value"] == value
        assert result["severity"] == "warning"
        if error_part is None:
            assert "error" not in result
        else:
            assert error_part in result["error"]
