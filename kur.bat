@echo off
REM Feride Yoldas - yerel depodan kurulum (kur.ps1'i UTF-8 olarak calistirir; GitHub'dan indirme yapmaz).
cd /d "%~dp0"
set "FERIDE_YOLDAS_KAYNAK=%~dp0."
powershell -NoProfile -ExecutionPolicy Bypass -Command "iex ([IO.File]::ReadAllText('%~dp0kur.ps1', [Text.Encoding]::UTF8))"
pause
