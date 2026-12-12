@echo off
setlocal
set "portable_py=%~dp0work\portable_build\venv\Scripts\python.exe"
if exist "%portable_py%" (
    "%portable_py%" -X utf8 "%~dp0studio.py" --web %*
    goto :eof
)
call "%~dp0start.cmd" --web %*
