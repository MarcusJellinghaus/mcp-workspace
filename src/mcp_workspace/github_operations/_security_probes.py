"""Read-only GitHub repository security-settings probes.

Companion to ``_permission_probes.py``, reusing the tri-state ``CheckResult``
convention from mcp-workspace#301: ``ok=True|False|None``, where ``None``
means "cannot verify", never "off". Unlike ``_permission_probes.py``, these
checks take their tri-state directly from the GitHub API responses, so this
module carries no host-aware URL/hint machinery.
"""

import logging
from pathlib import Path
from typing import Any

from github import Consts
from github.GithubException import GithubException
from github.Repository import Repository

from mcp_workspace.github_operations._diagnostics import format_rate_limit_error
from mcp_workspace.github_operations._types import CheckResult
from mcp_workspace.github_operations.base_manager import BaseGitHubManager

logger = logging.getLogger(__name__)

_SECURITY_KEYS: tuple[str, ...] = (
    "dependabot_alerts",
    "dependabot_security_updates",
    "secret_scanning",
    "secret_scanning_push_protection",
    "code_scanning_alerts",
    "codeql_default_setup",
)


def _classify_vulnerability_alerts(status: int) -> CheckResult:
    """Classify the raw HTTP status of the Dependabot alerts endpoint.

    Returns:
        CheckResult with ok=True for 204 (enabled), ok=False for 404
        (verified disabled), or ok=None for any other status.
    """
    if status == 204:
        return CheckResult(ok=True, value="enabled", severity="warning")
    if status == 404:
        return CheckResult(ok=False, value="disabled", severity="warning")
    return CheckResult(
        ok=None,
        value="not accessible",
        severity="warning",
        error=f"HTTP {status}",
    )


def _classify_code_scanning_alerts(status: int) -> CheckResult:
    """Classify the HTTP status of the code-scanning alerts endpoint.

    Returns:
        CheckResult with ok=True for 200 (scope present), ok=False for 403 or
        404 (scope missing, or the feature is off), or ok=None for any other
        status.
    """
    if status == 200:
        return CheckResult(ok=True, value="scope present", severity="warning")
    if status == 403:
        return CheckResult(
            ok=False,
            value="scope missing or Advanced Security not enabled",
            severity="warning",
        )
    if status == 404:
        return CheckResult(
            ok=False, value="scope missing or not configured", severity="warning"
        )
    return CheckResult(
        ok=None,
        value="not accessible",
        severity="warning",
        error=f"HTTP {status}",
    )


def _classify_security_feature(feature: Any, display_name: str) -> CheckResult:
    """Classify a ``SecurityAndAnalysisFeature`` sub-field.

    Returns:
        CheckResult with ok=None when the feature is absent (container or
        sub-field), ok=True when its status is "enabled", else ok=False.
    """
    if feature is None:
        return CheckResult(
            ok=None,
            value="not accessible",
            severity="warning",
            error=f"{display_name}: requires Administration: Read",
        )
    if feature.status == "enabled":
        return CheckResult(ok=True, value="enabled", severity="warning")
    return CheckResult(ok=False, value="disabled", severity="warning")


def _probe_dependabot_alerts(repo: Repository) -> CheckResult:
    """Probe Dependabot alerts via a direct ``requestJson`` call.

    Bypasses ``Repository.get_vulnerability_alert()``, which collapses every
    non-204 status into a bare ``False``, and instead classifies the raw
    HTTP status returned by the same endpoint it calls internally.

    Returns:
        CheckResult from classifying the HTTP status, or ok=None with a
        network-error message when the request itself fails.
    """
    try:
        status, _, _ = repo.requester.requestJson(
            "GET",
            f"{repo.url}/vulnerability-alerts",
            headers={"Accept": Consts.vulnerabilityAlertsPreview},
        )
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        return CheckResult(
            ok=None,
            value="not accessible",
            severity="warning",
            error=f"network error: {exc}",
        )
    return _classify_vulnerability_alerts(status)


