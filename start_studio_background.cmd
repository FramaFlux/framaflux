@echo off
rem Pornește FramaFlux Studio în fundal (fără fereastră), ca http://127.0.0.1:8765/
rem să fie disponibil oricând. Folosit de sarcina Windows "FramaFlux Studio" la logon.
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m framaflux studio --no-open
