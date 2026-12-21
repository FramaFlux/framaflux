@echo off
title FramaFlux Studio
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [EROARE] Nu am gasit .venv\Scripts\python.exe in: %cd%
    pause
    exit /b 1
)

echo Pornesc FramaFlux Studio...
start "" "http://127.0.0.1:8765"
".venv\Scripts\python.exe" -m framaflux studio
pause


