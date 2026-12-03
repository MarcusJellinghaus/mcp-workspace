#!/bin/bash
# Reinstall this repository into its .venv in editable mode (developer convenience).
# Resolves an mcp-coder from OUTSIDE the repo venv, drives
# `mcp-coder setup --refresh` against this repo, then activates the venv if
# sourced.
#
# Usage: source tools/reinstall_local.sh   (persists venv activation)
#    or: bash   tools/reinstall_local.sh   (does not persist activation)

(return 0 2>/dev/null) && _SOURCED=1 || _SOURCED=0

_reinstall_key() {  # <path> -> lowercase POSIX form, for case-insensitive comparison
    local path="$1"
    if command -v cygpath >/dev/null 2>&1; then path="$(cygpath -u "$path")"; fi
    printf '%s' "$path" | tr '[:upper:]' '[:lower:]'
}

_reinstall_cleanup() {  # the script is sourced: leave nothing behind in the caller's shell
    unset _SOURCED _SCRIPT_PATH _SCRIPT_DIR REPO_DIR MC p _VENV_KEY _CANDIDATES _ACTIVATE _ACTIVE
    unset -f _reinstall_key _reinstall_cleanup
}

_SCRIPT_PATH="${BASH_SOURCE[0]:-$0}"
_SCRIPT_DIR="$( cd "$( dirname "$_SCRIPT_PATH" )" && pwd )"
REPO_DIR="$( cd "$_SCRIPT_DIR/.." && pwd )"
_VENV_KEY="$(_reinstall_key "$REPO_DIR/.venv")"

# Setup rewrites the repo venv's mcp-coder (.venv/bin or .venv/Scripts), so
# the driver must come from elsewhere. `type -a -P` lists every PATH hit;
# `command -v` gives only the first and so cannot be filtered.
# MCP_CODER_VENV_PATH, when set, is tried first.
_CANDIDATES=""
if [ -n "$MCP_CODER_VENV_PATH" ]; then
    _CANDIDATES="$MCP_CODER_VENV_PATH/mcp-coder"
fi
_CANDIDATES="$_CANDIDATES
$(type -a -P mcp-coder 2>/dev/null)"

MC=""
while IFS= read -r p; do
    [ -n "$p" ] || continue
    [ -x "$p" ] || continue
    case "$(_reinstall_key "$p")" in "$_VENV_KEY/"*) continue ;; esac
    MC="$p"; break
done <<< "$_CANDIDATES"

if [ -z "$MC" ]; then
    echo "[FAIL] No mcp-coder found outside $REPO_DIR/.venv."
    echo "       reinstall_local rewrites the repo venv, so it cannot be driven from it."
    echo '       Install the tool env first (pip install "mcp-coder[python]") or set'
    echo "       MCP_CODER_VENV_PATH to its Scripts/bin directory."
    if [ "$_SOURCED" = "1" ]; then _reinstall_cleanup; return 1; fi
    exit 1
fi

if ! "$MC" setup --project-dir "$REPO_DIR" --refresh; then
    echo "[FAIL] mcp-coder setup failed"
    if [ "$_SOURCED" = "1" ]; then _reinstall_cleanup; return 1; fi
    exit 1
fi

# Windows venvs keep activate in Scripts/, POSIX venvs in bin/.
_ACTIVATE="$REPO_DIR/.venv/Scripts/activate"
[ -f "$_ACTIVATE" ] || _ACTIVATE="$REPO_DIR/.venv/bin/activate"

# Activate venv (only persists if this script was sourced)
_ACTIVE=""
if [ -n "$VIRTUAL_ENV" ]; then
    _ACTIVE="$(_reinstall_key "$VIRTUAL_ENV")"
fi
if [ -n "$_ACTIVE" ] && [ "$_ACTIVE" != "$_VENV_KEY" ]; then
    echo "  Deactivating wrong virtual environment: $VIRTUAL_ENV"
    deactivate 2>/dev/null || true
    _ACTIVE=""
fi

if [ "$_ACTIVE" != "$_VENV_KEY" ]; then
    # shellcheck disable=SC1090,SC1091
    source "$_ACTIVATE"
fi

if [ "$_SOURCED" != "1" ]; then
    echo ""
    echo "Note: Activation does not persist because this script was not sourced."
    echo "      To activate now, run:  source $_ACTIVATE"
fi

_reinstall_cleanup
