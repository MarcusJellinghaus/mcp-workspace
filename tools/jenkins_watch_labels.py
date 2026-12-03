"""Helpers for tools/jenkins_watch.py, in three parts.

Log scan: save a build's console log and scan its command section (between the
Executor's "command execution ===" and "archive after execution ===" lines)
for errors, warnings and deciding lines; print that line range and the last
label change, and return the status label the log ended on.

Label rule: read labels.json at runtime (no label names hard-coded) and decide
whether a status label ends the watch: your-turn, done, keep watching, or,
after the coordinator timeout, stuck.

GitHub read: read issues' labels, state and update time through the shared
issue cache (the repo from [coordinator.repos.<repo>]); one read covers
several issues of a repo. Check whether an executor build waits for an agent,
and merge the read with the log label.
"""

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from mcp_coder.cli.commands.coordinator.core import (
    find_waiting_build,
    load_repo_config,
)
from mcp_coder.config.label_config import (
    get_ignore_label_names,
    get_labels_config_path,
    load_labels_config,
)
from mcp_coder.mcp_workspace_github import (
    IssueManager,
    RepoIdentifier,
    get_all_cached_issues,
    get_github_token,
    get_issue_cache_last_checked,
    set_traffic_log_context,
)
from mcp_coder.utils.jenkins_operations import BuildInfo, JenkinsClient, JenkinsError
from mcp_coder.utils.user_config import get_cache_refresh_minutes

MAX_PRINTED_MATCHES = 25
# Warnings can be long and are rarely the cause; errors and decisions print in full.
MAX_WARNING_WIDTH = 200
# Optional Timestamper prefix, e.g. "[10:00:00] " or "[2026-11-29T10:00:00.123Z] ".
_TS = r"(?:\[[0-9][0-9:.TZ+-]*\] ?)?"
# Jenkins' Text Finder plugin quotes the patterns it searched for, " - ERROR - " included.
IGNORED = re.compile(rf"^{_TS}\[Text Finder\]")
# The Executor script echoes these around the mcp-coder command. Anchored, so the
# echoed script source ("echo command execution ...") does not match.
SECTION_START = re.compile(rf"^{_TS}command execution\s+=+\s*$")
SECTION_END = re.compile(rf"^{_TS}archive after execution\s+=+\s*$")
# Executor display name: "<repo> - #<issue> - <step> - #<build>".
BUILD_NAME = re.compile(r" - #(?P<issue>\d+) - (?P<step>.+) - #\d+$")

# Label changes: mcp-coder's label_transitions, and its set-status command.
LABEL_CHANGE = re.compile(
    r"Successfully updated issue #\d+ label: (?P<change>.+)$|Updated issue #\d+ to (?P<status>\S+)"
)

# Checked in this order, first match wins: decisions before warnings, because the
# review handoff logs its banner and its reason at WARNING level. Each level has
# two formats: " - WARNING - " at --log-level INFO, "WARNING: " at the line start
# at OUTPUT.
LOG_PATTERNS = (
    (
        "error",
        re.compile(
            rf" - (ERROR|CRITICAL) - |^{_TS}(ERROR|CRITICAL):"
            r"|Traceback \(most recent call last\)"
        ),
    ),
    (
        "decision",
        re.compile(
            r"Blocked marker found:|REVIEW HANDED OFF| - Reason: "
            rf"|^{_TS}WARNING: Reason: |Successfully updated issue #\d+ label:"
            rf"|Updated issue #\d+ to |Skipped set-status|Workflow failed|^{_TS}Finished: "
        ),
    ),
    ("warning", re.compile(rf" - WARNING - |^{_TS}WARNING: ")),
)


@dataclass(frozen=True)
class LogMatch:
    """One log line worth a look."""

    kind: str
    line_number: int
    text: str


def log_filename(number: int, display_name: str, saved_at: datetime) -> str:
    """Return the file name for a saved console log.

    The save time keeps a running build's earlier snapshots.

    Args:
        number: Build number
        display_name: Jenkins displayName; issue and step are taken from it
        saved_at: When the log is saved

    Returns:
        E.g. "jenkins_log_43_implement_3174_2026-11-26_19-04-08.txt", or
        "jenkins_log_3174_<time>.txt" for a build without an Executor name
    """
    match = BUILD_NAME.search(display_name)
    issue_step = ""
    if match:
        step = re.sub(r"[^\w-]", "_", match["step"])
        issue_step = f"{match['issue']}_{step}_"
    return f"jenkins_log_{issue_step}{number}_{saved_at:%Y-%m-%d_%H-%M-%S}.txt"


