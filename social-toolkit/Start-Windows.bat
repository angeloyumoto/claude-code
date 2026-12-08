@echo off
setlocal EnableExtensions
title Social Toolkit
cd /d "%~dp0"
echo.
echo   ===========================================
echo     Social Toolkit
echo   ===========================================
echo.
set "VPY=%~dp0.venv\Scripts\python.exe"
if exist "%VPY%" goto run

set "PYCMD="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PYCMD=py -3"
if defined PYCMD goto make_venv
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PYCMD=python"
if not defined PYCMD goto no_python

:make_venv
echo   First-time setup: creating a private Python environment...
%PYCMD% -m venv "%~dp0.venv"
if errorlevel 1 goto venv_failed

:run
"%VPY%" run.py %*
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo   The app stopped with an error (see the messages above).
echo   If this keeps happening, delete the ".venv" folder next to this file and try again.
echo.
pause
exit /b 1

:no_python
echo   Python 3.10 or newer is needed (3.12 recommended).
echo.
echo   1. Install it from https://www.python.org/downloads/
echo      On the first screen of the installer, tick "Add python.exe to PATH".
echo   2. Then double-click this file again.
echo.
start "" "https://www.python.org/downloads/"
pause
exit /b 1

:venv_failed
echo   Could not create the Python environment. Try reinstalling Python from python.org.
pause
exit /b 1
