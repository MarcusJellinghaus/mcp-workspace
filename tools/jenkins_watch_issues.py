"""List mode of tools/jenkins_watch.py --issues: the watched entries and their repos.

An entry is ``N`` (an issue of this repo: --repo's section, else the origin
remote) or ``owner/repo#N``. Each entry maps to a [coordinator.repos.*]
section by the repo's ``owner/repo``, compared case-insensitively over https
and ssh URLs; the section name is the entry's build display-name prefix. An
entry without a section is watched through its GitHub labels only.

Entries of one GitHub repo share one ``Repo``: one issue-cache read covers all
of them. Each read also checks the PR of the status-10 entries (jenkins_watch_prs).
Also holds the build helpers every watch mode uses (issue_pattern,
changed_builds). Never import jenkins_watch here: that import would be circular.
"""

import functools
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

# Sibling scripts in tools/; resolved at runtime via sys.path[0].
from jenkins_watch_labels import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    GitHubCheck,
    IssueRead,
    Labels,
    read_issues,
)
from jenkins_watch_prs import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    PrState,
    check_prs,
)
from jenkins_watch_since import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    GROUP_NAME,
)

from mcp_coder.cli.commands.coordinator.core import find_waiting_build
from mcp_coder.mcp_workspace_git import get_repository_identifier
from mcp_coder.mcp_workspace_github import (
    RepoIdentifier,
    get_github_token,
    set_traffic_log_context,
)
from mcp_coder.utils.jenkins_operations import BuildInfo, JenkinsClient
from mcp_coder.utils.user_config import load_config

LIST_READ_MINUTES = 2  # list mode's GitHub read interval (single mode keeps 5)

# One --issues entry: "N" or "owner/repo#N".
ENTRY = re.compile(r"(?:(?P<repo>[^/#\s]+/[^/#\s]+)#)?(?P<issue>\d+)")


@dataclass(eq=False)  # identity hash: entries are dict keys in watch()
class Entry:
    """One watched issue and what the watch knows about it."""

    name: str  # as passed; "" for --issue (no prefixes, no names)
    issue: int
    prefix: str | None = None  # coordinator section name = display-name prefix
    log_label: str | None = None
    log_end: datetime | None = None
    last_read: IssueRead | None = None
    missing: bool = False  # not in the issue cache: later reads ignored
    empty_reads: int = 0
    shown: list[str] | None = None
    last_active: float = 0.0  # stuck timer
    pr: PrState = field(default_factory=PrState)


@dataclass(eq=False)
class Repo:
    """One GitHub repo: one read covers all its entries."""

    name: str  # "owner/repo"; "" for --issue
    read: Callable[[], dict[int, IssueRead | None]]
    waiting: Callable[[JenkinsClient], bool] | None  # None: no executor job known
    entries: list[Entry]
    ok: bool = True
    next_read: float = 0.0
    # list mode's PR check; None for --issue
    prs: (
        Callable[[list[Entry], dict[int, IssueRead | None], Labels, float], list[str]]
        | None
    ) = None


class WatchList(NamedTuple):
    """What list mode passes to watch()."""

    entries: list[Entry]
    repos: list[Repo]


def single_repo(check: GitHubCheck, entry: Entry) -> Repo:
    """Return the nameless Repo of --issue: the one entry, read by its GitHub check."""
    return Repo("", lambda: {entry.issue: check.read()}, check.waiting_build, [entry])


def tag(name: str) -> str:
    """Return the prefix of a line about an entry or repo; "" for a nameless one."""
    return f"{name} " if name else ""


def named(hit: Iterable[Entry]) -> str:
    """Return the entry names of a RESULT: line, comma-separated after a space."""
    names = ",".join(entry.name for entry in hit if entry.name)
    return f" {names}" if names else ""


def owners(
    builds: list[BuildInfo], owner_of: Callable[[BuildInfo], Entry | None]
) -> dict[Entry | None, list[BuildInfo]]:
    """Group builds by owner (None: no watched entry), keeping their order."""
    grouped: dict[Entry | None, list[BuildInfo]] = {}
    for build in builds:
        grouped.setdefault(owner_of(build), []).append(build)
    return grouped


def missing_note(entry: Entry) -> str:
    """Return the note for an entry not in the issue cache: only its logs are left."""
    if entry.prefix is None:
        return (
            f"note: {entry.name}: no [coordinator.repos.*] section and not in "
            "the issue cache; not watched"
        )
    return f"note: {entry.name}: not in the issue cache; watching its build logs only"


