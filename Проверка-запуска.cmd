@echo off
chcp 65001 >nul
rem Проверка запуска сайта: собирает все факты в файл _диагностика-запуска.txt.
rem Что делает: проверяет python в .venv, освобождает порт 8000, запускает сайт,
rem ждёт полминуты, спрашивает у порта и у самой страницы, что они отвечают.
cd /d "%~dp0"
set LOG=%~dp0_диагностика-запуска.txt
set APPLOG=%~dp0_лог-приложения.txt

echo Проверка запуска сайта. Это займёт около минуты.
echo Ничего не нажимайте, окно само закончит работу.
echo.

echo === Проверка запуска сайта === > "%LOG%"
echo Время: %DATE% %TIME% >> "%LOG%"
echo. >> "%LOG%"

echo --- python внутри .venv --- >> "%LOG%"
".venv\Scripts\python.exe" -c "import sys; print('python', sys.version)" >> "%LOG%" 2>&1
echo --- C:\Python315\python.exe (база для .venv) --- >> "%LOG%"
if exist "C:\Python315\python.exe" (echo Файл есть >> "%LOG%") else (echo Файла НЕТ: .venv собран на другом компьютере >> "%LOG%")
echo. >> "%LOG%"

echo --- порт 8000 до запуска --- >> "%LOG%"
powershell -NoProfile -Command "try{(New-Object Net.Sockets.TcpClient).Connect('127.0.0.1',8000);exit 0}catch{exit 1}"
if errorlevel 1 goto portfree
echo Порт занят другим процессом >> "%LOG%"
echo --- Закрываю процессы python, чтобы освободить порт --- >> "%LOG%"
taskkill /f /im python.exe >> "%LOG%" 2>&1
timeout /t 3 /nobreak >nul
goto run
:portfree
echo Порт свободен >> "%LOG%"

:run
echo. >> "%LOG%"
echo --- Запускаю сайт, жду 30 секунд --- >> "%LOG%"
start "" /min "%~dp0Запуск-с-отчётом.cmd"
timeout /t 30 /nobreak >nul

echo. >> "%LOG%"
echo --- порт 8000 после запуска --- >> "%LOG%"
powershell -NoProfile -Command "try{(New-Object Net.Sockets.TcpClient).Connect('127.0.0.1',8000);'Отвечает'}catch{'Не отвечает: сайт не поднялся'}" >> "%LOG%" 2>&1

echo --- процессы python --- >> "%LOG%"
tasklist /fi "imagename eq python.exe" /fo table >> "%LOG%" 2>&1

echo --- ответ страницы http://127.0.0.1:8000/ (в обход прокси) --- >> "%LOG%"
curl.exe -s -m 15 --noproxy "*" -o "%TEMP%\_banya_start.html" -w "код ответа: %%{http_code}, байт: %%{size_download}" http://127.0.0.1:8000/ >> "%LOG%" 2>&1
echo. >> "%LOG%"
echo --- первые строки страницы, если она пришла --- >> "%LOG%"
powershell -NoProfile -Command "if (Test-Path \"$env:TEMP\_banya_start.html\") { Get-Content \"$env:TEMP\_banya_start.html\" -TotalCount 5 } else { 'страница не получена' }" >> "%LOG%" 2>&1

echo. >> "%LOG%"
echo === Проверка закончена === >> "%LOG%"

echo.
echo Готово. Что нашлось:
powershell -NoProfile -Command "Get-Content '.\_диагностика-запуска.txt' | Select-Object -Last 12"
echo.
echo Открываю сайт в браузере. Если он белый - напишите мастеру, отчёт уже сохранён.
start "" http://127.0.0.1:8000
echo.
echo Окно можно закрыть, сайт продолжает работать.
pause
