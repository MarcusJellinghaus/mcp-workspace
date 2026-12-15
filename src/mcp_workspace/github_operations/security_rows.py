"""Rows of the GITHUB SECURITY section of ``verify``.

Combines two local YAML checks (Dependabot config, CodeQL workflow scan) with
the API-backed results of ``verify_github_security``. The CodeQL row combines
the default-setup probe with the workflow scan. The only module in
``mcp_workspace`` allowed to import ``yaml`` (see .importlinter).
"""

from pathlib import Path
from typing import Any

import yaml

from mcp_workspace.github_operations._security_probes import verify_github_security
from mcp_workspace.github_operations._types import CheckResult

# Steps that run a CodeQL analysis. ``upload-sarif`` (e.g. Scorecard) and
# ``autobuild`` alone are not one.
_CODEQL_ANALYSIS_ACTIONS = frozenset(
    {"github/codeql-action/init", "github/codeql-action/analyze"}
)


def _schedule_interval(entry: dict[str, Any]) -> Any:
    """Return a dependabot entry's ``schedule.interval``, or ``"?"`` if absent."""
    schedule = entry.get("schedule")
    if isinstance(schedule, dict):
        return schedule.get("interval", "?")
    return "?"


def _workflow_uses_codeql(path: Path) -> bool:
    """Return True if any job step uses github/codeql-action/init or /analyze.

    Unreadable, unparseable, or oddly shaped files count as False.
    """
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return False
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, dict):
        return False
    for job in jobs.values():
        steps = job.get("steps") if isinstance(job, dict) else None
        if not isinstance(steps, list):
            continue
        for step in steps:
            uses = step.get("uses") if isinstance(step, dict) else None
            if (
                isinstance(uses, str)
                and uses.split("@", 1)[0] in _CODEQL_ANALYSIS_ACTIONS
            ):
                return True
    return False


def _check_dependabot_config(project_dir: Path) -> CheckResult:
    """Check .github/dependabot.yml (or .yaml) for configured ecosystems and schedules.

    Args:
        project_dir: Path to the project directory.

    Returns:
        ``CheckResult`` with ``ok=True`` when at least one ecosystem is
        configured, ``ok=False`` otherwise (missing file, invalid YAML, or no
        ecosystems). Always uses warning severity — this section is
        exit-neutral regardless of what any row reports.
    """
    path = next(
        (
            p
            for p in (
                project_dir / ".github" / "dependabot.yml",
                project_dir / ".github" / "dependabot.yaml",
            )
            if p.exists()
        ),
        None,
    )
    if path is None:
        return CheckResult(ok=False, value="not present", severity="warning")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return CheckResult(ok=False, value=f"invalid YAML ({exc})", severity="warning")
    except (OSError, UnicodeDecodeError):
        return CheckResult(ok=False, value="unreadable", severity="warning")
    updates = data.get("updates") if isinstance(data, dict) else None
    if not isinstance(updates, list) or not updates:
        return CheckResult(
            ok=False, value="no ecosystems configured", severity="warning"
        )
    pairs = [
        (
            entry.get("package-ecosystem", "?"),
            _schedule_interval(entry),
        )
        for entry in updates
        if isinstance(entry, dict)
    ]
    if not pairs:
        return CheckResult(
            ok=False, value="no ecosystems configured", severity="warning"
        )
    intervals = {interval for _, interval in pairs}
    if len(intervals) == 1:
        ecosystems = ", ".join(eco for eco, _ in pairs)
        value = f".github/{path.name} ({ecosystems}: {intervals.pop()})"
    else:
        parts = ", ".join(f"{eco}: {interval}" for eco, interval in pairs)
        value = f".github/{path.name} ({parts})"
    return CheckResult(ok=True, value=value, severity="warning")


def _find_codeql_workflow(project_dir: Path) -> str | None:
    """Scan .github/workflows/*.yml|*.yaml for a step running a CodeQL analysis.

    Args:
        project_dir: Path to the project directory.

    Returns:
        The first filename, in sorted order, with a step whose ``uses:`` is
        ``github/codeql-action/init`` or ``github/codeql-action/analyze``
        (any ``@ref``), or ``None``. Detection is content-based, not
        filename-based.
    """
    workflows_dir = project_dir / ".github" / "workflows"
    if workflows_dir.is_dir():
        filenames = sorted(
            p.name for p in workflows_dir.iterdir() if p.suffix in (".yml", ".yaml")
        )
        for filename in filenames:
            if _workflow_uses_codeql(workflows_dir / filename):
                return filename
    return None


