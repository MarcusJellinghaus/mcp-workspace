@echo off
REM Watch Jenkins builds until something needs a look. Usage: tools\jenkins_watch.bat [--issue N [--repo NAME] | --issues N|OWNER/REPO#N[,...] [--repo NAME]] [--job PATH] [--watch-only] [--log-dir DIR] [--output FILE] [--since MINUTES|HH:MM[:SS]], or --list [--issue N], or --inspect N [N ...]
REM The watcher imports mcp_coder, which lives in the tool env (MCP_CODER_VENV_PATH,
REM set by claude.bat), not in this repo's .venv.
if "%MCP_CODER_VENV_PATH%"=="" goto novenv
set "PYTHON=%MCP_CODER_VENV_PATH%\python.exe"
if not exist "%PYTHON%" goto novenv
"%PYTHON%" "%~dp0jenkins_watch.py" %*
exit /b %ERRORLEVEL%
:novenv
echo ERROR: mcp-coder tool env Python not found: set MCP_CODER_VENV_PATH to its Scripts folder; claude.bat sets it 1>&2
exit /b 1