def unwatched(entries: list[Entry]) -> bool:
    """Return whether nothing watches any entry: no section, not in the cache."""
    return bool(entries) and all(e.missing and e.prefix is None for e in entries)


def entries_in(found: Iterable[Entry | None]) -> list[Entry]:
    """Return the entries among build owners, without repeats, first seen first."""
    return [owner for owner in dict.fromkeys(found) if owner is not None]


class _Section(NamedTuple):
    """A [coordinator.repos.<name>] section with a parseable repo_url."""

    name: str
    url: str
    repo_id: RepoIdentifier
    job: str | None


def _repo_sections() -> dict[str, Any]:
    """Return the [coordinator.repos.*] tables of the user config."""
    repos = load_config().get("coordinator", {}).get("repos", {})
    return repos if isinstance(repos, dict) else {}


def _section(name: str, raw: Any) -> _Section | None:
    """Parse one section; None when it is no table or has no parseable repo_url."""
    if not isinstance(raw, dict):
        return None
    url = raw.get("repo_url")
    if not isinstance(url, str) or not url:
        return None
    try:
        repo_id = RepoIdentifier.from_repo_url(url)
    except ValueError:
        return None
    job = raw.get("executor_job_path")
    return _Section(name, url, repo_id, job if isinstance(job, str) and job else None)


def _sections() -> dict[str, _Section]:
    """Return the sections by lower-cased ``owner/repo``; the first section wins."""
    result: dict[str, _Section] = {}
    for name, raw in _repo_sections().items():
        section = _section(name, raw)
        if section is not None:
            result.setdefault(section.repo_id.full_name.lower(), section)
    return result


def _default_repo(
    repo: str | None, cwd: Path
) -> tuple[RepoIdentifier, _Section | None]:
    """Resolve the repo of a bare ``N``: --repo's section, else the origin remote.

    Args:
        repo: --repo, a section name
        cwd: The workspace

    Returns:
        The repo, and --repo's section (None without --repo)

    Raises:
        ValueError: --repo names no section with a valid repo_url, or there is
            no --repo and no GitHub origin remote
    """
    if repo:
        section = _section(repo, _repo_sections().get(repo))
        if section is None:
            raise ValueError(
                f"--repo {repo}: no [coordinator.repos.{repo}] section with a valid repo_url"
            )
        return section.repo_id, section
    repo_id = get_repository_identifier(cwd)
    if repo_id is None:
        raise ValueError(
            "--issues: a bare issue number needs --repo or a GitHub origin remote"
        )
    return repo_id, None


def _waiting(job: str, client: JenkinsClient) -> bool:
    """Return whether a build of the executor job waits for an agent."""
    return find_waiting_build(client, job) is not None


class _Group(NamedTuple):
    """The entries of one repo while setup_issues collects them."""

    name: str
    repo_id: RepoIdentifier
    section: _Section | None
    entries: list[Entry]