# Known false positive, accepted: the mcp-workspace probe returns normally on a
# 3xx redirect, so it is reported like a 200 ("scope present").
def _map_security_row(key: str, row: CheckResult) -> CheckResult:
    """Map one probe result to its GITHUB SECURITY row (pass-through + 3 rules).

    Rules: an ``ok=None`` ``"not checked"`` value reads ``"not accessible"``;
    the code scanning 404 (``"scope missing or not configured"``) is demoted
    from ``ok=False`` to ``ok=None``; an ``ok=None`` row with an ``error``
    gets it appended to the value. Anything else passes through unchanged.

    Args:
        key: Probe result key (e.g. ``"code_scanning_alerts"``).
        row: The probe's result for ``key``.

    Returns:
        A copy of ``row`` with the rules applied.
    """
    entry = row.copy()
    if entry["ok"] is None and entry["value"] == "not checked":
        entry["value"] = "not accessible"
    if (
        key == "code_scanning_alerts"
        and entry["ok"] is False
        and entry["value"] == "scope missing or not configured"
    ):
        entry["ok"] = None
    if entry["ok"] is None and entry.get("error"):
        entry["value"] = f"{entry['value']} ({entry['error']})"
    return entry


def _combine_codeql(
    default_setup: CheckResult, workflow_file: str | None
) -> CheckResult:
    """Combine the CodeQL default-setup probe with the workflow scan into one row.

    Either source being positive is enough for ``[OK]``. ``[WARN]`` (failed)
    needs the probe to confirm default setup is off and no workflow to match.
    A probe that could not tell (``ok=None``) with no workflow reads as not
    accessible.

    Args:
        default_setup: The ``codeql_default_setup`` probe result.
        workflow_file: Filename returned by ``_find_codeql_workflow``, or ``None``.

    Returns:
        The ``codeql`` row, always ``severity="warning"``.
    """
    if default_setup["ok"] is True:
        return CheckResult(
            ok=True,
            value=f"default setup ({default_setup['value']})",
            severity="warning",
        )
    if workflow_file is not None:
        return CheckResult(
            ok=True, value=f"found in {workflow_file}", severity="warning"
        )
    if default_setup["ok"] is False:
        return CheckResult(
            ok=False,
            value="no default setup and no CodeQL analyze workflow",
            severity="warning",
        )
    # The formatter does not append ``error`` to ok=None rows, so the reason
    # must end up in ``value``; _map_security_row does that.
    return _map_security_row("codeql_default_setup", default_setup)


def github_security_rows(project_dir: Path) -> dict[str, CheckResult]:
    """Build the seven GITHUB SECURITY rows in display order.

    Five probe keys of ``verify_github_security`` map straight to rows
    through ``_map_security_row``; ``codeql_default_setup`` feeds the
    combined ``codeql`` row together with the workflow scan. The
    ``dependabot_config`` row reads ``.github/`` locally. All rows use
    warning severity, so the section is exit-neutral.

    Args:
        project_dir: Path to the project directory.

    Returns:
        Dict keyed ``dependabot_config``, ``dependabot_alerts``,
        ``dependabot_security_updates``, ``secret_scanning``,
        ``secret_scanning_push_protection``, ``codeql``,
        ``code_scanning_alerts``, in that order.
    """
    api = verify_github_security(project_dir)
    return {
        "dependabot_config": _check_dependabot_config(project_dir),
        "dependabot_alerts": _map_security_row(
            "dependabot_alerts", api["dependabot_alerts"]
        ),
        "dependabot_security_updates": _map_security_row(
            "dependabot_security_updates", api["dependabot_security_updates"]
        ),
        "secret_scanning": _map_security_row("secret_scanning", api["secret_scanning"]),
        "secret_scanning_push_protection": _map_security_row(
            "secret_scanning_push_protection",
            api["secret_scanning_push_protection"],
        ),
        "codeql": _combine_codeql(
            api["codeql_default_setup"], _find_codeql_workflow(project_dir)
        ),
        "code_scanning_alerts": _map_security_row(
            "code_scanning_alerts", api["code_scanning_alerts"]
        ),
    }
