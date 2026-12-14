@echo off
setlocal
cd /d "%~dp0"
echo Close Floppy Archive Explorer before installing or upgrading.
where py.exe >nul 2>&1
if not errorlevel 1 (
    py -3 "%~dp0install_windows.py"
) else (
    python "%~dp0install_windows.py"
)
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo Installation did not finish. Check the message above and install Python 3.12 or newer from python.org if needed.
pause
exit /b %RESULT%
