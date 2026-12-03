"""Look-back for tools/jenkins_watch.py --since: unresolved failures of the last N minutes.

Groups the listed Executor builds by repo and issue, keeps the builds that ran in
the window, and reports each issue whose newest build ended badly (a problem
status) or whose newest labelled log ended on a ``failure: true`` label.

Pure: it works on builds the caller already listed, downloads logs through an
injected callable, takes the time as an argument and prints nothing. The watcher
prints the returned lines through its say(). Never import jenkins_watch here:
that import would be circular.

Also holds the watcher's command-line and client-setup helpers.
"""

import re
import sys
from collections.abc import Callable, Mapping
from datetime import datetime, time, timedelta

# Sibling scripts in tools/; resolved at runtime via sys.path[0].
from jenkins_watch_labels import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    Labels,
    build_end,
    command_section,
    label_change,
    new_label,
    scan_log,
)
from jenkins_watch_output import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    positive_float,
)

from mcp_coder.utils.jenkins_operations import BuildInfo, JenkinsClient, JenkinsError
from mcp_coder.utils.jenkins_operations.client import get_jenkins_config
from mcp_coder.utils.user_config import load_config

# Executor display name: "<repo> - #<issue> - <step> - #<build>".
GROUP_NAME = re.compile(r"^(?P<repo>.+?) - #(?P<issue>\d+) - .+ - #\d+$")
# One listing; above 100 builds the client switches to the slow allBuilds query.
LOOK_BACK_LIMIT = 100
# A build that started this long before the window may still end inside it.
TRUNCATION_MARGIN = timedelta(hours=3)
# Builds that never ran say nothing about the issue.
NEVER_RAN = frozenset({"not_built", "unknown"})


def _window_start(since: float | time, utc_now: datetime) -> datetime:
    """Return when the window starts.

    Args:
        since: Minutes back, or a local clock time (its latest past occurrence)
        utc_now: Current time, timezone-aware

    Returns:
        Timezone-aware start of the window
    """
    if isinstance(since, time):
        local = utc_now.astimezone()
        start = local.replace(
            hour=since.hour, minute=since.minute, second=since.second, microsecond=0
        )
        return start - timedelta(days=1) if start > local else start
    return utc_now - timedelta(minutes=since)


def _in_window(build: BuildInfo, start: datetime) -> bool:
    """Return whether a build ran in the window: still running, or ended at or after start.

    Args:
        build: A listed build
        start: Start of the window

    Returns:
        True when the build has no end yet or ended at or after ``start``
    """
    end: datetime | None = build_end(build)
    return end is None or end >= start


def _log_label(text: str) -> str | None:
    """Return the label a console log's last label change ends on.

    Args:
        text: Console log text

    Returns:
        The new label; None when the log changed no label
    """
    section: tuple[int, int] | None = command_section(text)
    matches = scan_log(text, *section) if section else scan_log(text)
    change: str | None = label_change(matches)
    if not change:
        return None
    label: str = new_label(change)
    return label


