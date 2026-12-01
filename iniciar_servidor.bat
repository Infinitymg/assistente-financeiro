@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=..\Agente-Agendamento\.venv\Scripts\python.exe)
if not exist "%PY%" (
  echo Nao achei o Python da .venv. Procurei em .venv e em ..\Agente-Agendamento\.venv
  pause
  exit /b 1
)
"%PY%" -m uvicorn assistente.servidor:app --port 8001
pause
