$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$PrivFile = Join-Path $env:LOCALAPPDATA "Macroribai-dev\ed25519_private_key.txt"

if (-not (Test-Path $PrivFile)) {
    throw "Missing private key file: $PrivFile. Run: python tools/license_keys.py"
}

Write-Host "`n[1/6] Checking Cloudflare Wrangler login..." -ForegroundColor Cyan
$who = & npx --yes wrangler whoami 2>&1 | Out-String
if ($LASTEXITCODE -ne 0 -or $who -match "not authenticated") {
    & npx --yes wrangler login
    if ($LASTEXITCODE -ne 0) { throw "Wrangler login failed." }
}

Write-Host "`n[2/6] Finding or creating D1 database 'macroribai-licenses'..." -ForegroundColor Cyan
$d1ListJson = (& npx --yes wrangler d1 list --json 2>$null) | Out-String
$dbId = $null
if ($d1ListJson) {
    try {
        $dbs = $d1ListJson | ConvertFrom-Json
        $hit = $dbs | Where-Object { $_.name -eq "macroribai-licenses" } | Select-Object -First 1
        if ($hit) { $dbId = $hit.uuid }
    } catch {}
}
if (-not $dbId) {
    $createOut = (& npx --yes wrangler d1 create macroribai-licenses 2>&1) | Out-String
    Write-Host $createOut
    if ($createOut -match 'database_id\s*=\s*"([0-9a-fA-F-]+)"') {
        $dbId = $Matches[1]
    }
}
if (-not $dbId) {
    throw "Could not determine D1 database_id. Check Wrangler output above."
}

$tomlPath = Join-Path $PSScriptRoot "wrangler.toml"
$toml = Get-Content $tomlPath -Raw -Encoding UTF8
$toml = [regex]::Replace($toml, 'database_id\s*=\s*"[^"]*"', "database_id = `"$dbId`"")
Set-Content -Path $tomlPath -Value $toml -Encoding UTF8 -NoNewline
Write-Host "Updated wrangler.toml database_id = $dbId" -ForegroundColor Green

Write-Host "`n[3/6] Applying database schema.sql..." -ForegroundColor Cyan
& npx --yes wrangler d1 execute macroribai-licenses --remote --file=schema.sql --yes
if ($LASTEXITCODE -ne 0) { throw "Schema migration failed." }

Write-Host "`n[4/6] Uploading ED25519_PRIVATE_KEY secret to Cloudflare..." -ForegroundColor Cyan
$privKey = (Get-Content $PrivFile -Raw).Trim()
$privKey | & npx --yes wrangler secret put ED25519_PRIVATE_KEY
if ($LASTEXITCODE -ne 0) { throw "Failed setting ED25519_PRIVATE_KEY." }

Write-Host "`n[5/6] Set your ADMIN_SECRET password (remember this for /admin & CLI)..." -ForegroundColor Yellow
& npx --yes wrangler secret put ADMIN_SECRET
if ($LASTEXITCODE -ne 0) { throw "Failed setting ADMIN_SECRET." }

Write-Host "`n[6/6] Deploying Worker to Cloudflare..." -ForegroundColor Cyan
$deployOut = (& npx --yes wrangler deploy 2>&1) | Out-String
Write-Host $deployOut
if ($LASTEXITCODE -ne 0) { throw "Wrangler deploy failed." }

if ($deployOut -match '(https://[a-zA-Z0-9.-]+\.workers\.dev)') {
    $workerUrl = $Matches[1]
    $licPy = Join-Path $RepoRoot "macroribai\licensing.py"
    $src = Get-Content $licPy -Raw -Encoding UTF8
    $src = [regex]::Replace($src, 'LICENSE_SERVER_URL\s*=\s*"[^"]*"', "LICENSE_SERVER_URL = `"$workerUrl`"")
    Set-Content -Path $licPy -Value $src -Encoding UTF8 -NoNewline
    Write-Host "`nDONE! Worker live at: $workerUrl" -ForegroundColor Green
    Write-Host "LICENSE_SERVER_URL in macroribai\licensing.py has been updated automatically!" -ForegroundColor Green
    Write-Host "Admin dashboard: $workerUrl/admin" -ForegroundColor Cyan
}
