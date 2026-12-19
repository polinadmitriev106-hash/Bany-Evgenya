' Обёртка для Планировщика: запускает переданный скрипт полностью без окна.
' wscript.exe сам консоль не создаёт, поэтому вспышки, которую оставлял
' powershell.exe -WindowStyle Hidden, здесь не бывает.
'
' Запуск:  wscript.exe //B run-hidden.vbs "C:\...\watch_bot.ps1"

Set sh = CreateObject("WScript.Shell")
If WScript.Arguments.Count = 0 Then WScript.Quit 1
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & WScript.Arguments(0) & """", 0, False
