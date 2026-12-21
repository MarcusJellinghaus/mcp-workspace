"""PreToolUse allow hook of the epic-run-operator agent.

Allows the agent's MCP write tools and exactly one Bash command, in one of
three shapes:

- ``mcp-coder gh-tool merge-pr <N> > .scratch/merge_pr_<N>.log 2>&1``
- ``mcp-coder gh-tool merge-pr <N> --repo <section>
  > .scratch/merge_pr_<section>_<N>.log 2>&1``
- ``mcp-coder gh-tool merge-pr <N> --repo <owner>/<repo>
  > .scratch/merge_pr_<owner>_<repo>_<N>.log 2>&1``

The output goes to a log file because the agent runs the command in the
background, and a background completion notice carries only the exit code:
the agent reads the result line from the log.

Any other Bash command, a malformed Bash payload included, is denied with a
reason. Without a decision, Claude Code's normal permission handling would
auto-accept a read-only command such as ``echo``, or run one matching an
inherited allow rule. Other tools and unreadable input get no decision. The
allowed tools are never blocked. Every decision is a JSON object on stdout
with exit 0, never exit 2.

Claude Code passes the tool call as JSON on stdin; a decision is a JSON
object on stdout. Stdlib only, so the hook runs in any Python.
"""

from __future__ import annotations

import json
import re
import sys

ALLOWED_TOOLS: frozenset[str] = frozenset(
    {
        "mcp__mcp-workspace__git_branch",
        "mcp__mcp-workspace__git_branch_delete",
        "mcp__mcp-workspace__github_issue_set_status",
    }
)

# Used with ``fullmatch``, not ``match`` with ``$``: ``$`` also accepts a
# trailing newline, which would let a second command through. ``[0-9]``,
# not ``\d``: ``\d`` also accepts non-ASCII digits. The redirect is part of
# the command because a background completion notice carries only the exit
# code; the agent reads the result from the log. ``\1`` ties the log name to
# the issue number (``merge-pr``'s positional argument, not the PR number),
# so one run cannot overwrite another issue's log. The ``--repo`` forms also
# put the section, or the owner and repo names, into the log name, so a
# ``--repo`` run never shares the local ``merge_pr_<N>.log``. (The section
# form and the owner/repo form can coincide, e.g. section ``a_b`` and
# ``a/b``; ``/epic_run`` uses only the owner/repo form.)
# Section names: ASCII letters, digits, ``_`` and ``-``, a leading ``_``
# allowed, no leading ``-``, and no ``.``: dotted names don't resolve through
# the config readers. ASCII classes, not ``\w``, which accepts non-ASCII
# letters. Only the space form ``--repo <value>``, not ``--repo=<value>``.
MERGE_PR: re.Pattern[str] = re.compile(
    r"mcp-coder gh-tool merge-pr ([0-9]+) > \.scratch/merge_pr_\1\.log 2>&1"
)
MERGE_PR_SECTION: re.Pattern[str] = re.compile(
    r"mcp-coder gh-tool merge-pr ([0-9]+) --repo ([A-Za-z0-9_][A-Za-z0-9_-]*)"
    r" > \.scratch/merge_pr_\2_\1\.log 2>&1"
)
MERGE_PR_REPO: re.Pattern[str] = re.compile(
    r"mcp-coder gh-tool merge-pr ([0-9]+)"
    r" --repo ([A-Za-z0-9][A-Za-z0-9._-]*)/([A-Za-z0-9][A-Za-z0-9._-]*)"
    r" > \.scratch/merge_pr_\2_\3_\1\.log 2>&1"
)
MERGE_PR_PATTERNS: tuple[re.Pattern[str], ...] = (
    MERGE_PR,
    MERGE_PR_SECTION,
    MERGE_PR_REPO,
)

ALLOW: dict[str, object] = {
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "allow",
    }
}

DENY: dict[str, object] = {
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            "epic-run-operator may run only the merge-pr command of its launch prompt"
        ),
    }
}


def decide(payload: object) -> dict[str, object] | None:
    """Return the decision for a hook payload, or None to abstain.

    Args:
        payload: The decoded hook input.

    Returns:
        ``ALLOW`` for an allowed MCP tool or one of the exact redirected
        ``merge-pr`` Bash commands; ``DENY`` for any other Bash payload,
        a malformed one included; else None.
    """
    if not isinstance(payload, dict):
        return None
    tool_name = payload.get("tool_name")
    if tool_name in ALLOWED_TOOLS:
        return ALLOW
    if tool_name != "Bash":
        return None
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if isinstance(command, str) and any(
        pattern.fullmatch(command) for pattern in MERGE_PR_PATTERNS
    ):
        return ALLOW
    return DENY


def main() -> int:
    """Read the hook payload from stdin and print the decision, if any.

    Returns:
        Always 0: a deny is a JSON decision on stdout, not exit 2.
    """
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 0
    decision = decide(payload)
    if decision is not None:
        sys.stdout.write(json.dumps(decision))
    return 0


if __name__ == "__main__":
    sys.exit(main())
