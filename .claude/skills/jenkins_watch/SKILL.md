---
description: Follow an issue's (or all) mcp-coder Jenkins builds until something needs a look, then analyse it
argument-hint: "[issue number] [repo: section name or owner/repo, default from the git remote] [--since <minutes|HH:MM[:SS]>]"
allowed-tools:
  - "Bash(mcp-coder watch *)"
  - "Bash(tools/jenkins_watch.sh *)"
  - TaskStop
  - mcp__mcp-workspace__read_file
  - mcp__mcp-workspace__search_files
  - mcp__mcp-workspace__github_issue_view
  - mcp__mcp-workspace__delete_directory
---

# Jenkins Watch

Follows mcp-coder's automated workflow on Jenkins (create-plan, review-plan, implement, create-pr, ...) and comes back only when something needs a look. The polling is done by the watcher, `mcp-coder watch` (the installed tool env), not by you. A Monitor on `mcp-coder watch --follow` reports each new build, status change and `RESULT:` in the chat. Each event is a model turn over the whole conversation, so only event lines reach the chat; the log-scan lines stay in the file.

**Arguments:** `$ARGUMENTS` — an issue number and optionally the repo: a `[coordinator.repos.<x>]` section name or `owner/repo` (`--repo` accepts both). No repo → leave `--repo` out: `mcp-coder watch` takes the repo from the git remote of the current folder. The repo needs a `[coordinator.repos.<x>]` section with `repo_url` and `executor_job_path`, and Jenkins must be configured, both in the user config; otherwise the watcher exits 2 (config) or 3 (Jenkins). No issue: watch all builds of the configured repos' executor jobs. `--since <minutes|HH:MM[:SS]>` (all builds only): first report the unresolved failures from that window.

## Rules

- **Approval before any GitHub write:** status labels, `blocked` / `wait`, comments, new issues. Propose first, then wait.
- Don't read whole console logs yourself. They are long; the watcher saves them and the analysis subagent reads the relevant lines.
- **Run folder:** the watcher's logs go to one folder per watch, `.scratch/jenkins_watch_<issue or all>_<date>/` (e.g. `.scratch/jenkins_watch_1490_2026-11-27/`). Pass it as `--log-dir` to every watcher command that saves logs (the watch, `--watch-only`, `--inspect`); restarts within one watch reuse it. The watcher creates it. It also holds `watch_<n>.out` (one per watcher run, the copy of its stdout) and its `watch_<n>.out.cursor` (the follower's read position). Other sessions may share `.scratch/`: never write the logs anywhere else, and never delete anything there but this folder.
- Background: `docs/processes-prompts/development-process.md` (labels, steps) and `docs/processes-prompts/processes/failure-handling.md` (failure labels, retry labels) in the mcp-coder repository, via `read_file`.

## Loop

