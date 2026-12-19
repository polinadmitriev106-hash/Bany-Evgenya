# diag-flash.ps1 - find what keeps launching a flashing PowerShell/console window
# Read-only: collects data and writes a report. Changes nothing except enabling
# two Windows event logs (TaskScheduler/Operational, PowerShell/Operational) if off.
#
# Usage (from an ELEVATED PowerShell window):
#   powershell -NoProfile -ExecutionPolicy Bypass -File diag-flash.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File diag-flash.ps1 -Minutes 10

param(
    [int]$Minutes = 5
)

$ErrorActionPreference = 'SilentlyContinue'

$stamp   = Get-Date -Format 'yyyy-MM-dd_HH-mm'
$desktop = [Environment]::GetFolderPath('Desktop')
if (-not (Test-Path $desktop)) { $desktop = $env:USERPROFILE }
$report  = Join-Path $desktop "flash-report_$stamp.txt"

$isAdmin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
    ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function W {
    param([string]$text = '')
    [System.IO.File]::AppendAllText($report, $text + "`r`n", $utf8NoBom)
}

function Head {
    param([string]$text)
    W ''
    W ('=' * 78)
    W $text
    W ('=' * 78)
}

function Try-EnableLog {
    param([string]$name)
    try {
        $l = Get-WinEvent -ListLog $name -ErrorAction Stop
        if (-not $l.IsEnabled) {
            wevtutil.exe sl $name /e:true 2>$null | Out-Null
            W ("enabled log: {0}" -f $name)
        } else {
            W ("log already on: {0}" -f $name)
        }
    } catch {
        W ("log not available: {0}" -f $name)
    }
}

$consoleNames = @(
    'powershell.exe','pwsh.exe','cmd.exe','conhost.exe',
    'wscript.exe','cscript.exe','mshta.exe','wt.exe','windowsterminal.exe'
)
$filterNames  = ($consoleNames | ForEach-Object { "Name='$_'" }) -join ' OR '

W "flash-window diagnostic report"
W ("generated: {0}" -f (Get-Date))
W ("user: {0}   admin: {1}" -f $env:USERNAME, $isAdmin)
if (-not $isAdmin) {
    W ''
    W "!! NOT ELEVATED - several sections below will be empty."
    W "!! Re-run this script from a PowerShell window started as Administrator."
}
W ("watch duration: {0} minute(s)" -f $Minutes)

# ----------------------------------------------------------------------------
Head "1. SYSTEM"
try {
    $os = Get-CimInstance Win32_OperatingSystem
    $cs = Get-CimInstance Win32_ComputerSystem
    W ("Windows      : {0} (build {1})" -f $os.Caption, $os.BuildNumber)
    W ("Computer     : {0}" -f $cs.Name)
    W ("Last boot    : {0}" -f $os.LastBootUpTime)
    W ("Local time   : {0}" -f (Get-Date))
    W ("Timezone     : {0}" -f (Get-TimeZone).Id)
} catch { W "system info failed: $_" }

