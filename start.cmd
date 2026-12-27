@echo off
setlocal
cd /d "%~dp0"
uv run --no-dev python -m gui
if errorlevel 1 pause