def setup_issues(
    text: str, repo: str | None, job: str | None, cwd: Path
) -> tuple[WatchList, list[str]]:
    """Build the watch list for --issues.

    Args:
        text: --issues, comma-separated ``N`` / ``owner/repo#N`` entries
        repo: --repo, the section for bare entries
        job: --job, else the configured executor job; None when unknown
        cwd: The workspace, for the origin remote of bare entries

    Returns:
        The watch list, and the ``note:`` lines to print. Without a GitHub
        token the list holds only the entries with a section: nothing else
        could watch the others.

    Raises:
        ValueError: With a user-facing message: no entry, an invalid entry, a
            bare entry whose repo cannot be resolved, or no GitHub token and
            no entry with a section (nothing to watch)
    """
    items = [item.strip() for item in text.split(",") if item.strip()]
    if not items:
        raise ValueError("--issues: no issue given")
    sections = _sections()
    default: tuple[RepoIdentifier, _Section | None] | None = None
    entries: list[Entry] = []
    groups: dict[str, _Group] = {}
    seen: set[tuple[str, int]] = set()
    no_section: list[str] = []  # note lines of entries without a section, unfinished
    for item in items:
        match = ENTRY.fullmatch(item)
        if match is None:
            raise ValueError(
                f"--issues: invalid entry {item!r}: expected N or owner/repo#N"
            )
        if match["repo"]:
            repo_id = RepoIdentifier.from_full_name(match["repo"])
            section = sections.get(repo_id.full_name.lower())
        else:
            if default is None:
                default = _default_repo(repo, cwd)
            repo_id, section = default
            if section is None:
                section = sections.get(repo_id.full_name.lower())
        if section is not None:
            repo_id = section.repo_id
        key = repo_id.full_name.lower()
        issue = int(match["issue"])
        if (key, issue) in seen:
            continue
        seen.add((key, issue))
        name = match["repo"] or repo_id.full_name
        entry = Entry(item, issue, prefix=section.name if section else None)
        entries.append(entry)
        groups.setdefault(key, _Group(name, repo_id, section, [])).entries.append(entry)
        if section is None:
            no_section.append(
                f"note: {item}: no [coordinator.repos.*] section for {repo_id.full_name}"
            )
    if not get_github_token():
        # Without a section and a GitHub check nothing watches an entry: drop it.
        watched = [entry for entry in entries if entry.prefix is not None]
        if not watched:
            raise ValueError(
                "--issues: nothing to watch: no entry has a [coordinator.repos.*] "
                "section and there is no GitHub token"
            )
        notes = [f"{note} and no GitHub token; not watched" for note in no_section]
        notes.append("note: no GitHub token: no GitHub check, watching the logs only")
        return WatchList(watched, []), notes
    notes = [f"{note}; watching its GitHub labels only" for note in no_section]
    set_traffic_log_context("jenkins_watch")
    return WatchList(entries, [_repo(group, job) for group in groups.values()]), notes


def _repo(group: _Group, job: str | None) -> Repo:
    """Create the Repo of one group: its read and its executor-queue check."""
    url = group.section.url if group.section else group.repo_id.https_url
    issues = [entry.issue for entry in group.entries]
    executor = (group.section.job if group.section else None) or job
    return Repo(
        group.name,
        functools.partial(read_issues, group.repo_id, url, issues),
        functools.partial(_waiting, executor) if executor else None,
        group.entries,
        prs=functools.partial(check_prs, url),
    )


def issue_pattern(issue: int, repo: str | None) -> re.Pattern[str]:
    """Return the display-name regex for one issue (--issue).

    Executor builds are named ``<repo> - #<issue> - <step> - #<build>``.

    Args:
        issue: Issue number
        repo: Repository name as in the display name, or None for any repo

    Returns:
        The compiled pattern
    """
    prefix = f"^{re.escape(repo)}" if repo else ""
    return re.compile(f"{prefix} - #{issue} - ")


def combined_pattern(entries: list[Entry]) -> re.Pattern[str] | None:
    """Return the display-name pattern of all entries with a prefix.

    Args:
        entries: The watched entries

    Returns:
        ``^(?:<prefix> - #<issue>|...) - ``; None when no entry has a prefix
    """
    alternatives = [
        f"{re.escape(entry.prefix)} - #{entry.issue}"
        for entry in entries
        if entry.prefix is not None
    ]
    if not alternatives:
        return None
    return re.compile(rf"^(?:{'|'.join(alternatives)}) - ")


def entry_of(build: BuildInfo, entries: list[Entry]) -> Entry | None:
    """Return the entry a build belongs to, by display-name prefix and issue.

    Args:
        build: A listed build
        entries: The watched entries

    Returns:
        The entry; None for a build without an Executor name or not watched
    """
    match = GROUP_NAME.match(build.display_name)
    if match is None:
        return None
    issue = int(match["issue"])
    return next(
        (e for e in entries if e.prefix == match["repo"] and e.issue == issue), None
    )


def changed_builds(
    previous: list[BuildInfo], current: list[BuildInfo]
) -> list[BuildInfo]:
    """Return the builds that are new or changed status.

    Keyed on job and number: the display name changes once a build gets an agent.

    Args:
        previous: Builds of the last poll
        current: Builds of this poll

    Returns:
        Changed builds, in the order of ``current``
    """
    status_before = {(b.job_path, b.number): b.status for b in previous}
    return [b for b in current if status_before.get((b.job_path, b.number)) != b.status]


def found_names(lines: list[str], found: int) -> list[str]:
    """Return the entry names of look_back's finding lines.

    Args:
        lines: look_back's lines; the findings are the last ``found``
        found: Number of findings

    Returns:
        The text before the first ``:`` of each finding, without ``unresolved ``
    """
    return [
        line.split(":", 1)[0].removeprefix("unresolved ")
        for line in lines[len(lines) - found :]
    ]
