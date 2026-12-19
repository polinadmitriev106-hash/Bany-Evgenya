$root = Split-Path $PSScriptRoot -Parent
$vbs  = Join-Path $PSScriptRoot 'run-hidden.vbs'
$bot  = Join-Path $PSScriptRoot 'watch_bot.ps1'

$action = New-ScheduledTaskAction -Execute 'wscript.exe' `
    -Argument ("//B `"{0}`" `"{1}`"" -f $vbs, $bot)

$task = Get-ScheduledTask -TaskPath '\' -TaskName 'BanyaBot' -ErrorAction Stop
Write-Host ("before: {0} {1}" -f $task.Actions[0].Execute, $task.Actions[0].Arguments)

Set-ScheduledTask -TaskPath '\' -TaskName 'BanyaBot' -Action $action | Out-Null

$task = Get-ScheduledTask -TaskPath '\' -TaskName 'BanyaBot'
Write-Host ("after : {0} {1}" -f $task.Actions[0].Execute, $task.Actions[0].Arguments)
Write-Host ("state : {0}" -f $task.State)
