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
rem Tells run.py that this file can make its environment again, with a Python the free AI transcriber works with:
rem run.py asks by ending with exit code 75 (see switch_python below). Only for the first run, so only once.
set "SOCIAL_TOOLKIT_CAN_REBUILD=1"
rem The environment from before such a switch, kept until the new one is made (see put_back)
set "OLDVENV="
if exist "%VPY%" goto run

:find_python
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
if defined OLDVENV echo   Setting up again: creating a new private Python environment...
if not defined OLDVENV echo   First-time setup: creating a private Python environment...
%PYCMD% -c "import sys; print('  Using Python', sys.version.split()[0])" <nul
%PYCMD% -m venv "%~dp0.venv" || goto venv_failed
rem The new environment is made, so the one from before can go
if defined OLDVENV rmdir /s /q "%~dp0%OLDVENV%" 2>nul
set "OLDVENV="

:run
"%VPY%" "%~dp0run.py" %*
rem Any other exit code is an error, a crash's negative one too; -1073741510 is Ctrl+C
if "%ERRORLEVEL%"=="0" exit /b 0
if "%ERRORLEVEL%"=="-1073741510" exit /b 0
if "%ERRORLEVEL%"=="75" goto switch_python
goto failed

:switch_python
rem run.py found a Python the free AI transcriber works with (it says so above): delete the app's own environment
rem and make it again with that Python. Asked once at most: another 75 means something went wrong.
if not defined SOCIAL_TOOLKIT_CAN_REBUILD goto failed
set "SOCIAL_TOOLKIT_CAN_REBUILD="
rem Renamed first, which works all at once or not at all: while another program still uses it, the environment
rem stays whole (deleting it straight away would leave half of it), the app starts as before, and the next start
rem asks again. Old copies left from earlier switches are deleted first, quietly. One that can't be deleted (a
rem file in it held by antivirus or OneDrive, say) only keeps its name, and this copy takes another one.
for /d %%D in ("%~dp0.venv-old*") do rmdir /s /q "%%~fD" 2>nul
set "OLDVENV=.venv-old"
if exist "%~dp0%OLDVENV%" set "OLDVENV=.venv-old-%RANDOM%"
ren "%~dp0.venv" %OLDVENV% 2>nul
if exist "%~dp0.venv" goto switch_later
goto find_python

:switch_later
set "OLDVENV="
echo   Couldn't switch the app over now: its files are in use (by another Social Toolkit window, or by Claude?).
echo   It starts as before. To switch, close every Social Toolkit window, then start the app again.
echo   If you added Social Toolkit to Claude, quit Claude first: right-click its icon near the clock, then Quit.
echo.
goto run

:failed
echo.
echo   The app stopped with an error (see the messages above).
echo   If this keeps happening, delete the ".venv" folder next to this file and try again.
echo   (If you added Social Toolkit to Claude, quit Claude first: right-click its icon near the clock, then Quit.)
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
if defined OLDVENV goto put_back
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
if defined OLDVENV goto put_back
echo.
echo   Could not create the Python environment (see the messages above).
echo   Try reinstalling Python from https://www.python.org/downloads/ then double-click this file again.
echo.
pause
exit /b 1

:put_back
rem Right after a switch, when the new environment couldn't be made: the one from before still works, so it is
rem put back and the app starts as before. One that couldn't be deleted stays, and the error is shown.
if not exist "%~dp0.venv" ren "%~dp0%OLDVENV%" .venv 2>nul
set "OLDVENV="
if not exist "%VPY%" goto venv_failed
echo.
echo   Couldn't switch the app over now. It starts as before, with the Python it used until now.
echo.
goto run
