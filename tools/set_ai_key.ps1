# Записывает ключ ИИ в .env, не открывая редактор.
#
# Зачем: 28.11.2026 при правке .env в редакторе файл исчез с диска (удалён вместо сохранения),
# а вместе с ним — токен бота и админские id; спасли корзина и это предупреждение. Скрипт меняет
# ровно одну строку и ничего больше не трогает, поэтому файл нельзя потерять по неосторожности.
#
# Запуск из корня проекта:
#     & '.\tools\set_ai_key.ps1'            # спросит ключ, на экране ввод не отображается
#     & '.\tools\set_ai_key.ps1' -Key 'gsk_...'   # ключ попадёт в историю PowerShell
#
# Ключ нигде не печатается — только его длина.

param([string]$Key)

$path = Join-Path (Split-Path $PSScriptRoot -Parent) '.env'
if (-not (Test-Path $path)) {
    Write-Output "не нашёл .env по пути $path — сначала восстанови файл"
    exit 1
}

if (-not $Key) {
    $secure = Read-Host 'Вставь ключ ИИ (на экране не видно, Enter — записать)' -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $Key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

$Key = $Key.Trim()
# ключи разных сервисов: gsk_... у Groq, sk-or-v1-... у OpenRouter, AQ.... у Gemini
if ($Key.Length -lt 20 -or $Key -match '\s') {
    Write-Output 'похоже, ключ вставился не целиком или с пробелами — проверь и повтори'
    exit 1
}

$lines = [System.IO.File]::ReadAllLines($path)
if (-not ($lines | Where-Object { $_ -match '^OPENAI_COMPAT_API_KEY=' })) {
    Write-Output 'в .env нет строки OPENAI_COMPAT_API_KEY= — сначала верни её'
    exit 1
}

$new = $lines | ForEach-Object {
    if ($_ -match '^OPENAI_COMPAT_API_KEY=') { "OPENAI_COMPAT_API_KEY=$Key" } else { $_ }
}
# UTF-8 без BOM: с BOM первая настройка (BOT_TOKEN) читается как мусор
[System.IO.File]::WriteAllLines($path, $new, (New-Object System.Text.UTF8Encoding($false)))

Write-Output ("ключ записан в .env, длина " + $Key.Length + " символов")
Write-Output 'теперь проверка ответов: .\.venv\Scripts\python.exe tools/check_ai.py'