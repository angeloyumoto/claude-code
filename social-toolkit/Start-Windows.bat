@echo off
setlocal EnableExtensions
title Social Toolkit
cd /d "%~dp0" 2>nul
echo.
echo   ===========================================
echo     Social Toolkit
echo   ===========================================
echo.
rem Opened straight from the zip, Windows copies only this file to a temporary folder
if not exist "%~dp0run.py" goto not_unzipped
set "VPY=%~dp0.venv\Scripts\python.exe"
if exist "%VPY%" goto run

rem Prefer versions the free AI transcriber supports. py -3 alone takes the newest Python, which can be too new.
rem Input from nul stops the Python install manager waiting on a hidden question when a version is missing.
rem "&&" and "||" test for an exit code of exactly 0. "if errorlevel 1" isn't used: the Python install manager
rem says a version is missing with a negative exit code, which "if errorlevel 1" takes for success.
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "PYCMD="
for %%V in (3.13 3.12 3.14 3.11) do if not defined PYCMD (
  py -%%V -c "import sys" <nul >nul 2>&1 && set "PYCMD=py -%%V"
)
if defined PYCMD goto make_venv
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" <nul >nul 2>&1 && set "PYCMD=py -3"
if defined PYCMD goto make_venv
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" <nul >nul 2>&1 && set "PYCMD=python"
if defined PYCMD goto make_venv
rem Last, the Python that run.py was opened with, when run.py handed over to this file
if not defined SOCIAL_TOOLKIT_PYTHON goto no_python
"%SOCIAL_TOOLKIT_PYTHON%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" <nul >nul 2>&1 || goto no_python
set PYCMD="%SOCIAL_TOOLKIT_PYTHON%"

:make_venv
echo   First-time setup: creating a private Python environment...
%PYCMD% -c "import sys; print('  Using Python', sys.version.split()[0])" <nul
%PYCMD% -m venv "%~dp0.venv" || goto venv_failed

:run
"%VPY%" "%~dp0run.py" %*
rem Any other exit code is an error, a crash's negative one too; -1073741510 is Ctrl+C
if "%ERRORLEVEL%"=="0" exit /b 0
if "%ERRORLEVEL%"=="-1073741510" exit /b 0
goto failed

:failed
echo.
echo   The app stopped with an error (see the messages above).
echo   If this keeps happening, delete the ".venv" folder next to this file and try again.
echo.
pause
exit /b 1

:not_unzipped
echo   Unzip the whole folder first.
echo   Right-click the zip file, choose "Extract All", then open Start-Windows.bat
echo   inside the folder that was extracted.
echo.
pause
exit /b 1

:no_python
echo   Python 3.11 or newer is needed (3.14 or 3.13 recommended).
echo.
echo   1. Install it from https://www.python.org/downloads/
echo      On the first screen of the installer, tick "Add python.exe to PATH".
echo   2. Then double-click this file again.
echo.
start "" "https://www.python.org/downloads/"
pause
exit /b 1

:venv_failed
rem A half-made environment would otherwise be used next time as if it were whole
if exist "%~dp0.venv" rmdir /s /q "%~dp0.venv" 2>nul
echo.
echo   Could not create the Python environment (see the messages above).
echo   Try reinstalling Python from https://www.python.org/downloads/ then double-click this file again.
echo.
pause
exit /b 1
