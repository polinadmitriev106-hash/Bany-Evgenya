@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m pytest -q
echo.
echo Exit code: %errorlevel%
echo 0 = all tests passed
pause
