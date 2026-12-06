@echo off
title Soony AI Assistant
set "SOONY_ROOT=%~dp0"
if "%SOONY_ROOT:~-1%"=="\" set "SOONY_ROOT=%SOONY_ROOT:~0,-1%"
cd /d "%SOONY_ROOT%\frontend"
start "" "%SOONY_ROOT%\frontend\node_modules\electron\dist\electron.exe" "%SOONY_ROOT%\frontend"
