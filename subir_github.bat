@echo off
cd /d "%~dp0"
where git >nul 2>nul || (echo O Git nao esta instalado neste PC. Instale em https://git-scm.com e rode de novo. & pause & exit /b 1)
git remote get-url origin >nul 2>nul || git remote add origin https://github.com/Infinitymg/assistente-financeiro.git
echo Enviando pro GitHub (se abrir uma janela pedindo login do GitHub, entre com a sua conta)...
git push origin HEAD:main
echo.
pause
