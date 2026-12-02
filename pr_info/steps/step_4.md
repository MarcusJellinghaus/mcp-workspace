# Step 4 — Documentation

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_4.md`)
only. Steps 1–3 are done. Documentation only — no code changes. Keep each edit to the
lines named below; follow the writing style in `.claude/CLAUDE.md`. Run pylint, pytest
(`extra_args=["-n", "auto"]`) and mypy to confirm nothing broke. Run `run_format_code`,
then make exactly one commit for this step.

## WHERE / WHAT

| File | Change |
|------|--------|
| `README.md` line 22 | Network sentence: add `git_branch(update=True)` (fetches the workspace's `origin`) to the tools that reach the network. |
| `README.md` tool table, `git_branch` row | "Switches to a branch, or creates one from HEAD or a local/`origin/` base; `update=True` fetches origin first and fast-forwards the branch (modifies the repository)". Example: "Switch to main and update it from origin". Drop "never fetches". |
| `SECURITY.md` git write tools list | Replace "They never fetch." with: only `git_branch(update=True)` fetches (`git fetch --prune origin`), then only fast-forwards the checked-out branch to `origin/<branch>`: no merge commit, rebase, force or push. |
| `SECURITY.md` Credentials | Add `git_branch(update=True)`'s fetch output to the list of scrubbed outputs. |
| `SECURITY.md` Out of scope | Add to the network bullet (or a new bullet next to it): `git_branch(update=True)` fetching the workspace's `origin` over the network. |
| `docs/LIBRARY_USE.md` line 57 | `workspace.git` pushes, runs `ls-remote`, fetches `origin` for `git_branch(update=True)`, and `git_branch_delete` calls the GitHub API. |
| `docs/ARCHITECTURE.md` `origin_fetch.py` bullet | One sentence: it also provides `fetch_origin_pruned` (one attempt, `--prune`, default timeout) for `git_branch(update=True)`; the fast-forward is `branches.fast_forward_current_branch`. |
| `.claude/CLAUDE.md` tool mapping | Row `Create / switch branch` → `Create / switch / update branch`. |
| `tests/LLM_Test.md` Test 5.1 | After step 7 insert: `git_branch(name="<orig>", update=True)` — expect `Already on <orig>; ` followed by `updated <sha7>..<sha7> (<n> commits)`, `already up to date` (optionally with local commits) or `no origin/<orig>, not updated`. Renumber the following steps. Adjust the section intro: the tools now fetch with `update=True` (still nothing pushed). |
| `docs/release-notes.md` top | New section `## Next minor release — git_branch update=True (#441)` with bullets below. |

Release-note bullets:
- `git_branch(name, update=True)`: fetches `origin` with `--prune`, switches, then fast-forwards the branch to `origin/<name>` (never merges, rebases, forces or pushes). One line per outcome; a refused update after a switch is `Error: switched to <name>, but not updated: <reason>`. With `create=True` it only fetches first.
- A branch that exists only on GitHub no longer needs a separate fetch before `git_branch(name, update=True)`.
- New library API: `fast_forward_current_branch(project_dir) -> FastForwardResult` (`git_operations.branches`, non-fetching), `fetch_origin_pruned(path) -> GitOutput` (`git_operations.origin_fetch`).
- `switch_branch`'s not-found message now points to `git_branch(update=True)` instead of "run git fetch first".
- Needs git 2.27+ for `merge --no-autostash`.

## HOW / ALGORITHM / DATA

Not applicable (documentation only). Verify that no remaining doc says `git_branch`
never fetches: `search_files(pattern="never fetch", glob="*.md")` and check each hit
that refers to `git_branch` or the git write tools.
