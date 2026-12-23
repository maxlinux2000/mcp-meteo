@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem start-mcp-meteo.bat: arranca el servidor en primer plano (lo usa KASAII)
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 src\server.py %*
