@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=..\Agente-Agendamento\.venv\Scripts\python.exe)
"%PY%" conferir_meta.py
timeout /t 5
