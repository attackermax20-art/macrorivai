# Restart Macroribai: close this project's main.py (the main bot AND every extra LDPlayer bot), then start them again
# with the same arguments, so a change reaches all bots.
$main = Join-Path (Split-Path $PSScriptRoot -Parent) "main.py"
$procs = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*Full Macro\main.py*" }
$extras = @()
foreach ($p in $procs) {
    if ($p.CommandLine -match 'main\.py"?\s+(--instance.*)$') { $extras += $Matches[1] }
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Milliseconds 500
$pyw = (Get-Command pythonw).Source
$wd = Split-Path $main -Parent
Start-Process -FilePath $pyw -ArgumentList "`"$main`"" -WorkingDirectory $wd
foreach ($args in $extras) {
    Start-Sleep -Milliseconds 800
    Start-Process -FilePath $pyw -ArgumentList "`"$main`" $args" -WorkingDirectory $wd
}
Start-Sleep -Seconds 3
$now = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*Full Macro\main.py*" }
"closed: $(@($procs).Count)  running now: $(@($now).Count)  (extra bots restarted: $(@($extras).Count))"
