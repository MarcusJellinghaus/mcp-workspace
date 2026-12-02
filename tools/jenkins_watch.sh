#!/usr/bin/env bash
# Watch Jenkins builds until something needs a look. Usage: tools/jenkins_watch.sh [--issue N [--repo NAME] | --issues N|OWNER/REPO#N[,...] [--repo NAME]] [--job PATH] [--watch-only] [--log-dir DIR] [--output FILE] [--since MINUTES|HH:MM[:SS]], or --list [--issue N], or --inspect N [N ...]
# The watcher imports mcp_coder, which lives in the tool env (MCP_CODER_VENV_PATH,
# set by claude.bat / claude.sh), not in this repo's .venv.
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON=""
if [ -n "${MCP_CODER_VENV_PATH:-}" ]; then
    for candidate in "$MCP_CODER_VENV_PATH/python.exe" "$MCP_CODER_VENV_PATH/python"; do
        if [ -x "$candidate" ]; then
            PYTHON="$candidate"
            break
        fi
    done
fi
if [ -z "$PYTHON" ]; then
    echo "ERROR: mcp-coder tool env Python not found: set MCP_CODER_VENV_PATH to its Scripts (or bin) folder; claude.bat / claude.sh set it" >&2
    exit 1
fi
exec "$PYTHON" "$SCRIPT_DIR/jenkins_watch.py" "$@"
