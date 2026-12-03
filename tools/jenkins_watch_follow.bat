@echo off
REM Print the event lines of a jenkins_watch --output file (for the Monitor tool). Usage: tools\jenkins_watch_follow.bat FILE
set "PYTHON=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PYTHON%" goto novenv
"%PYTHON%" "%~dp0jenkins_watch_follow.py" %*
exit /b %ERRORLEVEL%
:novenv
echo ERROR: project venv Python not found: %PYTHON% 1>&2
exit /b 1
