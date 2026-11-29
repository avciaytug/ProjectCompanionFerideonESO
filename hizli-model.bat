@echo off
REM Istege bagli hizli model: Gemma 4 12B, port 8082 (Feride Ayarlar -> "Hizli model (8082)" profili).
REM Model FerIDE'nin ya da Feride'nin model klasorunde olmali (kur.ps1 indirebilir).
title Feride hizli model (8082)
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3.12 -m feride_yoldas model-baslat gemma-4-12b --port 8082
) else (
    python -m feride_yoldas model-baslat gemma-4-12b --port 8082
)
pause
