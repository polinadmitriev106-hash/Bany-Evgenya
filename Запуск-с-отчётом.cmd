@echo off
chcp 65001 >nul
rem Запускает сайт и пишет всё, что он печатает, в _лог-приложения.txt рядом с этим файлом.
rem Обычные окна запуска этого не сохраняют, поэтому при сбое непонятно, что случилось.
cd /d "%~dp0"
echo Запускаю сайт. Адрес для браузера: http://127.0.0.1:8000
echo Подробный отчёт: файл _лог-приложения.txt рядом с этим файлом.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command ".\.venv\Scripts\python.exe -u -m app 2>&1 | Tee-Object -FilePath '.\_лог-приложения.txt'"
echo.
echo Приложение остановлено. Окно можно закрыть.
pause
