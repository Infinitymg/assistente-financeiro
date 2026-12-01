@echo off
cd /d "%~dp0"
title Tunel do Assistente (NAO FECHE)
set CF=
where cloudflared >nul 2>nul && set CF=cloudflared
if not defined CF if exist "%ProgramFiles(x86)%\cloudflared\cloudflared.exe" set CF="%ProgramFiles(x86)%\cloudflared\cloudflared.exe"
if not defined CF if exist "%ProgramFiles%\cloudflared\cloudflared.exe" set CF="%ProgramFiles%\cloudflared\cloudflared.exe"
if not defined CF (
  echo Instalando o cloudflared - so na primeira vez...
  winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
  if exist "%ProgramFiles(x86)%\cloudflared\cloudflared.exe" set CF="%ProgramFiles(x86)%\cloudflared\cloudflared.exe"
  if exist "%ProgramFiles%\cloudflared\cloudflared.exe" set CF="%ProgramFiles%\cloudflared\cloudflared.exe"
)
if not defined CF (
  echo Nao achei o cloudflared depois de instalar. Feche esta janela e abra de novo.
  pause
  exit /b 1
)
echo.
echo Ligando o tunel. O endereco https://....trycloudflare.com aparece abaixo e no arquivo tunel.log
echo NAO FECHE ESTA JANELA enquanto quiser o assistente funcionando.
echo.
if exist tunel.log del tunel.log
rem avisa a Meta do endereco novo sozinho (precisa do servidor ligado)
start "Atualizar webhook" /min cmd /c atualizar_webhook.bat
%CF% tunnel --url http://localhost:8001 --logfile tunel.log
pause
