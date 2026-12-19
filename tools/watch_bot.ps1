# Сторож бота: запускается Планировщиком каждые две минуты.
# Если процесс бота уже работает — ничего не делает. Если нет — поднимает его отдельным
# скрытым процессом, не связанным с консолью, откуда его вызвали.
#
# Зачем: 29.11.2026 задача автозапуска завершилась с кодом 0xC000013A («прервано с консоли»)
# и перезапуск не сработал — бот молчал, пока его не подняли руками. Сторож не зависит от того,
# как завершился процесс, и поднимает его снова в течение двух минут.

$root = Split-Path $PSScriptRoot -Parent
# pythonw.exe, а не python.exe: у него нет консоли, поэтому дочернему процессу
# не нужна отдельная консольная сессия и окно не мелькает.
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
$log = Join-Path $env:TEMP 'banya-bot.log'

$running = @(Get-Process python -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -like '*photo-to-video-bot*' })

if ($running.Count -gt 0) {
    exit 0
}

if (-not (Test-Path $python)) {
    "не нашёл python по пути $python" | Out-File -FilePath (Join-Path $env:TEMP 'banya-watch.log') -Append
    exit 1
}

if (-not (Test-Path $log)) {
    New-Item -ItemType File -Path $log | Out-Null
}

Start-Process -FilePath $python -ArgumentList '-m', 'app' -WorkingDirectory $root `
    -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError (Join-Path $env:TEMP 'banya-bot.err')

# отметка о запуске — чтобы по файлу было видно, что сторож работал в эту минуту
("{0} — бот поднят сторожем" -f (Get-Date -Format 'dd.MM.yyyy HH:mm:ss')) |
    Out-File -FilePath (Join-Path $env:TEMP 'banya-watch.log') -Append