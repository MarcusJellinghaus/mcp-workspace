# Watcher epic and list mode

The epic-mode (`--epic`) and list-mode (`--issues`) lines of `mcp-coder watch`, and `/epic_run`'s list-mode rules. `/jenkins_watch`'s result table covers only one issue or all builds; its watcher mechanics (run folder, n, Monitor, reading the output) apply unchanged — except epic mode: its own run folder (`SKILL.md`, "Start"), no `--log-dir`, `--watch-only` or `--since`, no restarts. "Notes" and "Exit codes" apply to both modes.

## Epic mode

- `--epic <epic>`: the watcher derives the run set (linked sub-issues, `owner/repo#N` refs under the epic's `## Children in other repos`, `added` in `run.toml`), ranks the work and writes `status.md`; members join and leave as entries without a restart. Entries of the epic's repo are named bare `N`, others `owner/repo#N`. Formats and rules: section "Run folder" of `docs/hub/watch-contract.md` in the mcp-coder repository.
- A per-entry result doesn't end the watch: it prints `EVENT: <name> <entry>[ <detail>][; listed HH:MM:SS]`, once per entry state (label and newest build). Decision events print once per state change; each start re-sends the current state; held members get none.

| `EVENT:` | Action |
|---|---|
| `analyse`, `final-round`, `close-blocker`, `merge`, `outside-blocker`, `nothing-left` | Decision events: `SKILL.md`, "Events" |
| `your-turn <entry>[ <detail>]` | As the matching `your-turn` row in "Results", without a restart. A merged PR shows as `your-turn <entry> status-10:pr-created (no open PR)` → the merged-PR lookup row |
| `done <entry>` | As the `done` row in "Results", without a restart |
| `stuck <entry>` | As `RESULT: stuck`, without a restart |
| `problem <entry>` | As `RESULT: problem`, without a restart |
| `stalled <entry>` | As `RESULT: stalled`, without a restart; every stalled build gets its own event |
| `waiting <entry> <label> (<reason>)` | The entry waited `--idle` minutes at a pickup label, on fresh build data. The reason is `waiting: nothing running or queued`, `waiting: executors busy <b>/<l>[; queue: <n>]` or `waiting: queue: <n>`. Busy or queue → one line (capacity, not a fault). `nothing running or queued` → stop and report with the reason (`SKILL.md`, "Stops that need the user", waiting pickup label). Replaces the "same pickup label ending `idle` twice" rule in epic mode |
| `heartbeat <entry>` | A build runs longer than `--report` minutes → one line |

| Line | Action |
|---|---|
| `Jenkins error: <error>` | One line |
| `jenkins-down: <error>` | Jenkins failed for 5 min; the watch goes on → one line |
| `jenkins-back` | Nothing |
| `still watching` | Nothing beyond the one short line |
| `note: epic #N: no sub-issues found …` | Report; the watch keeps running. The variant naming missing `sub_issues` / `parent` fields → the watcher's env needs a newer mcp-workspace; stop |
| `note: <entry>: <reason>; watched, not offered` | Report (an outside blocker or other-repo child the run doesn't offer) |
| `note: run.toml: <error>; keeping the last good values` | Fix `run.toml` (`SKILL.md`, "`run.toml`") |

- Only `RESULT: done <epic>` (the epic closed, or every unheld member finished) ends the watch; exit 0. Epic mode prints no `jenkins-error`, `idle` or `heartbeat` result.

## List mode

`SKILL.md`'s shared sections apply, with these rules in place of its "Epic mode" section and its `run.toml`, `status.md` and decision-event rules:

- Where `SKILL.md` reads or writes a `run.toml` field (`held`, `merge`, `merge_self`, `handoffs_done`), list mode uses the journal lines ("Journal"), read back on resume.
- Where it takes a readiness or a row from `status.md` or a `merge` event, list mode uses its own status table ("Status table").
- Where it acts on a decision event, list mode uses the work picker and the checks under "Work order and work picker".

### Epic-only

Not applied in list mode: the `Epic` ignore label and assignment ("Flow"), the merge-first text ("Merging"), the offer to close the epic at "End", "untrusted GitHub text on the epic" and "closing the epic" under "Stops that need the user", and the epic in "Untrusted epic, …" under "Trusted authors".

### Start and resume

- **Run key:** `list<first entry>`, with `/` and `#` of the first entry replaced by `_` (`owner/repo#470` → `listowner_repo_470`). The first entry is that of the starting list, as recorded in the journal's `list` line; `add` and `drop` don't change the key. On resume the first entry passed sets the run key and so which journal, Bash log and run folder are found: a list re-ordered with the same first entry finds them, a different first entry starts a new run. On resume the user passes the same first entry.
- **Run folder:** `.scratch/jenkins_watch_<run key>_<start date>/`; the date doesn't roll over. Pass it as `--log-dir` (`/jenkins_watch`). Deleted as in `SKILL.md`, "Watching", "Cleanup".
- **Journal:** all of the run key's dated `<run key>_<date>.md` journals, oldest first, are read at start and resume; the latest line wins; `<run key>_bash_commands.md` is not one of them. Lines read back (`#N` = the run key where no issue applies):
  - the list: `list N,N,...` at the start; `add <entry>` / `drop <entry>` (`N` or `owner/repo#N`) only when the user changes the list. Issues created during the run join only on the user's word. The journal's list wins: a passed list that differs → say so in one line, the user can `add` / `drop`;
  - `hold` / `release` (the held set);
  - `merge on` / `merge off`, also the answer to the start question (the latest line wins);
  - `merge-self #N`;
  - each clear-cut hand-off (a fix, or a `status-08` promotion without one) as `HH:MM | #N | clear-cut fix | <hand-off kind: status-04, status-07 or the failure label>`; the count per sub-issue per kind comes from these lines;
  - the answer for an issue the run created: `add <entry>` / `skip <entry>`.
- `SKILL.md`'s "Config" runs after reading the journals and before the first status table; the config line is not read back.
- Start and resume are the same: the status table comes from GitHub, the state above from the journals; the first watcher start uses `--watch-only`.

### Work order and work picker

- Work order: the list order. There is no `order="work"` read, no `blocks` column and no other-repo children from an epic's text.
- **Lanes:** as `SKILL.md`, "Lanes", without the lane rule.
- **Work picker:** skip finished and held sub-issues, take the highest kind, and within it the first sub-issue in list order:
  1. a released `status-01b` sub-issue (its `blocked_by_open` count is 0: no open blocker on its `Blocked by:` line) → its final round in a free lane (`SKILL.md`, "Analysis");
  2. a human step that blocks the bots (failure label, `status-17f-tasks`, a clear-cut hand-off, a PR-triage step) → run it ("Per sub-issue");
  3. an unanalysed `status-01` sub-issue without an open question to the user → early analysis in a free lane.

  A pending branch step overrides this order ("Branches"). No lane free → wait for the next event. After a branch step, resume the work picker.
- **Merged blocker still open:** a waiting `status-01b` sub-issue has at least one open blocker, and every open blocker is at `status-99:merged` → the stop of that name.
- **On each event:** rebuild the table, act, run the work picker, rebuild the watch list ("Watch list"). Every unheld sub-issue finished → "End". No lane running, no branch step pending and no sub-issue at a bot step or `status-10` in the status table, but unheld sub-issues still unfinished (e.g. natively blocked by a held sub-issue, or by a blocker the run doesn't move forward) → the "Nothing left to run" stop: report each waiting sub-issue with its open blockers.
- **Issues the run creates:** the question is asked for every one ("add #N to the run? yes / no"). Yes → the `add <entry>` line is the list change. No → `skip <entry>`; it stays a native blocker only, watched as a related issue.

### Status table

- Columns: issue | state | status label | branch / PR, optionally blocked by. A held sub-issue shows `held` in `state`; a `merge-self` sub-issue shows `merge-self` there.
- Show it at start and after each event, rebuilt from GitHub each time: `github_issue_view(include_comments=False, include_linked_branches=True)` per open sub-issue; from `status-10` on, `check_branch_status(issue=N, ci_timeout=0)` (`reference_name` for another repo's child) for the branch / PR column and the readiness state shown in the ready-to-merge stop (not a merge gate; none when the lookup fails).
- Sub-issues at a human step are re-read on each event and at each watcher start.
- **Event:** a watcher `RESULT:` line, a finished step, a lane's approval returning, a user message, or the follower's `<entry> PR created` line. An `epic-run-operator` task notification `waiting: …` and all other Monitor lines → one short line, no tool calls.
- A `PR created` line or a `status-10` row → `SKILL.md`, "Merging": `merge-pr` on the first `status-10` sighting of an issue in the session, or the ready-to-merge stop; no other ready-to-merge message. Not on every `PR created` line: the watcher repeats it on each restart.

### Watch list

- The watcher with `--issues` on the open listed issues at a bot step or at `status-10` (an open `status-99:merged` one is not listed), plus the related issues. Entries are `N` or `owner/repo#N`, comma-separated.
- **Related issues:** open native blockers of the listed issues that aren't part of the run, issues the user skipped at "Issues the run creates", and issues the user names. Read them from the `Blocked by:` lines of the status table's reads; add them to `--issues` at each watcher start, so the run sees their progress without being told. The run doesn't analyse, approve or merge them; a related issue at `status-10` → one line per issue per session — "#R holds up #X; its PR is ready" — the user merges it or adds it to the run.
- Rebuild the watch list on every event. Restart the watcher (`/jenkins_watch` step 1) if the list isn't empty and it differs from the running watcher's list (e.g. an issue moved onto a bot step by an approval or a retry label), or after a `RESULT:` line, a crash or a session resume; a list that goes from empty to non-empty starts a watcher. A `PR created` line alone leaves the list unchanged, so it never restarts the watcher: each new watcher prints that line again.
- Back on `main` after a branch step: rebuild the watch list and restart or start the watcher as above.
- The watch ends at the first entry's result. Restart the watcher with the list rebuilt from the status table, including the entry just acted on.
- `status-10` never times out in list mode; the watch keeps watching it. Its PR reads give `your-turn <entry> status-10:pr-created (no open PR)` when the PR merged or closed, or `(PR lookup ambiguous)` when several branches or open PRs match.
- Empty list (only human steps): don't start the watcher. Only a user message or a restart of `/epic_run` triggers the re-read.
- No restart after a fast-forward of `main`. One watcher at a time: `TaskStop` the watcher task and its Monitor before a restart and before deleting the run folder. A restart never stops a running operator `merge` task.
- Resume: `--since <listed>` from the last `RESULT:` line if it is under ~23 h old (combinable with `--watch-only`), else `--watch-only` alone.

## Results

List mode. Per-entry results name the entries as passed: `RESULT: <name> <entries>[ <detail>]; listed HH:MM:SS`. `heartbeat`, `idle` and `jenkins-error` name none.

| `RESULT:` | Meaning | Action |
|---|---|---|
| `your-turn <entries>` | The next step is a human's | As `SKILL.md` "Per sub-issue": run the step, or stop where "Stops that need the user" says so (`status-04`, `status-07`, failure labels, unless the hand-off is clear-cut) |
| `your-turn <entry> status-10:pr-created (no open PR)` | No open PR: merged or closed before, between or during runs | Merged-PR lookup (`SKILL.md`): merged → after-merge handling for its base; issue still open (non-default base, or no `Closes #N`) → set `status-99:merged` through `epic-run-operator` (`status`, `from_status="status-10:pr-created"`, `reference_name` for another repo's issue); ignored when the session's own `merge-pr` already merged that PR (`SKILL.md`, Merging). Not merged, or not found → stop and ask |
| `your-turn <entry> status-10:pr-created (PR lookup ambiguous)` | Several branches or open PRs for the issue | Stop and ask |
| `done <entries>` | Closed, or a merged label | After-merge handling |
| `stuck <entries>` | A bot label disagrees with its builds (reason in parentheses, before `; listed`) | Stop (`SKILL.md`, "Stops that need the user") |
| `problem <entries>` | A build ended failure, unstable or aborted | Failure handling |
| `stalled <entries>` | A running build's log stopped growing | Failure handling |
| `unresolved <entries>` | The newest build in the `--since` window failed | Diagnose each named entry |
| `jenkins-error` | Jenkins failed every poll for 5 min | Report; suggest `mcp-coder verify` |
| `idle` | No build ran for `--idle` minutes; a waiting pickup entry (`<entry> waiting: …` line) does not hold the watch | Re-read the entries' labels: a bot label → restart; otherwise act. The same entry at the same pickup label on two `idle` endings in a row → stop (`SKILL.md`, "Stops that need the user", waiting pickup label) instead of restarting. A list of only `status-10` entries can still end `idle` (GitHub reads failing) → restart |
| `heartbeat` | A build still runs, log growing | One line; restart |

## Notes

| Line | Action |
|---|---|
| `GitHub check failed: <error>; watching the builds only` | Report. Label results wait for the next good read; the watch goes on |
| `GitHub check works again` | Nothing |
| Any other `note:` | Report, continue |

## Exit codes

| Exit | Action |
|---|---|
| `2` with `--output … exists` | Pick a new n (as `/jenkins_watch` step 1.5); not a stop |
| Other `2`: bad entry, a bare `N` that can't be resolved, `--repo` naming no valid section, no GitHub token (every mode), an entry in a repo without a `[coordinator.repos.*]` section, an entry not in the issue cache, `--issues` with no entry, `--epic` with `--issues`, `--watch-only`, `--since` or `--log-dir`, an old tool env (`invalid choice` / `unrecognized arguments`: update the installed mcp-coder) | Report, stop |
| `3` with `RESULT: jenkins-error` (list mode) | As that result |
| `3` without `RESULT:`: Jenkins not configured | Report; suggest `mcp-coder verify` |
| `1` without `RESULT:`: `mcp-coder watch: crashed: <exc>` on stderr | Report the background task output, stop |

Start-check errors (token, config, Jenkins, `--output`) come before `watch_<n>.out` exists. The not-in-cache exit 2 comes after it exists: the file holds `label:` lines but no `RESULT:`. In both cases read the background task output (stderr), as `/jenkins_watch` step 2, and `TaskStop` the Monitor: its follower would wait for a `RESULT:` line that never comes.

## `--since`

List mode. Restart with `--since <listed>` from the ended run's `RESULT:` line. No `; listed` suffix (list mode prints it only when a Jenkins snapshot ran) → restart without `--since`. `listed` is whole-second, so a build ending in the same second can come back as `unresolved`: at worst a duplicate analysis, never a missed failure. `--since HH:MM:SS` means the latest past occurrence of that time (last 24 h) → after a pause of more than about 23 h, restart without `--since` and with `--watch-only`.

## `--watch-only`

List mode. First start and resume (no `--since`): use `--watch-only`. Without it, the start check re-reports a handled failure whose retry build hasn't started as `problem`, or acts on a stale log label. The status table rebuilt from GitHub covers the human-step labels.

Restarts after the manager's own status writes use `--since <listed>`. `--watch-only` is optional there: it only delays a human label by about 2 min. The two flags combine.
