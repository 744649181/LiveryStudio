@echo off
setlocal
set "studio_version=import sys; sys.exit(sys.version_info < (3, 10))"
set "studio_python=%~dp0.venv\Scripts\python.exe"
if exist "%studio_python%" (
    "%studio_python%" -c "%studio_version%" >nul 2>&1
    if not errorlevel 1 goto run
)
set "studio_python=%~dp0work\portable_build\venv\Scripts\python.exe"
if exist "%studio_python%" (
    "%studio_python%" -c "%studio_version%" >nul 2>&1
    if not errorlevel 1 goto run
)
set "studio_python=python"
"%studio_python%" -c "%studio_version%" >nul 2>&1
if not errorlevel 1 goto run
py -3 -c "%studio_version%" >nul 2>&1
if errorlevel 1 goto missing
py -3 -X utf8 "%~dp0studio.py" %*
goto finished
:run
"%studio_python%" -X utf8 "%~dp0studio.py" %*
:finished
set "studio_result=%errorlevel%"
if not "%studio_result%"=="0" if "%~1"=="" pause
exit /b %studio_result%
:missing
echo Python 3.10 or newer is required. See README.md for setup. 1>&2
if "%~1"=="" pause
exit /b 1
