@echo off
setlocal
cd /d "%~dp0"
echo Starting LMS Agent interactive workflow...
powershell -ExecutionPolicy Bypass -File ".\run_lms_agent_interactive.ps1"
set "ERR=%ERRORLEVEL%"
if %ERR% neq 0 (
  echo.
  echo LMS workflow failed with exit code %ERR%.
  echo Please check login status and retry.
) else (
  echo.
  echo LMS workflow completed.
  echo Main output: %~dp0artifacts\latest\index.html
)
echo.
pause
exit /b %ERR%
