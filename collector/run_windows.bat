@echo off
chcp 65001 > nul
cd /d %~dp0
set PY=py
where py > nul 2>&1 || set PY=python
%PY% -m pip install --quiet pandas requests
%PY% collect.py %*
pause
