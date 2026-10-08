# Restart Macroribai: close only this project's main.py, then start it again.
$main = Join-Path (Split-Path $PSScriptRoot -Parent) "main.py"
$procs = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*Full Macro\main.py*" -and $_.CommandLine -notlike "*--instance*" }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 500
$pyw = (Get-Command pythonw).Source
Start-Process -FilePath $pyw -ArgumentList "`"$main`"" -WorkingDirectory (Split-Path $main -Parent)
Start-Sleep -Seconds 2
$now = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*Full Macro\main.py*" -and $_.CommandLine -notlike "*--instance*" }
"closed: $(@($procs).Count)  running now: $(@($now).Count)"
