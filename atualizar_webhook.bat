@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=..\Agente-Agendamento\.venv\Scripts\python.exe)
"%PY%" atualizar_webhook.py
timeout /t 8