def command_section(log: str) -> tuple[int, int] | None:
    """Return the lines of the mcp-coder command's output in an Executor log.

    Args:
        log: Console log text

    Returns:
        First and last line number (1-based, the markers included); the last is
        the end of the log while the build runs or after a crash. None when the
        command never started.
    """
    lines = log.splitlines()
    start = next((i for i, text in enumerate(lines) if SECTION_START.match(text)), None)
    if start is None:
        return None
    end = next(
        (i for i in range(start + 1, len(lines)) if SECTION_END.match(lines[i])),
        len(lines) - 1,
    )
    return start + 1, end + 1


def scan_log(log: str, first: int = 1, last: int | None = None) -> list[LogMatch]:
    """Find the errors, warnings and deciding lines in a console log.

    Args:
        log: Console log text
        first: First line number to scan (1-based)
        last: Last line number to scan, None for the end of the log

    Returns:
        Matches in log order; each line counts once, under its first kind
    """
    matches = []
    for line_number, text in enumerate(log.splitlines(), start=1):
        if line_number < first or (last is not None and line_number > last):
            continue
        if IGNORED.match(text):
            continue
        kind = next((k for k, regex in LOG_PATTERNS if regex.search(text)), None)
        if kind is not None:
            matches.append(LogMatch(kind, line_number, text))
    return matches


def label_change(matches: list[LogMatch]) -> str | None:
    """Return the last label change among the scan's matches.

    Args:
        matches: Result of scan_log

    Returns:
        E.g. "status-06:implementing → status-07:code-review", or the new label
        alone for set-status; None when the label did not change
    """
    for match in reversed(matches):
        found = LABEL_CHANGE.search(match.text)
        if found:
            return found["change"] or found["status"]
    return None


def new_label(change: str) -> str:
    """Return the label a change ends on: the part after " → ", or the bare label.

    Args:
        change: Result of label_change

    Returns:
        The new label
    """
    return change.split(" → ")[-1]


def inspect_log(
    client: JenkinsClient,
    job_path: str,
    number: int,
    log_dir: Path,
    display_name: str = "",
    saved_at: datetime | None = None,
) -> tuple[bool, str | None]:
    """Save a build's console log (so far, if it still runs) and print what the scan found.

    Args:
        client: Jenkins client
        job_path: Full job path, e.g. "Windows-Agents/Executor"
        number: Build number
        log_dir: Directory for the log file
        display_name: Jenkins displayName, for the file name
        saved_at: Save time for the file name; None for now

    Returns:
        (saved, label): saved is False if the log could not be downloaded or
        saved; label is the label the last label change ends on, None without one
    """
    target = log_dir / log_filename(number, display_name, saved_at or datetime.now())
    try:
        text = client.get_console_output(job_path, number)
        log_dir.mkdir(parents=True, exist_ok=True)
        # newline="": the log already has CRLF; text mode would write CR CR LF on Windows.
        target.write_text(text, encoding="utf-8", newline="")
    except (JenkinsError, OSError) as e:
        print(f"  log download failed: {e}", flush=True)
        return False, None
    section = command_section(text)
    if section is None:
        where = "no command section, whole log scanned"
        matches = scan_log(text)
    else:
        where = f"command section: lines {section[0]}-{section[1]}"
        matches = scan_log(text, *section)
    counts = ", ".join(
        f"{kind} {sum(m.kind == kind for m in matches)}" for kind, _ in LOG_PATTERNS
    )
    print(f"  log: {target} ({len(text.splitlines())} lines; {where}; {counts})")
    change = label_change(matches)
    if change:
        print(f"  label: {change}")
    for match in matches[:MAX_PRINTED_MATCHES]:
        shown = (
            match.text[:MAX_WARNING_WIDTH] if match.kind == "warning" else match.text
        )
        print(f"  {match.line_number:>6}: {shown}")
    if len(matches) > MAX_PRINTED_MATCHES:
        print(f"  ... {len(matches) - MAX_PRINTED_MATCHES} more, see the log file")
    sys.stdout.flush()
    return True, new_label(change) if change else None


# Label categories whose next step is a bot's: the watch keeps going.
KEEP_WATCHING = frozenset({"bot_pickup", "bot_busy"})


class Labels(NamedTuple):
    """labels.json, as the watcher needs it."""

    workflow: dict[str, dict[str, Any]]  # label name -> raw workflow_labels entry
    ignore: dict[str, str]  # lower-cased ignore-label name -> configured name