def _probe_default_setup(repo: Repository) -> CheckResult:
    """Probe CodeQL default setup via GET ``{repo.url}/code-scanning/default-setup``.

    ``requestJsonAndCheck`` raises for statuses >= 400 but does not return
    the status, so a non-200 status below 400 is caught by the body-shape
    check and reported as ``unexpected response``.

    Returns:
        CheckResult with ok=True and the configured languages joined by
        ", " (or "no languages") when default setup is configured, ok=False
        when it is not configured, or ok=None with an error for a rate
        limit, an HTTP error status, a network error or an unexpected body.
    """
    error: str
    try:
        _, data = repo.requester.requestJsonAndCheck(
            "GET", f"{repo.url}/code-scanning/default-setup"
        )
        state = data.get("state") if isinstance(data, dict) else None
        if state == "not-configured":
            return CheckResult(ok=False, value="not configured", severity="warning")
        languages = data.get("languages") if state == "configured" else None
        if isinstance(languages, list) and all(isinstance(x, str) for x in languages):
            return CheckResult(
                ok=True,
                value=", ".join(languages) or "no languages",
                severity="warning",
            )
        error = "unexpected response"
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        rate_limit_msg = format_rate_limit_error(exc)
        if rate_limit_msg is not None:
            error = rate_limit_msg
        elif isinstance(exc, GithubException):
            error = f"HTTP {exc.status}"
        else:
            error = f"network error: {exc}"
    return CheckResult(ok=None, value="not accessible", severity="warning", error=error)


def verify_github_security(project_dir: Path) -> dict[str, CheckResult]:
    """Probe the read-only GitHub repository security settings.

    Resolves its own repository independently of ``verify_github()`` (a
    second auth round-trip), then probes each security setting.

    Returns:
        dict[str, CheckResult] with exactly the keys in ``_SECURITY_KEYS``
        order. If the repository cannot be resolved, each entry is
        ok=None, value="not checked", error="repository not accessible".
    """
    try:
        manager = BaseGitHubManager(project_dir=project_dir)
        repo = manager._get_repository()  # pylint: disable=protected-access
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.debug("verify_github_security manager/repo resolution failed: %s", exc)
        repo = None

    if repo is None:
        return {
            key: CheckResult(
                ok=None,
                value="not checked",
                severity="warning",
                error="repository not accessible",
            )
            for key in _SECURITY_KEYS
        }

    security_and_analysis = repo.security_and_analysis

    code_scanning: CheckResult
    try:
        repo.requester.requestJsonAndCheck(
            "GET",
            f"{repo.url}/code-scanning/alerts",
            parameters={"per_page": 1},
        )
        code_scanning = _classify_code_scanning_alerts(200)
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # Rate limits are 403s too; check them first so they don't read as
        # "scope missing".
        rate_limit_msg = format_rate_limit_error(exc)
        if rate_limit_msg is not None:
            code_scanning = CheckResult(
                ok=None,
                value="not accessible",
                severity="warning",
                error=rate_limit_msg,
            )
        elif isinstance(exc, GithubException):
            code_scanning = _classify_code_scanning_alerts(exc.status)
        else:
            code_scanning = CheckResult(
                ok=None,
                value="not accessible",
                severity="warning",
                error=f"network error: {exc}",
            )

    return {
        "dependabot_alerts": _probe_dependabot_alerts(repo),
        "dependabot_security_updates": _classify_security_feature(
            (
                None
                if security_and_analysis is None
                else security_and_analysis.dependabot_security_updates
            ),
            "Dependabot security updates",
        ),
        "secret_scanning": _classify_security_feature(
            (
                None
                if security_and_analysis is None
                else security_and_analysis.secret_scanning
            ),
            "Secret scanning",
        ),
        "secret_scanning_push_protection": _classify_security_feature(
            (
                None
                if security_and_analysis is None
                else security_and_analysis.secret_scanning_push_protection
            ),
            "Secret scanning push protection",
        ),
        "code_scanning_alerts": code_scanning,
        "codeql_default_setup": _probe_default_setup(repo),
    }
