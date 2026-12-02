#!/usr/bin/env python3
"""Watch Jenkins builds and exit when something needs a look.

Watches one issue (--issue), a list of issues (--issues) or all builds.
First reports the current state: the running builds, else the newest build
(per issue in list mode), whose log it saves and scans; a bad end exits at
once, else the label rule below applies (both skipped with --watch-only). Then
polls the newest builds and prints new builds and status changes. A running
build is fine while its console log grows (checked every few minutes). Each
finished, stalled or reported build's log is saved and its command section
scanned (see tools/jenkins_watch_labels.py, which also holds the label rule
and the GitHub read). Run it with the project venv, as jenkins_watch.sh does.

Label rule (labels.json), on the log label merged with a GitHub read of the
issue (--issue with --repo every 5 min; --issues for every entry every 2 min,
one issue-cache read per repo; per entry, not while that entry's own build
runs): closed -> done; ignore label -> your-turn; a merged label -> done;
several status labels -> your-turn; bot_pickup / bot_busy and bots_follow_up
labels keep watching; anything else -> your-turn, after a "next: <commands>"
line. While a label is known, the quiet limit is COORDINATOR_IDLE_MINUTES (10)
instead of --idle; an executor build waiting for an agent restarts it.
Watching all builds, only a failure label in a build's log ends the watch.

--issues takes entries N (this repo: --repo's section, else the git remote)
or owner/repo#N, comma-separated; duplicates count once. An entry without a
[coordinator.repos.*] section is watched through its GitHub labels only
(without a GitHub token not at all: dropped, or exit 2 if no entry is left); an
issue not in the issue cache by its build logs only (no section: not watched).
List only bot-step or status-10 issues: a human step returns your-turn at once;
status-10 (PR created) never times out but ends at its PR: merged -> "done merged
#<pr> into <base>"; closed, not found or ambiguous -> your-turn; a failed PR read
prints "<entry> PR check failed" / "works again". The watch ends at the first entry's
result; restart it with the remaining entries and --since <listed>.

--since (all builds or --issues, not --issue) looks back once instead of the
start check, at each issue's newest build in the window: a bad status or a
failure label -> unresolved; else the watch goes on, and builds still running
are reported when they finish.

The last line is the result:
    RESULT: your-turn <label>  the next step is a human's
    RESULT: done <label>       a merged label, "closed", or a merged PR (--issues)
    RESULT: stuck <label>      a bot label unchanged for 10 min (follow-up: your-turn)
    RESULT: problem            a build ended failure, unstable or aborted
    RESULT: stalled            a running build's log did not grow for --stall minutes
    RESULT: idle               no build ran for --idle minutes
    RESULT: heartbeat          a build still runs (log growing) after --report minutes
    RESULT: jenkins-error      Jenkins failed every poll for 5 minutes
    RESULT: unresolved <n>     issues whose newest build in the --since window failed
    RESULT: unwatched          --issues: no entry has a section or is in the issue cache

Watching all builds, every RESULT: line ends with "; listed HH:MM:SS" (the last
successful listing); unresolved, problem, stalled, heartbeat and jenkins-error
name no build; your-turn names one, idle names the newest.

With --issues, results name the entries they are about, as passed and
comma-separated: "RESULT: <name> <entries>[ <detail>]; listed HH:MM:SS" for
your-turn, done, stuck, problem, stalled, unresolved and unwatched; heartbeat,
idle and jenkins-error name none. No "; listed" when no Jenkins listing ran (no
entry has a section). Event lines (label:, next:, PR created, waiting build)
start with the entry, GitHub-check lines with owner/repo.

Exit codes: 0 for every result above except jenkins-error, which exits 3 like
any other Jenkins or configuration failure; 2 for bad arguments.

Usage:
    python tools/jenkins_watch.py [--issue N [--repo NAME]] [--job PATH]
        [--interval SECONDS] [--idle MINUTES] [--stall MINUTES] [--report MINUTES]
        [--watch-only] [--output FILE] [--since MINUTES|HH:MM[:SS]]
    python tools/jenkins_watch.py --issues N|OWNER/REPO#N[,...] [--repo NAME]
        [--job PATH] [--interval SECONDS] [--idle MINUTES] [--stall MINUTES]
        [--report MINUTES] [--watch-only] [--output FILE] [--since MINUTES|HH:MM[:SS]]
    python tools/jenkins_watch.py --list [--issue N [--repo NAME]] [--job PATH]
    python tools/jenkins_watch.py --inspect BUILD_NUMBER... [--job PATH]

--repo is a coordinator section name, not owner/repo.
"""