def load_labels() -> Labels:
    """Read the bundled labels.json.

    Returns:
        The workflow labels by name and the ignore labels by lower-cased name
    """
    config = load_labels_config(get_labels_config_path())
    workflow = {label["name"]: label for label in config["workflow_labels"]}
    ignore = {name.lower(): name for name in get_ignore_label_names(config)}
    return Labels(workflow, ignore)


def status_labels(names: list[str]) -> list[str]:
    """Return the workflow status labels among an issue's labels.

    Args:
        names: Label names on the issue

    Returns:
        The names starting with "status-", in the given order
    """
    return [name for name in names if name.startswith("status-")]


def ignore_labels(labels: Labels, names: list[str]) -> list[str]:
    """Return the ignore labels among an issue's labels, matched case-insensitively.

    Args:
        labels: Result of load_labels
        names: Label names on the issue

    Returns:
        The matching names as written on the issue
    """
    return [name for name in names if name.lower() in labels.ignore]


def decide(
    labels: Labels,
    status: list[str],
    closed: bool = False,
    ignored: list[str] | None = None,
) -> tuple[str | None, str]:
    """Apply the label rule: does the watch end, and with which result?

    Order: closed, ignore label, merged, several labels, bot labels keep
    watching, everything else is a human's step. An empty status counts as
    "none"; the caller decides when an empty read is trusted.

    Args:
        labels: Result of load_labels
        status: The issue's status labels
        closed: Whether the issue is closed
        ignored: The issue's ignore labels

    Returns:
        (result, detail): result is "done", "your-turn", or None to keep
        watching; detail goes after the result on the RESULT: line
    """
    if closed:
        return "done", "closed"
    if ignored:
        return "your-turn", f"{','.join(status) or 'none'} ({','.join(ignored)})"
    merged = [
        s for s in status if labels.workflow.get(s, {}).get("internal_id") == "merged"
    ]
    if merged:
        return "done", merged[0]
    if len(status) != 1:
        return "your-turn", ",".join(status) or "none"
    # An unknown status-* label has no entry: a human has to look.
    entry = labels.workflow.get(status[0], {})
    if entry.get("category") in KEEP_WATCHING or entry.get("bots_follow_up"):
        return None, status[0]
    return "your-turn", status[0]


def next_commands(
    labels: Labels, status: list[str], ignored: list[str] | None = None
) -> str | None:
    """Return the commands labels.json suggests for the issue's status label.

    Args:
        labels: Result of load_labels
        status: The issue's status labels
        ignored: The issue's ignore labels

    Returns:
        E.g. "/issue_analyse, /discuss"; None unless there is exactly one
        status label and no ignore label, or when the label has no commands
    """
    if len(status) != 1 or ignored:
        return None
    entry = labels.workflow.get(status[0], {})
    commands = entry.get("vscodeclaude", {}).get("commands", [])
    return ", ".join(commands) or None


def timeout_result(labels: Labels, label: str) -> str:
    """Return the result when a label sat unchanged for the coordinator timeout.

    Args:
        labels: Result of load_labels
        label: The unchanged status label

    Returns:
        "stuck" for a bot pickup/busy label, else "your-turn" (a label the
        bots only follow up on, e.g. status-10)
    """
    category = labels.workflow.get(label, {}).get("category")
    return "stuck" if category in KEEP_WATCHING else "your-turn"


# A cache older than this was not refreshed by the read: its labels may be stale.
CACHE_FRESH_MINUTES = 2


class GitHubReadError(Exception):
    """A GitHub read failed: exception, rate limit, stale cache or issue missing."""


@dataclass(frozen=True)
class IssueRead:
    """The issue as one GitHub read saw it."""

    names: list[str]  # all labels on the issue
    closed: bool
    updated_at: datetime | None  # timezone-aware UTC