# ----------------------------------------------------------------------------
Head "2a. SCHEDULED TASKS whose action runs a script host (main suspects)"
try {
    $tasks = Get-ScheduledTask
    W ("total tasks: {0}" -f @($tasks).Count)
    W ''
    $hits = 0
    foreach ($t in $tasks) {
        $acts = @($t.Actions)
        $blob = ($acts | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -join ' | '
        if ($blob -match '(?i)(powershell|pwsh|cmd\.exe|wscript|cscript|mshta|conhost|\.vbs|\.bat|\.cmd|\.ps1|\.js)') {
            $hits++
            $trg = ($t.Triggers | ForEach-Object { $_.CimClass.CimClassName }) -join ','
            W ("--- {0}{1}" -f $t.TaskPath, $t.TaskName)
            W ("    state   : {0}" -f $t.State)
            W ("    author  : {0}" -f $t.Author)
            W ("    triggers: {0}" -f $trg)
            foreach ($a in $acts) {
                W ("    execute : {0}" -f $a.Execute)
                W ("    args    : {0}" -f $a.Arguments)
                W ("    workdir : {0}" -f $a.WorkingDirectory)
            }
            $info = Get-ScheduledTaskInfo -TaskPath $t.TaskPath -TaskName $t.TaskName
            if ($info) {
                W ("    lastRun : {0}   result: {1}" -f $info.LastRunTime, $info.LastTaskResult)
                W ("    nextRun : {0}" -f $info.NextRunTime)
            }
        }
    }
    W ''
    W ("candidates found: {0}" -f $hits)
} catch { W "scheduled task scan failed: $_" }

# ----------------------------------------------------------------------------
Head "2b. SCHEDULED TASKS with a repeating trigger (any action)"
try {
    $n = 0
    foreach ($t in Get-ScheduledTask) {
        foreach ($tr in @($t.Triggers)) {
            $rep = $tr.Repetition
            if ($rep -and $rep.Interval) {
                $n++
                $blob = (@($t.Actions) | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -join ' | '
                W ("{0}{1}   every {2}   state={3}" -f $t.TaskPath, $t.TaskName, $rep.Interval, $t.State)
                W ("     -> {0}" -f $blob)
                break
            }
        }
    }
    W ''
    W ("repeating tasks: {0}" -f $n)
} catch { W "repeat scan failed: $_" }

# ----------------------------------------------------------------------------
Head "3. AUTORUNS (Run keys, startup folders, Win32_StartupCommand)"
try {
    foreach ($sc in Get-CimInstance Win32_StartupCommand) {
        W ("[{0}] {1}" -f $sc.Location, $sc.Name)
        W ("     cmd : {0}" -f $sc.Command)
        W ("     user: {0}" -f $sc.User)
    }
} catch { W "Win32_StartupCommand failed: $_" }

W ''
W "--- registry Run / RunOnce keys ---"
$runKeys = @(
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run',
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce',
    'HKLM:\SOFTWARE\Wow6432Node\Microsoft\Windows\CurrentVersion\Run',
    'HKLM:\SOFTWARE\Wow6432Node\Microsoft\Windows\CurrentVersion\RunOnce',
    'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run',
    'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce',
    'HKCU:\SOFTWARE\Wow6432Node\Microsoft\Windows\CurrentVersion\Run'
)
foreach ($k in $runKeys) {
    if (Test-Path $k) {
        W ("[{0}]" -f $k)
        $p = Get-ItemProperty -Path $k
        foreach ($prop in $p.PSObject.Properties) {
            if ($prop.Name -notlike 'PS*') {
                W ("     {0} = {1}" -f $prop.Name, $prop.Value)
            }
        }
    }
}

W ''
W "--- startup folders ---"
foreach ($sf in @(
        [Environment]::GetFolderPath('Startup'),
        [Environment]::GetFolderPath('CommonStartup'))) {
    W ("[{0}]" -f $sf)
    Get-ChildItem -Path $sf -Force | ForEach-Object { W ("     {0}" -f $_.Name) }
}

# ----------------------------------------------------------------------------
Head "4. SERVICES with a script host in the path"
try {
    foreach ($s in Get-CimInstance Win32_Service) {
        if ("$($s.PathName)" -match '(?i)(powershell|pwsh|cmd\.exe|wscript|cscript|mshta|\.bat|\.cmd|\.vbs|\.ps1)') {
            W ("{0}  ({1})  start={2}  state={3}" -f $s.Name, $s.DisplayName, $s.StartMode, $s.State)
            W ("     path: {0}" -f $s.PathName)
        }
    }
} catch { W "service scan failed: $_" }

# ----------------------------------------------------------------------------
Head "5. WMI PERSISTENT EVENT SUBSCRIPTIONS (a classic hidden trigger)"
try {
    $any = $false
    foreach ($f in Get-CimInstance -Namespace root\subscription -ClassName __EventFilter) {
        $any = $true
        W ("FILTER  {0}" -f $f.Name)
        W ("     query: {0}" -f $f.Query)
    }
    foreach ($c in Get-CimInstance -Namespace root\subscription -ClassName __EventConsumer) {
        W ("CONSUMER {0}  ({1})" -f $c.Name, $c.CimClass.CimClassName)
        if ($c.CommandLineTemplate) { W ("     cmd: {0}" -f $c.CommandLineTemplate) }
        if ($c.ScriptText)          { W ("     script: {0}" -f $c.ScriptText) }
    }
    foreach ($b in Get-CimInstance -Namespace root\subscription -ClassName __FilterToConsumerBinding) {
        W ("BINDING {0}  ->  {1}" -f $b.Filter, $b.Consumer)
    }
    if (-not $any) { W "none found" }
} catch { W "WMI subscription scan failed: $_" }

# ----------------------------------------------------------------------------
Head "6. POWERSHELL / TASK SCHEDULER EVENTS"
Try-EnableLog 'Microsoft-Windows-TaskScheduler/Operational'
Try-EnableLog 'Microsoft-Windows-PowerShell/Operational'
W ''
W "--- Windows PowerShell (classic) log, engine start/stop events ---"
try {
    $ev = Get-WinEvent -FilterHashtable @{
        LogName = 'Windows PowerShell'; Id = 400, 403, 600
        StartTime = (Get-Date).AddDays(-1)
    } -MaxEvents 200 -ErrorAction Stop
    W ("events in last 24h: {0}" -f @($ev).Count)
    $ev | Group-Object Id | ForEach-Object {
        W ("  Id {0}: {1} events" -f $_.Name, $_.Count)
    }
    $ev | Select-Object -First 40 | ForEach-Object {
        W ("  {0}  Id={1}  {2}" -f $_.TimeCreated, $_.Id, ($_.Message -replace "`r?`n", ' '))
    }
} catch { W "classic log: no events or not accessible" }

W ''
W "--- Microsoft-Windows-PowerShell/Operational, recent events ---"
try {
    $ev2 = Get-WinEvent -FilterHashtable @{
        LogName = 'Microsoft-Windows-PowerShell/Operational'
        StartTime = (Get-Date).AddHours(-6)
    } -MaxEvents 120 -ErrorAction Stop
    W ("events in last 6h: {0}" -f @($ev2).Count)
    $ev2 | Group-Object Id | Sort-Object Count -Descending | ForEach-Object {
        W ("  Id {0}: {1} events" -f $_.Name, $_.Count)
    }
    $ev2 | Select-Object -First 30 | ForEach-Object {
        W ("  {0}  Id={1}  {2}" -f $_.TimeCreated, $_.Id, ($_.Message -replace "`r?`n", ' '))
    }
} catch { W "PowerShell/Operational: no events or not accessible" }

W ''
W "--- TaskScheduler/Operational: recently launched tasks ---"
try {
    $ev3 = Get-WinEvent -FilterHashtable @{
        LogName = 'Microsoft-Windows-TaskScheduler/Operational'
        Id = 129, 100, 200, 201
        StartTime = (Get-Date).AddHours(-12)
    } -MaxEvents 200 -ErrorAction Stop
    W ("events in last 12h: {0}" -f @($ev3).Count)
    $ev3 | Select-Object -First 60 | ForEach-Object {
        W ("  {0}  Id={1}  {2}" -f $_.TimeCreated, $_.Id, ($_.Message -replace "`r?`n", ' '))
    }
} catch { W "TaskScheduler/Operational: no events or not accessible" }

W ''
W "--- Security 4688 (process creation) - needs audit policy, may be empty ---"
try {
    $ev4 = Get-WinEvent -FilterHashtable @{
        LogName = 'Security'; Id = 4688; StartTime = (Get-Date).AddHours(-6)
    } -MaxEvents 200 -ErrorAction Stop
    $ev4 | Where-Object { $_.Message -match '(?i)(powershell|cmd\.exe|wscript|cscript|mshta)' } |
        Select-Object -First 40 | ForEach-Object {
            W ("  {0}  {1}" -f $_.TimeCreated, ($_.Message -replace "`r?`n", ' '))
        }
} catch { W "Security log: not accessible (normal without audit policy)" }

# ----------------------------------------------------------------------------
Head "7. OTHER PERSISTENCE / MALWARE-FAVOURITE SPOTS"
$spots = @(
    'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon',
    'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options',
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Browser Helper Objects',
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer\Run',
    'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer\Run'
)
foreach ($k in $spots) {
    if (Test-Path $k) {
        W ("[{0}]" -f $k)
        if ($k -like '*Image File Execution Options') {
            Get-ChildItem $k | ForEach-Object {
                $d = (Get-ItemProperty $_.PSPath).Debugger
                if ($d) { W ("     IFEO {0} -> {1}" -f $_.PSChildName, $d) }
            }
        } else {
            $p = Get-ItemProperty -Path $k
            foreach ($prop in $p.PSObject.Properties) {
                if ($prop.Name -notlike 'PS*') {
                    W ("     {0} = {1}" -f $prop.Name, $prop.Value)
                }
            }
        }
    }
}
W ''
W "--- AppInit_DLLs ---"
foreach ($k in @(
        'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows',
        'HKLM:\SOFTWARE\Wow6432Node\Microsoft\Windows NT\CurrentVersion\Windows')) {
    if (Test-Path $k) {
        $p = Get-ItemProperty $k
        W ("[{0}]  AppInit_DLLs='{1}'  LoadAppInit_DLLs={2}" -f $k, $p.AppInit_DLLs, $p.LoadAppInit_DLLs)
    }
}

# ----------------------------------------------------------------------------
Head ("8. LIVE WATCH - {0} minute(s). DO NOT CLOSE THIS WINDOW." -f $Minutes)
W "every console/script-host process that starts is recorded below"
W ""

$deadline = (Get-Date).AddMinutes($Minutes)
$known    = @{}
$logged   = New-Object System.Collections.Generic.List[string]

# seed with our own process so the diagnostic window doesn't log itself as a hit
$known[[int]$PID] = $true

# seed with everything already running, so we only report NEW appearances
try {
    foreach ($p in Get-CimInstance Win32_Process -Filter $filterNames -Property ProcessId) {
        $known[[int]$p.ProcessId] = $true
    }
} catch { }
W ("pre-existing console processes ignored: {0}" -f $known.Count)
W "waiting for NEW windows to appear..."

function Get-ProcMap {
    $map = @{}
    foreach ($p in Get-CimInstance Win32_Process -Property ProcessId, Name, CommandLine) {
        $map[[int]$p.ProcessId] = $p
    }
    return $map
}

# WMI process-start trace: catches windows shorter than the polling interval.
$haveTrace = $false
try {
    Unregister-Event -SourceIdentifier FLASHWATCH -ErrorAction SilentlyContinue
    Register-CimIndicationEvent -Query 'SELECT * FROM Win32_ProcessStartTrace' `
        -SourceIdentifier FLASHWATCH -ErrorAction Stop | Out-Null
    $haveTrace = $true
    W "WMI process-start trace: ON (catches very short-lived windows)"
} catch {
    $haveTrace = $false
    W "WMI process-start trace: OFF (needs admin) - relying on polling only"
}

function Record-Hit {
    param([string]$source, [string]$name, [int]$procId, [int]$ppid, [string]$cmdline)
    if ($known.ContainsKey($procId)) { return }
    $known[$procId] = $true

    $parentName = ''
    $parentCmd  = ''
    try {
        $pp = Get-ProcMap
        if ($pp.ContainsKey($ppid)) {
            $parentName = $pp[$ppid].Name
            $parentCmd  = $pp[$ppid].CommandLine
        }
    } catch { }

    $line = "[{0}] {1} PID={2} parent={3}(PID {4})  via {5}" -f `
        (Get-Date -Format 'HH:mm:ss.fff'), $name, $procId, $parentName, $ppid, $source
    $logged.Add($line)
    W $line
    if ($cmdline)   { W ("        cmdline: {0}" -f $cmdline) }
    if ($parentCmd) { W ("        parent : {0}" -f $parentCmd) }
}

$nextStatus = (Get-Date).AddSeconds(20)
$poll = 350

while ((Get-Date) -lt $deadline) {

    if ($haveTrace) {
        $evts = Get-Event -SourceIdentifier FLASHWATCH -ErrorAction SilentlyContinue
        foreach ($e in $evts) {
            $ne = $e.SourceEventArgs.NewEvent
            $nm = ([string]$ne.ProcessName).ToLower()
            if ($consoleNames -contains $nm) {
                $cpid = [int]$ne.ProcessID
                $cline = ''
                try {
                    $q = Get-CimInstance Win32_Process -Filter "ProcessId=$cpid" -Property CommandLine
                    if ($q) { $cline = [string]$q.CommandLine }
                } catch { }
                Record-Hit -source 'trace' -name $nm -procId $cpid `
                    -ppid ([int]$ne.ParentProcessID) -cmdline $cline
            }
            Remove-Event -EventIdentifier $e.EventIdentifier -ErrorAction SilentlyContinue
        }
    }

    try {
        $alive = Get-CimInstance Win32_Process -Filter $filterNames `
            -Property ProcessId, Name, CommandLine, ParentProcessId
        foreach ($p in $alive) {
            $id = [int]$p.ProcessId
            if (-not $known.ContainsKey($id)) {
                Record-Hit -source 'poll' -name $p.Name -procId $id `
                    -ppid ([int]$p.ParentProcessId) -cmdline ([string]$p.CommandLine)
            }
        }
    } catch { }

    if ((Get-Date) -gt $nextStatus) {
        $left = [int]($deadline - (Get-Date)).TotalSeconds
        Write-Host ("watching... {0}s left, hits so far: {1}" -f $left, $logged.Count)
        $nextStatus = (Get-Date).AddSeconds(20)
    }

    Start-Sleep -Milliseconds $poll
}

if ($haveTrace) {
    Unregister-Event -SourceIdentifier FLASHWATCH -ErrorAction SilentlyContinue
}

W ''
W "--- WATCH SUMMARY ---"
W ("total console/script-host starts observed: {0}" -f $logged.Count)
if ($logged.Count -eq 0) {
    W "nothing observed in this window - try again for longer, or right when it happens"
} else {
    W ''
    W "grouped by parent process:"
    $logged | ForEach-Object {
        if ($_ -match 'parent=([^\(]+)\(') { $matches[1].Trim() } else { 'unknown' }
    } | Group-Object | Sort-Object Count -Descending | ForEach-Object {
        W ("  {0,4} x  {1}" -f $_.Count, $_.Name)
    }
}

# ----------------------------------------------------------------------------
Head "DONE"
W ("report file: {0}" -f $report)
W ''
W "Send this whole file back for analysis."

Write-Host ''
Write-Host "DONE. Report saved to:" -ForegroundColor Green
Write-Host $report -ForegroundColor Green
Write-Host ''
Read-Host "Press Enter to close"
