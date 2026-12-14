@echo off
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
where.exe py.exe >nul 2>nul
if errorlevel 1 goto python
py.exe -3 -I -S -X utf8 "%~dp0pubg_lobby.py" restore
goto done
:python
python.exe -I -S -X utf8 "%~dp0pubg_lobby.py" restore
:done
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Check the message above. Requires 64-bit Python 3.11+ and Windows.
if not "%rc%"=="0" goto wait
if "restore"=="play" exit /b 0
:wait
pause
exit /b %rc%