def _parse_time(value: str | None) -> datetime | None:
    """Parse an ISO timestamp; a naive one counts as UTC.

    A malformed value propagates ``ValueError`` from ``datetime.fromisoformat``.

    Args:
        value: ISO 8601 timestamp, or None

    Returns:
        Timezone-aware datetime, or None for None
    """
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def read_issues(
    repo_id: RepoIdentifier,
    repo_url: str,
    issues: list[int],
    utcnow: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[int, IssueRead | None]:
    """Refresh the issue cache once and return each listed issue's read.

    The cache counts as fresh when any session refreshed it within
    CACHE_FRESH_MINUTES.

    Args:
        repo_id: The repo's identifier
        repo_url: The repo's GitHub URL
        issues: Issue numbers to read
        utcnow: Current time, timezone-aware UTC

    Returns:
        Issue number -> IssueRead, or None when the issue is not in the
        cache; one key per requested issue, in request order

    Raises:
        GitHubReadError: On an exception (rate limits included), a stale
            cache, or malformed issue data
    """
    try:
        cached = get_all_cached_issues(
            repo_id,
            IssueManager(repo_url=repo_url),
            additional_issues=issues,
            cache_refresh_minutes=get_cache_refresh_minutes(),
        )
        checked = get_issue_cache_last_checked(repo_id)
    except Exception as e:  # pylint: disable=broad-exception-caught
        raise GitHubReadError(str(e) or type(e).__name__) from e
    if checked is None or utcnow() - checked > timedelta(minutes=CACHE_FRESH_MINUTES):
        raise GitHubReadError("issue cache not refreshed")
    by_number = {i.get("number"): i for i in cached}
    result: dict[int, IssueRead | None] = {}
    try:
        for number in issues:
            raw = by_number.get(number)
            result[number] = (
                None
                if raw is None
                else IssueRead(
                    list(raw["labels"]),
                    raw["state"] == "closed",
                    _parse_time(raw["updated_at"]),
                )
            )
    except (KeyError, ValueError, TypeError) as e:
        raise GitHubReadError(f"unexpected issue data: {e}") from e
    return result


@dataclass(frozen=True)
class GitHubCheck:
    """Reads one issue through the shared issue cache, and the executor's queue."""

    issue: int
    repo_url: str
    repo_id: RepoIdentifier
    executor_job: str
    utcnow: Callable[[], datetime] = lambda: datetime.now(UTC)

    def read(self) -> IssueRead:
        """Refresh the issue cache and return the issue's labels and state.

        Returns:
            The issue as read

        Raises:
            GitHubReadError: On any failure: an exception (rate limits
                included), a stale cache, a missing issue or malformed data
        """
        read = read_issues(self.repo_id, self.repo_url, [self.issue], self.utcnow)[
            self.issue
        ]
        if read is None:
            raise GitHubReadError(f"issue #{self.issue} not in the issue cache")
        return read

    def waiting_build(self, client: JenkinsClient) -> bool:
        """Return whether a build of the executor job waits for an agent.

        Args:
            client: Jenkins client

        Returns:
            True while an executor build waits for an agent
        """
        return find_waiting_build(client, self.executor_job) is not None


def github_setup(
    issue: int | None, repo: str | None
) -> tuple[GitHubCheck | None, str | None]:
    """Prepare the GitHub check for --issue / --repo.

    Args:
        issue: --issue, None when watching all builds
        repo: --repo, the [coordinator.repos.<repo>] section name

    Returns:
        (check, None) when the check works; (None, note) with the reason the
        watch runs on the logs only; (None, None) without an issue
    """
    if issue is None:
        return None, None
    if not repo:
        return (
            None,
            "note: --issue without --repo: no GitHub check, watching the logs only",
        )
    config = load_repo_config(repo)
    url, job = config["repo_url"], config["executor_job_path"]
    if not isinstance(url, str) or not url or not isinstance(job, str) or not job:
        return None, (
            f"note: [coordinator.repos.{repo}] has no repo_url / executor_job_path: "
            "no GitHub check, watching the logs only"
        )
    try:
        repo_id = RepoIdentifier.from_repo_url(url)
    except ValueError as e:
        return (
            None,
            f"note: invalid repo_url ({e}): no GitHub check, watching the logs only",
        )
    if not get_github_token():
        return None, "note: no GitHub token: no GitHub check, watching the logs only"
    set_traffic_log_context("jenkins_watch")
    return GitHubCheck(issue, url, repo_id, job), None


def build_end(build: BuildInfo) -> datetime | None:
    """Return when a build finished.

    Args:
        build: A finished build

    Returns:
        Start plus duration; None without a duration
    """
    if build.duration_ms is None:
        return None
    return build.timestamp + timedelta(milliseconds=build.duration_ms)


def current_status(
    log_label: str | None, log_end: datetime | None, read: IssueRead | None
) -> list[str] | None:
    """Merge the log's last label and the GitHub read into the issue's status labels.

    The read wins unless the issue was last updated before the build ended:
    then the cache may not have the build's label change yet.

    Args:
        log_label: Label the newest build's log ended on, None without one
        log_end: When that build ended, None when unknown
        read: Result of GitHubCheck.read, None without one

    Returns:
        The status labels; None when no label is known
    """
    if read is None:
        return [log_label] if log_label else None
    if log_label is None or log_end is None:
        return status_labels(read.names)
    if read.updated_at is not None and read.updated_at > log_end:
        return status_labels(read.names)
    return [log_label]
