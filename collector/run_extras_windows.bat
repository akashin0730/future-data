@echo off
cd /d %~dp0
py -m pip install -q pandas requests pyreadr openpyxl
py collect_extras.py %*
pause