import argparse
import logging
import sys
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path

# Sibling scripts in tools/; resolved at runtime via sys.path[0].
import jenkins_watch_output  # type: ignore[import-not-found]  # pylint: disable=import-error
from jenkins_watch_issues import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    LIST_READ_MINUTES,
    Entry,
    Repo,
    WatchList,
    changed_builds,
    combined_pattern,
    entries_in,
    entry_of,
    found_names,
    issue_pattern,
    missing_note,
    named,
    owners,
    setup_issues,
    single_repo,
    tag,
    unwatched,
)
from jenkins_watch_labels import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    GitHubCheck,
    GitHubReadError,
    Labels,
    build_end,
    current_status,
    decide,
    github_setup,
    ignore_labels,
    inspect_log,
    load_labels,
    next_commands,
    timeout_result,
)
from jenkins_watch_output import (  # pylint: disable=import-error
    Options,
    describe,
    list_line,
)
from jenkins_watch_prs import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    pr_decision,
)
from jenkins_watch_since import (  # type: ignore[import-not-found]  # pylint: disable=import-error
    LOOK_BACK_LIMIT,
    build_name,
    configured_executor_job,
    look_back,
    make_client,
    since_arg,
)

from mcp_coder.utils.jenkins_operations import BuildInfo, JenkinsClient, JenkinsError

PROBLEM_STATUSES = frozenset({"failure", "unstable", "aborted"})
# Give up after Jenkins failed every poll for this long, whatever the interval.
JENKINS_ERROR_MINUTES = 5
# Only the stall check downloads a running build's log; the client has no cheaper
# way to see its size. Every few minutes is plenty against a stall limit of an hour.
LOG_CHECK_MINUTES = 5
# Replaces --idle while the GitHub check works and a label is known: the
# coordinator's dispatch interval, after which an unchanged bot label is stuck.
COORDINATOR_IDLE_MINUTES = 10
# Read the issue this often while nothing runs; also the retry after a failed read.
GITHUB_READ_MINUTES = 5


def say(message: str) -> None:
    """Print a timestamped line; flushed so a background run's output file stays current."""
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