1. **Start the watcher in the background and arm a Monitor.** Every start and restart goes through this step: "restart the watcher" below always means step 1, with a new n and a new Monitor.
   1. Stop the armed Monitor, if any: `TaskStop` with the latest Monitor task id.
   2. Pick n: `search_files(glob="<run folder>/watch_*.out")`. n = highest number + 1, 1 if none. Compare the numbers numerically: string order puts `watch_10.out` before `watch_2.out`.
   3. Start the watcher in the background (`run_in_background: true`) with `--output <run folder>/watch_<n>.out`, and wait for its completion notice. Don't poll its output or sleep.

      ```bash
      mcp-coder watch --issue <N> [--repo <repo>] --log-dir <run folder> --output <run folder>/watch_<n>.out
      mcp-coder watch --since <value> --log-dir <run folder> --output <run folder>/watch_<n>.out   # all builds
      ```

      **Fallback** (only in the mcp-coder repository, until #1878): the same options with `tools/jenkins_watch.sh` (the old watcher), and `tools/jenkins_watch_follow.sh <file>` as the Monitor command in step 1.4. A stale project `.venv` matters only for this fallback; `mcp-coder watch` runs from the installed tool env. `tools/jenkins_watch.sh` (the fallback and its `--list` / `--inspect`) takes only a coordinator section name for `--repo`, and without `--repo` it does no GitHub check. So the fallback watch and `--list` always pass `--repo <section name>`: the repo argument when it is a section name; when the user gave `owner/repo` or no repo, ask the user for the section name before running them. `--inspect` runs without `--issue` and never gets `--repo`: `tools/jenkins_watch.sh` rejects `--repo` without `--issue`, `--issues` or `--epic` (exit 2).

      **All builds, `--since`:** the first start uses `--since` from the arguments (none given → leave it out). **Every** restart passes `--since <listed>`, the `listed` time from the `RESULT:` line of the run that just ended (`; listed HH:MM:SS`): after `heartbeat`, `idle`, a dropped `unstable`, a fix or an analysis alike. No `--watch-only` is needed: builds still running at the listing are reported when they finish, and a reported build usually ended before `listed`, so it isn't reported again. `listed` has whole-second precision, so a build that ended in the same second as the listing, or during the listing call, can come back as `unresolved` after the restart: at worst a duplicate analysis, never a missed failure. A run that ends without a `RESULT:` line (a crash, or a start-check error) has no `listed` → no automatic restart; report it as before. Issue-mode restarts are unchanged.

   4. Load `Monitor` via ToolSearch and arm it: command `mcp-coder watch --follow <run folder>/watch_<n>.out`, `timeout_ms` 1800000. The follower starts in about 5 s; its cursor loses no line, it only delays it. The follower ends itself (exit 3) after 35 min without a new line (`IDLE_LIMIT_SECONDS` in `mcp_coder.utils.watch_follow`): keep that above this `timeout_ms` and change both together. Remember its task id as the latest.
   5. **Exit 2, file exists.** The watcher exits 2 with `--output: … exists` when the file already exists (another session watches the same issue on the same date). The message is on stderr, so the completion notice may show only the exit code: on any exit 2, read the background task output with native `Read` (as step 2 does for stderr-only endings, with CLAUDE.md's justification). It holds `--output: … exists` → `TaskStop` that Monitor and go back to step 1.2 for a new n. `--output` is the last start check (after the token, config and Jenkins checks), so any other exit 2 can also be no GitHub token, a config problem, an entry not in the issue cache, or an old tool env → step 2. Don't delete or touch the other session's files (`watch_<n>.out`, its `.cursor`). Our Monitor may already have advanced that shared `.cursor`: tell the user in one line that the other session's follower may have skipped lines and that they should check that session.

   It first checks the current state: it prints the running builds, else the newest build, and if that one ended badly it exits at once with `problem`. It then applies the label rule to the issue's status label, so it also exits at once when the next step is already yours (`your-turn`) or the issue is done. Only if nothing needs a look does it wait. After your part — plan approved, review done, retry label set — start it with `--watch-only`: the old build and label are still the newest until the coordinator starts the new build. With `--since` (all builds), the look-back replaces this start check: it reports each issue whose newest build in the window ended badly and exits with `unresolved <n>`, else it keeps watching; running builds are reported when they finish.

   With `--issue` it also reads the issue's labels from GitHub. A missing GitHub token, a repo without a complete `[coordinator.repos.*]` section, or an issue not in the issue cache ends the watch with exit 2 at start. A GitHub read that fails later prints `GitHub check failed: <error>; watching the builds only` once (and `GitHub check works again` when it recovers); the watch goes on, label results wait for the next good read. The label rule, from `labels.json`: closed → `done`; `blocked` / `wait` → `your-turn`; a merged label → `done`; several status labels → `your-turn`; a label a bot picks up or works on, and `status-10:pr-created` (prints `PR created`), keep watching; anything else → `your-turn`, after a `next:` line with the commands `labels.json` suggests. A bot label is checked after each read by the hub's rule: `stuck` when it disagrees with its builds — a busy label with no build of its step running or queued ~3 min after the label was first seen, or the step's build ended and the label did not move on. An executor build waiting for an agent counts as the step's build queued. A pickup label waiting for its build prints a `waiting:` line once per change of its cause (a queue depth or busy count alone prints nothing) — `waiting: nothing running or queued`, `waiting: executors busy <b>/<l>[; queue: <n>]` or `waiting: queue: <n>`, with `; Launch bot off: dispatch only by the scheduled job` appended when that repo's launch bot is off, ending `; waiting since HH:MM` — and never ends as `stuck`; it does not hold the watch, so it can end `idle`. The 10-min quiet limit (the coordinator's interval, instead of `--idle`) stays only for `status-10` (ends `your-turn`); an executor build waiting for an agent restarts it. Watching all builds, only a failure label in a build's log ends the watch (`your-turn`).

   Defaults: `--idle 20` min, `--stall 60` min, `--report 120` min. The polls are cheap and print nothing unless something changed, except in epic mode, which prints a `still watching` line after 25 min without a line (no `EVENT:`, nothing to act on). A running build is fine as long as its console log grows; long implementations (two hours and more) are normal. Jenkins must fail every poll for 5 min before the watch ends with `jenkins-error`. It prints each new build and status change. Only a failed build (`failure`, `unstable`, `aborted`) gets its log saved to `<run folder>/jenkins_log_<issue>_<step>_<build>_<date>_<time>.txt` and scanned: the command section's line range (between `command execution ===` and `archive after execution ===`), counts of errors, deciding lines and warnings, the last label change (`label: status-17i:code-reviewing → status-07:code-review`), and the first 25 matches with line numbers. Errors and deciding lines (`Error:`, the handoff `Reason:`) are printed in full, warnings cut at 200 characters. A stalled build saves its last 20 lines (`  log: <path> (last 20 lines, not scanned)`). Successful, heartbeat and start-check builds get no log.

   **Notices while the watch runs:**

   | Notice | Action |
   |---|---|
   | Monitor event (one or more lines) | One short line to the user, no tool calls. A label change prints once: the log-scan `  label: a → b` line, or the timestamped `label:` line when the log did not announce it |
   | Monitor expired (also the 10-min cap under `-p`) | Re-arm: same command, new task id |
   | Follower exit 0 (after `RESULT:`) | Nothing; wait for the completion notice |
   | Follower non-zero exit | Exit 2 with `unrecognized arguments: --follow` (or `invalid choice: 'watch'`) → the installed mcp-coder is too old: tell the user to update it (`mcp-coder install <tool env> --source git`, or their usual update); don't re-arm. Otherwise re-arm once. A second non-zero exit in a row → stop re-arming, tell the user in one line |
   | Follower exit 3 (no reader left, or no new line for 35 min) | As a non-zero exit: re-arm once |
   | Monitor stopped for too many events | Don't re-arm; tell the user in one line |
   | Watcher completion notice, exit 2 | Read the background task output with native `Read` (stderr; as in step 2). It holds `--output: … exists` → `TaskStop` the Monitor → back to step 1 with a new n (step 1.5). Otherwise (no token, config, not in the issue cache, old tool env) → next row |
   | Any other watcher completion notice | `TaskStop` the Monitor if still armed → step 2 |

   - Act on a Monitor end notice only if its task id is the latest armed one; ignore end notices of Monitors you stopped.
   - One follower at a time.
   - The completion notice always leads to step 2, whatever the Monitor did — except the `--output: … exists` exit 2, which goes back to step 1.

2. **Read the watcher's output:** `<run folder>/watch_<n>.out` of the current run, with `read_file`, and act on its `RESULT:` line. No `RESULT:` line means a stderr-only ending: take the cause from the completion notice or the background task output. That output lies outside the project, so use native `Read` with CLAUDE.md's justification. Stderr-only endings:
   - exit 2 other than `--output: … exists` (step 1.5 handles that one): no GitHub token, a config problem, or an entry not in the issue cache (this one after `watch_<n>.out` already has `label:` lines); `invalid choice` / `unrecognized arguments` → old tool env: tell the user to update the installed mcp-coder;
   - exit 3 with "Jenkins not configured";
   - a crash: `mcp-coder watch: crashed: <exc>`, exit 1, no traceback.

   The exit code is 0 for every `RESULT:`, `your-turn`, `done` and `stuck` included, except `jenkins-error` (3). Watching all builds, every restart below uses `--since <listed>` instead of `--watch-only` (step 1).

   | `RESULT:` | Action |
   |---|---|
   | `your-turn <label>` | `github_issue_view` the issue with comments. Report the label, the failure comment if there is one, and the commands from the `next:` line |
   | `done <label or closed>` | Report: merged or closed. Clean up (step 5) |
   | `stuck <label> (<reason>)` | The bot label disagrees with its builds (the reason says how: no build of its step running, or the step's build ended and the label did not move on). Report the label and the reason; suggest checking the coordinator job and the step's last build |
   | `idle` | `github_issue_view` the issue and apply the label rule (step 1): label a bot picks up or works on, without `blocked` / `wait` → restart the watcher (step 1); otherwise report: done, or what you need to do next. A pickup label (`bot_pickup`, the watch printed `waiting: …`) that ends `idle` twice in a row with the same label (from your own `github_issue_view`; `RESULT: idle` names no label) → report it with the last `waiting:` line instead of restarting |
   | `problem` | Analyse (step 3). For `unstable`: if the `label:` line shows the label moved on as expected, it was a warning only → mention it. With a label a bot picks up or works on, restart the watcher with `--watch-only` (without it, the same build is reported again) |
   | `stalled` | A running build wrote no log output for `--stall` minutes. Its last 20 lines are saved (`log:` line) → analyse (step 3), then report |
   | `jenkins-error` | Report. Suggest `mcp-coder verify` (JENKINS sections) |
   | `heartbeat` | Still running, log still growing. Tell the user in one or two lines (step, how long), then restart with `--watch-only` |
   | `unresolved <n>` | All builds with `--since`: list the issues from the `unresolved …` lines, then analyse each (step 3) or ask the user which. `tools/jenkins_watch.sh --inspect <build> --job <job_path> --log-dir <run folder>` (only in the mcp-coder repository), with the job path from the `unresolved` line, saves and scans the log. The `unstable` rule above (a warning only if the label moved on) applies, so each `unstable` finding needs that `--inspect` before the rule can drop it |

3. **Analyse a problem.**
   - Read the failure comment on the issue first (`github_issue_view` with comments: Category / Stage / Error). It often settles the cause.
   - Otherwise start a subagent (`general-purpose`) to read the log. Give it the log path (the watcher's `log:` line), the command-section line range and the matches the watcher printed, and ask for: the cause in two or three sentences, with the deciding log lines quoted by line number; whether it is transient or needs a fix; the fix. Tell it to read only the command section with `read_file(start_line, end_line)`, and more only if the section does not explain the failure.
   - More logs (only in the mcp-coder repository; not part of `mcp-coder watch`, #1878 moves them): `tools/jenkins_watch.sh --list --issue <N> --repo <section name>` lists the issue's builds (start, duration, status, number, step), oldest first; the section name as in the Fallback line of step 1.3 (ask the user when the repo argument was `owner/repo` or missing). `tools/jenkins_watch.sh --inspect <build> [<build> ...] --log-dir <run folder>` saves and scans those builds, also a running one (its log so far).

4. **Report** to the user: issue, build, step, result, cause, and a proposal: the fix, then the retry label from `failure-handling.md` (set with `github_issue_set_status` only after approval). After the fix and retry, offer to restart the watcher (step 1) with `--watch-only`.

5. **Clean up** when the watch ends: `TaskStop` the Monitor if still armed (Windows may hold the file open), then delete the run folder with `delete_directory(<run folder>, recursive=True)`. Never delete `.scratch/` itself or files by pattern.
