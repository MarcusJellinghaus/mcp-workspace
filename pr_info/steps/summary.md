# Summary — #513 test@unattended: list github_integration as an external marker

Part of MarcusJellinghaus/mcp_coder#1945 (test-tiers epic). Relies on the
`external-markers` key from MarcusJellinghaus/mcp-tools-py#344 (merged via PR #348).

## Goal

`test@unattended` must stop selecting `github_integration` tests. They call live
GitHub whenever a token is available, and `[github] token` in
`~/.mcp_coder/config.toml` supplies one on any machine running mcp-coder.

## Architectural / design changes

- **Config only. No Python source or test code changes.**
- New table `[tool.mcp-coder.toolkit.mcp-tools-py]` in `pyproject.toml` with
  `external-markers = ["github_integration"]`.
  - Read by the mcp-coder toolkit (mcp-tools-py) only: `test@unattended`,
    `verify("test")`, `check_instructions.unattended`. The MCP tools ignore it.
  - The list **replaces** mcp-tools-py's six built-in defaults. None of those six
    is registered in this repo, so dropping them changes nothing. Listing them
    would make `verify` warn "not registered".
  - Each entry becomes a `not <name>` filter on every `test@unattended` group.
    `check_instructions.unattended` will now show `markers=["not github_integration"]`
    (expected).
  - Distinct from the existing `[tool.mcp-tools-py]` table (formatter,
    pytest-timeout). The toolkit doesn't read that table, so the key must not go there.
- Project convention: the "new integration marker" rule in `.claude/CLAUDE.md`
  gains one clause: a marker that needs an external service also goes into
  `external-markers`.

## Unchanged

- `test@quick`: it already excludes every registered `*integration` marker.
- CI `github-integration-tests` job: it runs pytest directly. `.github/workflows/ci.yml`
  is not touched.
- Marker registration (`[tool.pytest.ini_options] markers`), `tests/_guards.py`,
  `tests/README.md`.

## Files modified

| File | Change |
|------|--------|
| `pyproject.toml` | Add `[tool.mcp-coder.toolkit.mcp-tools-py]` with comment + `external-markers` |
| `.claude/CLAUDE.md` | Extend the integration-marker rule with the `external-markers` clause |

No files or folders are created (besides these plan files).

## Steps

1. `step_1.md`: add `external-markers` to `pyproject.toml` and extend the
   integration-marker rule in `.claude/CLAUDE.md` (one commit). Exit check: a
   scratch probe shows `check_instructions.unattended` contains
   `not github_integration`.

## Constraints to respect

- Keep the value a plain list of bare marker names. A non-list, `""` or an
  expression like `"a or b"` makes `test@unattended` return `error`.
- An older installed mcp-tools-py silently ignores the key. Its effect shows in
  `test@unattended`'s group list (e.g. via `mcp-coder rebase`), not in the
  implement gate (`test@quick`) or in `mcp-coder verify` (silent for a valid entry).