def watch(
    client: JenkinsClient,
    options: Options,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.monotonic,
    github: GitHubCheck | None = None,
    utcnow: Callable[[], datetime] = lambda: datetime.now(UTC),
    issues: WatchList | None = None,
) -> str:
    """Poll until a build ends badly, nothing runs for a while, or time runs out.

    Args:
        client: Jenkins client
        options: What to watch and for how long
        sleep: Sleep function, replaced in tests
        now: Monotonic clock in seconds, replaced in tests
        github: The issue's GitHub check; None to watch the logs only
        utcnow: Wall clock, timezone-aware, replaced in tests
        issues: --issues' entries and repos (list mode); None otherwise

    Returns:
        The result, also printed as the last line; see the module docstring
    """
    # When the latest listing that was judged was asked for. Read before the call:
    # a build finishing during it ends after this, so a --since restart finds it.
    # Set only once the listing is judged: a listing dropped by a Jenkins error
    # must not move it, or a restart would skip the builds that listing held.
    listed: datetime | None = None
    # List mode without any entry's display-name prefix: GitHub labels only.
    unlisted = issues is not None and options.pattern is None

    def list_builds(
        limit: int | None = None,
    ) -> tuple[list[BuildInfo], datetime | None]:
        """Return the builds and when they were asked for (None: not listed)."""
        if unlisted:
            return [], None
        asked = utcnow()
        builds = client.get_recent_builds(
            limit=limit or options.limit, path=options.job, name_pattern=options.pattern
        )
        return builds, asked

    def running(builds: list[BuildInfo]) -> list[BuildInfo]:
        return [b for b in builds if b.status == "running"]

    def inspect(build: BuildInfo) -> str | None:
        saved_label: tuple[bool, str | None] = inspect_log(
            client, build.job_path, build.number, options.log_dir, build.display_name
        )
        return saved_label[1]

    # The watched issues (none: all builds) and their GitHub repos. An --issue
    # entry and repo have the name "", so no output line names them.
    if issues is not None:
        entries, repos = issues
    else:
        entries = [Entry("", options.issue)] if options.issue is not None else []
        repos = (
            [single_repo(github, entries[0])] if github is not None and entries else []
        )
    read_minutes = LIST_READ_MINUTES if issues is not None else GITHUB_READ_MINUTES

    def result(name: str, detail: str = "", hit: Iterable[Entry] = ()) -> str:
        if options.issue is None and listed is not None:
            detail += f"; listed {listed.astimezone():%H:%M:%S}"
        say(f"RESULT: {name}{named(hit)}{detail}")
        return name

    labels: Labels = load_labels()

    def finish(
        decision: tuple[str | None, str],
        status: list[str],
        ignored: list[str] | None = None,
        suffix: str = "",
        entry: Entry | None = None,
    ) -> str | None:
        name, detail = decision
        if name is None:
            return None
        if name == "your-turn":
            commands = next_commands(labels, status, ignored)
            if commands is not None:
                say(f"{tag(entry.name) if entry else ''}next: {commands}")
        return result(name, f" {detail}{suffix}", [entry] if entry else ())

    # The global timer (--idle, --report); each entry also has its own (stuck).
    start = last_active = now()
    for entry in entries:
        entry.last_active = start

    def touch(entry: Entry) -> None:
        nonlocal last_active
        entry.last_active = last_active = now()

    def owner_of(build: BuildInfo) -> Entry | None:
        if issues is not None:
            return entry_of(build, entries)
        # The one --issue entry owns every listed build: its pattern may be unanchored.
        return entries[0] if entries else None

    def mine(builds: list[BuildInfo]) -> list[BuildInfo]:
        """Drop the builds list mode ignores: those that map to no entry."""
        return [b for b in builds if issues is None or owner_of(b) is not None]

    def grouped(builds: list[BuildInfo]) -> dict[Entry | None, list[BuildInfo]]:
        by_owner: dict[Entry | None, list[BuildInfo]] = owners(mine(builds), owner_of)
        return by_owner

    def touch_running(builds: list[BuildInfo]) -> None:
        """Restart the timers of the owners of running builds; the global one always."""
        nonlocal last_active
        if running(builds):
            last_active = now()
        for owner in entries_in(map(owner_of, running(builds))):
            touch(owner)

    def read_repo(repo: Repo, skip: set[Entry]) -> None:
        """Read the repo's issues; entries in ``skip`` keep their last read."""
        repo.next_read = now() + read_minutes * 60
        try:
            reads = repo.read()
            fresh = [e for e in repo.entries if e not in skip and not e.missing]
            notes = repo.prs(fresh, reads, labels, now()) if repo.prs else []
        except GitHubReadError as e:
            if repo.ok:
                say(
                    f"{tag(repo.name)}GitHub check failed: {e}; watching the logs only, "
                    f"retrying every {read_minutes} min"
                )
            repo.ok = False
            return
        if not repo.ok:
            say(f"{tag(repo.name)}GitHub check works again")
        repo.ok = True
        for note in notes:
            say(note)
        for entry in repo.entries:
            if entry in skip or entry.missing:
                continue
            if issues is not None and reads.get(entry.issue) is None:
                say(missing_note(entry))
                entry.missing = True
                continue
            entry.last_read = reads.get(entry.issue)
            # Only a read current_status used (not lagging behind the log) and
            # without a status label counts; a lagging read, or one with a label,
            # resets the count.
            empty = current_status(entry.log_label, entry.log_end, entry.last_read)
            entry.empty_reads = entry.empty_reads + 1 if empty == [] else 0

    def check_labels(entry: Entry) -> str | None:
        """Apply the label rule to the log label merged with the last GitHub read."""
        read = entry.last_read
        status = current_status(entry.log_label, entry.log_end, read)
        closed = bool(read and read.closed)
        ignored = ignore_labels(labels, read.names) if read else []
        if status is None and not (closed or ignored):
            return None  # no label known
        if status == [] and entry.empty_reads < 2 and not (closed or ignored):
            return None  # a gap while the coordinator dispatches
        label_changed = status != entry.shown
        entry.shown = status
        status = status or []
        if label_changed:
            touch(entry)
            say(f"{tag(entry.name)}label: {','.join(status) or 'none'}")
            if any(labels.workflow.get(s, {}).get("bots_follow_up") for s in status):
                say(f"{tag(entry.name)}PR created")
        decision = decide(labels, status, closed, ignored)
        decision = pr_decision(labels, status, decision, entry.pr)
        return finish(decision, status, ignored, entry=entry)

    def on_finished(
        owner: Entry | None, pairs: list[tuple[BuildInfo, str | None]]
    ) -> str | None:
        """Take the log labels of one owner's finished builds (newest first).

        An entry only records its newest log label; check_labels decides.
        """
        if owner is not None:
            labelled = next(((b, label) for b, label in pairs if label), None)
            if labelled is not None:
                owner.log_label, owner.log_end = labelled[1], build_end(labelled[0])
            return None
        # All builds: builds of many issues; only a failure label needs a look.
        for build, label in pairs:
            if label is None:
                continue
            if labels.workflow.get(label, {}).get("failure"):
                return finish(
                    ("your-turn", label),
                    [label],
                    suffix=f"; #{build.number} {build.display_name}",
                )
            say(f"label {label}: #{build.number} {build.display_name}")
        return None

    # Per running build: log length at the last check, and when it last grew.
    log_growth: dict[tuple[str, int], tuple[int, float]] = {}
    next_log_check = now()

    def stalled_build(builds: list[BuildInfo]) -> BuildInfo | None:
        nonlocal next_log_check
        if now() < next_log_check:
            return None
        next_log_check = now() + LOG_CHECK_MINUTES * 60
        for build in running(mine(builds)):
            length = len(client.get_console_output(build.job_path, build.number))
            seen = log_growth.get((build.job_path, build.number))
            if seen is None or seen[0] != length:
                log_growth[(build.job_path, build.number)] = (length, now())
            elif now() - seen[1] >= options.stall * 60:
                return build
        return None

    failing_since: float | None = None
    previous, asked = list_builds(
        LOOK_BACK_LIMIT if options.since is not None else None
    )
    stalled_build(previous)
    for build in running(previous):
        say(describe(build))
    if options.since is not None:
        lines, found = look_back(
            previous,
            options.since,
            utcnow(),
            client.get_console_output,
            labels,
            PROBLEM_STATUSES,
            {(e.prefix, str(e.issue)): e.name for e in entries if e.prefix},
        )
        for line in lines:
            say(line)
        listed = asked
        if found:
            names = found_names(lines, found) if issues is not None else [str(found)]
            return result("unresolved", f" {','.join(names)}")
        start = last_active = now()  # --idle and --report count from here
        for entry in entries:
            entry.last_active = start
    else:
        listed = asked  # judged by the start check below, or the baseline
        problems: list[Entry | None] = []
        newest_of: list[tuple[Entry | None, BuildInfo, str | None]] = []
        if not options.watch_only:
            for owner, own in grouped(previous).items():
                if not own or running(own):
                    continue
                newest = own[0]
                say(f"newest {describe(newest)}")
                label = inspect(newest)
                if newest.status in PROBLEM_STATUSES:
                    problems.append(owner)
                else:
                    newest_of.append((owner, newest, label))
        if problems:
            return result("problem", hit=entries_in(problems))
        for owner, newest, label in newest_of:
            ended = on_finished(owner, [(newest, label)])
            if ended is not None:
                return ended
    for repo in repos:
        repo.next_read = start + read_minutes * 60
    if not options.watch_only:
        # Also without builds: the issue may wait for a human already.
        busy = set(entries_in(map(owner_of, running(previous))))
        for repo in repos:
            if any(e not in busy for e in repo.entries):
                read_repo(repo, skip=busy)
        for entry in entries:
            ended = check_labels(entry)
            if ended is not None:
                return ended
    target = options.pattern.pattern if options.pattern else "all builds"
    if unlisted:
        labelled = named(e for r in repos for e in r.entries)[1:]
        say(f"watching the GitHub labels of {labelled}; no Jenkins listing")
    else:
        say(
            f"watching {target} in {options.job or 'the whole server'}; {len(previous)} builds known"
        )

    def poll(
        current: list[BuildInfo], stalled: BuildInfo | None, asked: datetime | None
    ) -> str | None:
        """Report one poll's changes; a result ends the watch. Raises JenkinsError."""
        nonlocal previous, listed
        changed = changed_builds(previous, current)
        finished: list[tuple[BuildInfo, str | None]] = []
        for build in changed:
            say(describe(build))
            if build.status != "running":
                finished.append((build, inspect(build)))
        previous, listed = current, asked
        bad = [b for b in mine(changed) if b.status in PROBLEM_STATUSES]
        if bad:
            return result("problem", hit=entries_in(map(owner_of, bad)))
        by_build = {(b.job_path, b.number): label for b, label in finished}
        for owner, own in grouped([b for b, _ in finished]).items():
            pairs = [(b, by_build[(b.job_path, b.number)]) for b in own]
            ended = on_finished(owner, pairs)
            if ended is not None:
                return ended
        fin = set(entries_in(owner_of(b) for b, _ in finished))
        run = set(entries_in(map(owner_of, running(current))))
        for repo in repos:
            due = now() >= repo.next_read
            # Reads and retries wait for running builds: their problem must win.
            retry = due and any(e not in run for e in repo.entries)
            if (fin.intersection(repo.entries) or retry) and (repo.ok or retry):
                read_repo(repo, skip=run - fin)
            # Also without a working GitHub check: the log label still counts.
            for entry in repo.entries:
                if entry in fin or (due and entry not in run):
                    ended = check_labels(entry)
                    if ended is not None:
                        return ended
        with_repo = {e for repo in repos for e in repo.entries}
        for entry in entries:
            if entry in fin and entry not in with_repo:
                ended = check_labels(entry)
                if ended is not None:
                    return ended
        if stalled is not None:
            say(f"no new log output for {options.stall:g} min: {describe(stalled)}")
            inspect(stalled)
            return result("stalled", hit=entries_in([owner_of(stalled)]))
        touch_running(current)  # a build that just started restarts the timer
        for repo in repos:
            if not repo.ok:
                continue
            for entry in repo.entries:
                shown = entry.shown
                if (
                    not shown
                    or entry.missing
                    or now() - entry.last_active < COORDINATOR_IDLE_MINUTES * 60
                ):
                    continue
                # In list mode a created PR waits for its review: no timeout.
                if issues is not None and labels.workflow.get(shown[0], {}).get(
                    "bots_follow_up"
                ):
                    continue
                if repo.waiting is not None and repo.waiting(client):
                    touch(entry)
                    say(
                        f"{tag(entry.name)}executor build waits for an agent; "
                        "timer restarted"
                    )
                else:
                    return finish(
                        (timeout_result(labels, shown[0]), shown[0]),
                        shown,
                        entry=entry,
                    )
        return None

    while True:
        if unwatched(entries):  # every entry: no section, not in the issue cache
            return result("unwatched", hit=entries)
        if running(previous):
            touch_running(previous)
            if now() - start >= options.report * 60:
                for build in running(previous):
                    say(f"still {describe(build)}")
                    inspect(build)
                return result("heartbeat")
        # While the GitHub check knows a label, the coordinator timer below applies.
        watched = any(
            r.ok and e.shown and not e.missing for r in repos for e in r.entries
        )
        if not watched and now() - last_active >= options.idle * 60:
            return result(
                "idle", f"; newest {describe(previous[0])}" if previous else ""
            )

        sleep(options.interval)
        try:
            current, asked = list_builds()
            stalled = stalled_build(current)
            failing_since = None
            ended = poll(current, stalled, asked)
            if ended is not None:
                return ended
        except JenkinsError as e:
            # Printed at the first and the last failed poll only, so a short interval
            # doesn't fill the output.
            if failing_since is None:
                failing_since = now()
                say(f"Jenkins error: {e}")
            elif now() - failing_since >= JENKINS_ERROR_MINUTES * 60:
                say(f"Jenkins error: {e}")
                return result("jenkins-error")


