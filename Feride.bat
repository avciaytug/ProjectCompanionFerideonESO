@echo off
REM Feride Yoldas - ESO icin Turkce yol arkadasi. Bu pencereyi kapatmak uygulamayi kapatir.
title Feride Yoldas
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3.12 -m feride_yoldas %*
) else (
    python -m feride_yoldas %*
)
pause
