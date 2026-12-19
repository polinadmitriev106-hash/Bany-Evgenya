@echo off
chcp 65001 >nul
rem Запускает бота и сайт в одном процессе и открывает сайт в браузере.
rem Двойной клик по этому файлу — и через несколько секунд откроется http://127.0.0.1:8000
cd /d "%~dp0"

start "" /min ".venv\Scripts\python.exe" -m app

set /a tries=0
:wait
timeout /t 2 >nul
set /a tries+=1
powershell -NoProfile -Command "try{(New-Object Net.Sockets.TcpClient).Connect('127.0.0.1',8000);exit 0}catch{exit 1}"
if not errorlevel 1 goto open
if %tries% lss 20 goto wait

echo Сайт не поднялся. Лог: %TEMP%\banya-bot.log
pause
exit /b 1

:open
start "" http://127.0.0.1:8000