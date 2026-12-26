@echo off
setlocal
cd /d "%~dp0"

rem Порядок поиска Python: QWEN_PYTHON, .venv, venv, pythonw.exe из PATH
set "PY="
if defined QWEN_PYTHON if exist "%QWEN_PYTHON%" set "PY=%QWEN_PYTHON%"
if not defined PY if exist "%~dp0.venv\Scripts\pythonw.exe" set "PY=%~dp0.venv\Scripts\pythonw.exe"
if not defined PY if exist "%~dp0venv\Scripts\pythonw.exe" set "PY=%~dp0venv\Scripts\pythonw.exe"
if not defined PY set "PY=pythonw.exe"

start "" "%PY%" "%~dp0qwen_app.py"
endlocal