def look_back(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    builds: list[BuildInfo],
    since: float | time,
    utc_now: datetime,
    download: Callable[[str, int], str],
    labels: Labels,
    problem_statuses: frozenset[str],
    names: Mapping[tuple[str, str], str] | None = None,
) -> tuple[list[str], int]:
    """Find the issues whose newest build in the window is still bad.

    Per issue: the newest build that ran in the window decides. Running: skipped,
    the watch loop reports it. A problem status: a finding. Otherwise the logs are
    read newest to oldest until the first label change; a failure label is a
    finding. An unreadable log ends that issue's search.

    Args:
        builds: The listed builds, up to LOOK_BACK_LIMIT
        since: Minutes back, or a local clock time
        utc_now: Current time, timezone-aware
        download: (job_path, number) -> console log; raises JenkinsError
        labels: Result of load_labels
        problem_statuses: Statuses that count as a bad end
        names: (display-name prefix, issue number) -> name a finding line uses,
            e.g. ("other", "12") -> "owner/other#12"; issues not in it, or all
            when None, are named "<prefix> #<issue>"

    Returns:
        (lines, found): the lines to print, without timestamps, and the number
        of findings. The finding lines are always the last ``found`` lines;
        with no finding the last line is one summary line.
    """
    start = _window_start(since, utc_now)
    lines: list[str] = []
    if len(builds) >= LOOK_BACK_LIMIT:
        oldest = min(builds, key=lambda b: b.timestamp)
        if _in_window(oldest, start) or oldest.timestamp > start - TRUNCATION_MARGIN:
            lines.append(
                f"look-back: listing hit {LOOK_BACK_LIMIT} builds, oldest started "
                f"{oldest.timestamp.astimezone():%H:%M}; "
                "earlier builds in the window may be missing"
            )

    groups: dict[tuple[str, str], list[BuildInfo]] = {}
    for build in builds:
        match = GROUP_NAME.match(build.display_name)
        if match and build.status not in NEVER_RAN and _in_window(build, start):
            groups.setdefault((match["repo"], match["issue"]), []).append(build)

    findings: list[str] = []
    ordered = sorted(
        groups.items(),
        key=lambda item: max(b.timestamp for b in item[1]),
        reverse=True,
    )
    for (repo, issue), group in ordered:
        group.sort(key=lambda b: b.timestamp, reverse=True)
        newest = group[0]
        name = names.get((repo, issue)) if names else None
        prefix = f"unresolved {name}: " if name else f"unresolved {repo} #{issue}: "
        if newest.status == "running":
            continue
        if newest.status in problem_statuses:
            findings.append(
                f"{prefix}{newest.job_path} #{newest.number} {newest.status}"
            )
            continue
        for build in group:
            try:
                log = download(build.job_path, build.number)
            except JenkinsError:
                lines.append(
                    f"log unreadable: {build.job_path} #{build.number} "
                    f"{build.display_name}"
                )
                break
            label = _log_label(log)
            if label is None:
                continue
            if labels.workflow.get(label, {}).get("failure"):
                findings.append(
                    f"{prefix}{build.job_path} #{build.number} label {label}"
                )
            break

    unnamed = sum(
        b.status == "running" and b.display_name == f"#{b.number}" for b in builds
    )
    if unnamed:
        lines.append(
            f"note: {unnamed} unnamed running build(s), e.g. waiting for an agent; "
            "an old failure they retry may be reported"
        )
    if findings:
        return lines + findings, len(findings)
    summary = (
        f"no unresolved failures since {start.astimezone():%H:%M:%S} "
        f"({len(groups)} issues checked)"
    )
    return lines + [summary], 0


def since_arg(value: str) -> float | time:
    """Parse --since: a local clock time HH:MM[:SS], else positive minutes.

    An invalid clock time or a non-positive number is rejected by the
    parser it is passed to.

    Args:
        value: Command-line text

    Returns:
        The clock time, or the number of minutes
    """
    if ":" in value:
        return time.fromisoformat(value)
    minutes: float = positive_float(value)
    return minutes


def build_name(client: JenkinsClient, job: str, number: int) -> str:
    """Return a build's display name, or "" when it cannot be found.

    Args:
        client: Jenkins client
        job: Full job path
        number: Build number

    Returns:
        The display name; "" if the build is not among the newest 100 or Jenkins fails
    """
    pattern = re.compile(rf"(^|\D)#{number}$")
    try:
        builds = client.get_recent_builds(limit=1, path=job, name_pattern=pattern)
    except JenkinsError:
        return ""
    return builds[0].display_name if builds else ""


def configured_executor_job() -> str | None:
    """Return the executor_job_path shared by all coordinator repos, else None."""
    repos = load_config().get("coordinator", {}).get("repos", {})
    paths = {r.get("executor_job_path") for r in repos.values() if isinstance(r, dict)}
    jobs = sorted(p for p in paths if isinstance(p, str) and p.strip())
    return jobs[0] if len(jobs) == 1 else None


def make_client() -> JenkinsClient | None:
    """Create a JenkinsClient from the configuration, or print what is missing."""
    config = get_jenkins_config()
    names = {
        "server_url": "JENKINS_URL",
        "username": "JENKINS_USER",
        "api_token": "JENKINS_TOKEN",
    }
    missing = [env for key, env in names.items() if config.get(key) is None]
    if missing:
        print(f"Jenkins not configured: missing {', '.join(missing)}.", file=sys.stderr)
        return None
    return JenkinsClient(
        str(config["server_url"]), str(config["username"]), str(config["api_token"])
    )
