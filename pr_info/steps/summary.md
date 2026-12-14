# Summary — #496: pylint only in CI, ruff while developing

Propagation of MarcusJellinghaus/mcp_coder#1860 (PR mcp_coder#1880) to this repo.
Toolkit side: MarcusJellinghaus/mcp-tools-py#335 removes pylint from `check@quick` / `check@standard`.

## Design change

| Before | After |
|--------|-------|
| ruff selects two single pylint-port codes (`PLW1510`, `PLE2502`) | ruff selects the whole `PLE` and `PLW` categories (not `PL`: it would enable `PLR`) |
| pylint `W0603` global-statement suppressed per site with `# pylint: disable=` | pylint `W0603` disabled in config ("owned by ruff PLW0603"); each site carries `# noqa: PLW0603  # <reason>` |
| CI pylint runs serially | CI pylint runs with `--jobs 0` (runners aren't shared) |
| Rules text has agents run pylint locally | pylint runs in CI only; locally only when CI reports a finding or the issue or the user asks |

During development, ruff now covers pylint's error and warning checks, and pylint stays the full gate in CI (`push-checks`).
No runtime behaviour changes. The source edits only touch suppression comments and rename one loop variable.

Measured with `run_ruff_check(select=["PLE", "PLW"], target_directories=["src", "tests", "tools"])`. These are the 6 hits, all in `src`:

- `PLW0603` ×5: `_ssl.py` (`_activated`), `github_operations/_client.py` (`_warned_missing`),
  `github_operations/_network.py` (`_LOGGED` ×2), `traffic_log.py` (`_command`).
- `PLW2901` ×1: `file_tools/tree_listing.py` (`file_path` reassigned in its own `for` loop).

The module-level state stays. Tests reset or monkeypatch each of these globals, and `_ssl._activated` has to stay a plain
flag, not a `functools.cache`: if `inject_into_ssl()` fails, a later call must retry.

## Files modified

| File | Step | Change |
|------|------|--------|
| `pyproject.toml` | 1 | ruff `select` gets `PLE`/`PLW`; pylint disables `W0603`; jenkins_watch comment reworded |
| `src/mcp_workspace/_ssl.py` | 1 | pragma → `noqa: PLW0603` |
| `src/mcp_workspace/github_operations/_client.py` | 1 | pragma → `noqa: PLW0603` |
| `src/mcp_workspace/github_operations/_network.py` | 1 | 2 pragmas → `noqa: PLW0603` |
| `src/mcp_workspace/traffic_log.py` | 1 | pragma → `noqa: PLW0603` |
| `src/mcp_workspace/file_tools/tree_listing.py` | 1 | loop variable renamed |
| `.github/workflows/ci.yml` | 2 | pylint command gets `--jobs 0` |
| `.claude/CLAUDE.md` | 3 | pylint rule text |
| `docs/processes-prompts/refactoring-guide.md` | 3 | `run_pylint_check` → `run_ruff_check` |
| `.claude/skills/rebase/SKILL.md` | 3 | allowed tool `run_pylint_check` → `run_ruff_check` |
| `.claude/knowledge_base/python.md` | 3 | replaced by mcp_coder `main`'s copy |

No files or modules are created, and no tests are added. No test covers the ruff `select` list, the `ci.yml`
layout or the CLAUDE.md text. In step 1, the failing "test" is ruff itself: the 6 findings must reach zero.

## Out of scope (unchanged on purpose)

- `tools/run_all_checks.sh` / `.bat` and `docs/ARCHITECTURE.md`. They describe a script a person runs to mirror
  CI, not an agent gate.
- The other agents' and skills' `run_pylint_check` allowed-tools entries. pylint stays allowed when CI reports a finding or
  someone asks for it.
- `CONTRIBUTING.md` and `README.md`: pylint is still the project's linter in CI.

## Steps

1. ruff `PLE`/`PLW` + pylint `W0603` off + fix the 6 hits, plus the reworded jenkins_watch comment in `pyproject.toml`. The rules and fixes go in one commit: once mcp-tools-py#335 is in, the ruff gate fails on any finding.
2. CI pylint `--jobs 0`.
3. Rules text: CLAUDE.md, refactoring guide, rebase skill, python.md.