def main(argv: list[str] | None = None) -> int:
    """Run the tool.

    Args:
        argv: Command-line arguments (default: sys.argv[1:])

    Returns:
        Exit code, see the module docstring
    """
    parser = argparse.ArgumentParser(description="Watch Jenkins builds.")
    target = parser.add_mutually_exclusive_group()
    target.add_argument(
        "--issue", type=int, help="watch one issue's builds (default: all)"
    )
    target.add_argument(
        "--issues",
        metavar="N|OWNER/REPO#N[,...]",
        help="watch these issues (list mode, also with one entry); only issues in "
        "bot steps or status-10 - a human step returns your-turn at once",
    )
    parser.add_argument(
        "--repo",
        help="coordinator section name (not owner/repo): display-name prefix with "
        "--issue, the repo of bare N with --issues",
    )
    parser.add_argument(
        "--job", help="job or folder path (default: the configured executor job)"
    )
    parser.add_argument(
        "--limit", type=int, default=30, help="newest N builds (default: 30)"
    )
    parser.add_argument(
        "--interval",
        type=jenkins_watch_output.positive_float,
        default=15,
        help="seconds between build listings (default: 15); a running build's log "
        f"is checked every {LOG_CHECK_MINUTES} min",
    )
    parser.add_argument(
        "--idle",
        type=jenkins_watch_output.positive_float,
        default=20,
        help="minutes (default: 20)",
    )
    parser.add_argument(
        "--stall",
        type=jenkins_watch_output.positive_float,
        default=60,
        help="minutes without new log output before a running build counts as stalled (default: 60)",
    )
    parser.add_argument(
        "--report",
        type=jenkins_watch_output.positive_float,
        default=120,
        help="minutes after which a still running build is reported (default: 120)",
    )
    parser.add_argument(
        "--log-dir", type=Path, default=Path(".scratch"), help="(default: .scratch)"
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="only list the newest --limit builds (of --issue), oldest first, then exit",
    )
    parser.add_argument(
        "--inspect",
        type=int,
        nargs="+",
        metavar="N",
        help="only save and scan these builds' logs, then exit",
    )
    parser.add_argument(
        "--watch-only",
        action="store_true",
        help="skip the initial check of the newest build, e.g. right after a retry",
    )
    parser.add_argument(
        "--since",
        type=since_arg,
        metavar="MINUTES|HH:MM[:SS]",
        help="all builds or --issues: first report each issue's unresolved failure of the "
        "last MINUTES or since the local clock time, then watch; replaces the "
        "initial check, also with --watch-only",
    )
    parser.add_argument("--output", type=Path, help="copy stdout to this new file")
    args = parser.parse_args(argv)
    if args.repo and args.issue is None and args.issues is None:
        parser.error("--repo needs --issue or --issues")
    if args.since is not None and (
        args.issue is not None or args.list or args.inspect is not None
    ):
        parser.error(
            "--since works only when watching all builds or --issues "
            "(not with --issue, --list or --inspect)"
        )
    if args.issues is not None and (args.list or args.inspect is not None):
        parser.error("--issues: watch mode only, not with --list or --inspect")
    job = args.job or configured_executor_job()
    if args.inspect is not None and job is None:
        parser.error("--inspect needs --job (no single executor job configured)")

    pattern = issue_pattern(args.issue, args.repo) if args.issue is not None else None
    watch_list: WatchList | None = None
    notes: list[str] = []
    if args.issues is not None:
        try:
            watch_list, notes = setup_issues(args.issues, args.repo, job, Path.cwd())
        except ValueError as e:
            parser.error(str(e))
        pattern = combined_pattern(watch_list.entries)

    with jenkins_watch_output.tee_output(args, parser):
        client = make_client()
        if client is None:
            return 3
        if args.inspect is not None:
            if job is None:  # checked above; narrows job to str
                parser.error(
                    "--inspect needs --job (no single executor job configured)"
                )
            saved = [
                inspect_log(
                    client, job, number, args.log_dir, build_name(client, job, number)
                )[0]
                for number in args.inspect
            ]
            return 0 if all(saved) else 3
        if args.list:
            try:
                builds = client.get_recent_builds(
                    limit=args.limit, path=job, name_pattern=pattern
                )
            except JenkinsError as e:
                print(f"Error: {e}", file=sys.stderr)
                return 3
            for build in reversed(builds):
                print(list_line(build))
            return 0
        options = Options(
            job=job,
            pattern=pattern,
            limit=args.limit,
            interval=args.interval,
            idle=args.idle,
            stall=args.stall,
            report=args.report,
            log_dir=args.log_dir,
            watch_only=args.watch_only,
            issue=args.issue,
            since=args.since,
        )
        try:
            if watch_list is not None:
                for note in notes:
                    say(note)
                result = watch(client, options, issues=watch_list)
            else:
                github, github_note = github_setup(args.issue, args.repo)
                if github_note:
                    say(github_note)
                result = watch(client, options, github=github)
            return 3 if result == "jenkins-error" else 0
        except JenkinsError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 3


if __name__ == "__main__":
    # Logs hold non-ASCII ("→"); a Windows console's cp1252 stdout would raise on them.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    # Library warnings and errors would print after the RESULT: line. Process-global,
    # so here and not in main(): tests calling main() would inherit it.
    logging.disable(logging.ERROR)
    sys.exit(main())
