param(
    [Parameter(Mandatory=$true)][string]$ApkUrl,
    [string]$Notes = 'Consent-based update checks, downloads and installation.',
    [string]$OutputFile
)
$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$versionName = (Get-Content -LiteralPath (Join-Path $projectDir 'VERSION') -Raw).Trim()
$versionCode = [int](Get-Content -LiteralPath (Join-Path $projectDir 'VERSION_CODE') -Raw).Trim()
$uri = [uri]$ApkUrl
if (-not $uri.IsAbsoluteUri -or $uri.Scheme -ne 'https' -or $uri.UserInfo -or $uri.Fragment) {
    throw 'ApkUrl must be an absolute public HTTPS download URL without embedded credentials or fragments.'
}
$apk = Join-Path $projectDir "releases\Macroribai-Android-v$versionName.apk"
if (-not (Test-Path -LiteralPath $apk -PathType Leaf)) { throw 'Build the APK before preparing its update feed.' }
if (-not $OutputFile) { $OutputFile = Join-Path $projectDir 'releases\android-update.json' }
$feed = [ordered]@{
    schemaVersion = 1
    applicationId = 'com.macroribai.android.prototype'
    versionCode = $versionCode
    versionName = $versionName
    minSdk = 34
    apkUrl = $uri.AbsoluteUri
    sha256 = (Get-FileHash -LiteralPath $apk -Algorithm SHA256).Hash.ToLowerInvariant()
    sizeBytes = (Get-Item -LiteralPath $apk).Length
    notes = $Notes
}
$json = $feed | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText([System.IO.Path]::GetFullPath($OutputFile),$json,[System.Text.UTF8Encoding]::new($false))
Write-Host "Prepared local update feed: $OutputFile"
Write-Host 'Publish the APK first, then this JSON at the configured HTTPS feed URL. Nothing was uploaded.'
