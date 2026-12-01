@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=..\Agente-Agendamento\.venv\Scripts\python.exe)
set WEBHOOK_URL=https://assistente-doces-da-ana.onrender.com
"%PY%" atualizar_webhook.py
pause
