@echo off
REM Feride Yoldas - ESO icin Turkce yol arkadasi.
REM Feride arka planda zaten calisiyorsa yalnizca penceresini acar; degilse baslatir (bu pencere acik kalir).
title Feride Yoldas
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3.12 -m feride_yoldas %*
) else (
    python -m feride_yoldas %*
)
if errorlevel 1 pause
