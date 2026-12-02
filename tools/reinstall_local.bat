@echo off
REM Reinstall this repository into its .venv in editable mode (developer convenience).
REM Resolves an mcp-coder from OUTSIDE the repo venv, drives
REM `mcp-coder setup --refresh` against this repo, then activates the venv in
REM the caller's shell.

setlocal
for %%d in ("%~dp0..") do set "REPO=%%~fd"
set "REPO_BIN=%REPO%\.venv\Scripts"

REM Setup rewrites the repo venv's mcp-coder (%REPO_BIN%\mcp-coder.exe), so the
REM driver must not be that file: Windows locks a running executable against
REM replacement.
set "MC="
if defined MCP_CODER_VENV_PATH if exist "%MCP_CODER_VENV_PATH%\mcp-coder.exe" if /i not "%MCP_CODER_VENV_PATH%"=="%REPO_BIN%" set "MC=%MCP_CODER_VENV_PATH%\mcp-coder.exe"
if not defined MC for /f "delims=" %%i in ('where mcp-coder 2^>nul') do if not defined MC if /i not "%%~dpi"=="%REPO_BIN%\" set "MC=%%i"
if not defined MC (
    echo [FAIL] No mcp-coder found outside %REPO%\.venv.
    echo        reinstall_local rewrites the repo venv, so it cannot be driven from it.
    echo        Install the tool env first ^(pip install "mcp-coder[python]"^) or set
    echo        MCP_CODER_VENV_PATH to its Scripts/bin directory.
    exit /b 1
)

"%MC%" setup --project-dir "%REPO%" --refresh
if errorlevel 1 (
    echo [FAIL] mcp-coder setup failed
    exit /b 1
)
endlocal & call "%~dp0..\.venv\Scripts\activate.bat"
