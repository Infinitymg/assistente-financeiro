@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=..\Agente-Agendamento\.venv\Scripts\python.exe)
if not exist "%PY%" (
  echo Nao achei o Python da .venv.
  pause
  exit /b 1
)
"%PY%" teste_de_fogo_2.py
echo.
echo Terminou. O resultado esta em resultado_fogo2.md
pause
