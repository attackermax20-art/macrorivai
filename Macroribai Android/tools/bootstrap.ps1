param([switch]$Build)
$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$toolDir = Join-Path $projectDir '.tools'
$downloadsDir = Join-Path $toolDir 'downloads'
New-Item -ItemType Directory -Path $downloadsDir -Force | Out-Null
$ProgressPreference = 'SilentlyContinue'

function Get-Archive($Url, $Name, $Hash = '', $Algorithm = 'SHA256') {
    $archive = Join-Path $downloadsDir $Name
    if (-not (Test-Path -LiteralPath $archive)) {
        Write-Host "Downloading $Name"
        Invoke-WebRequest -Uri $Url -OutFile $archive -UseBasicParsing
    }
    if ($Hash -and (Get-FileHash -LiteralPath $archive -Algorithm $Algorithm).Hash -ne $Hash.Trim()) {
        throw "Checksum mismatch: $Name. Remove only this archive and retry."
    }
    return $archive
}

$jdkDir = Get-ChildItem -LiteralPath $toolDir -Directory -Filter 'jdk-*' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $jdkDir) {
    $jdkZip = Get-Archive 'https://aka.ms/download-jdk/microsoft-jdk-17-windows-x64.zip' 'jdk17.zip'
    Write-Host 'Extracting portable JDK (project-local only)'
    Expand-Archive -LiteralPath $jdkZip -DestinationPath $toolDir -Force
    $jdkDir = Get-ChildItem -LiteralPath $toolDir -Directory -Filter 'jdk-*' | Select-Object -First 1
}
if (-not $jdkDir) { throw 'Portable JDK was not found after extraction.' }
$env:JAVA_HOME = $jdkDir.FullName
$env:PATH = (Join-Path $env:JAVA_HOME 'bin') + ';' + $env:PATH
$env:ANDROID_HOME = Join-Path $toolDir 'sdk'
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
$env:GRADLE_USER_HOME = Join-Path $toolDir 'gradle-home'
$sdkManager = Join-Path $env:ANDROID_HOME 'cmdline-tools\19.0\bin\sdkmanager.bat'
if (-not (Test-Path -LiteralPath $sdkManager)) {
    [xml]$repo = (Invoke-WebRequest 'https://dl.google.com/android/repository/repository2-1.xml' -UseBasicParsing).Content
    # Pin the Java SDK manager. The newer native CLI is not required for this
    # build and may depend on machine-wide bundle extraction permissions.
    $cli = $repo.'sdk-repository'.remotePackage | Where-Object { $_.path -eq 'cmdline-tools;19.0' } | Select-Object -First 1
    $archiveInfo = $cli.archives.archive | Where-Object { $_.'host-os' -eq 'windows' } | Select-Object -First 1
    $checksum = $archiveInfo.complete.checksum
    $algorithm = if ($checksum.type -eq 'sha256') { 'SHA256' } else { 'SHA1' }
    $cliZip = Get-Archive ('https://dl.google.com/android/repository/' + $archiveInfo.complete.url) 'android-cli19.zip' $checksum.'#text' $algorithm
    $cliStage = Join-Path $toolDir 'cli19-stage'
    Expand-Archive -LiteralPath $cliZip -DestinationPath $cliStage -Force
    $cliParent = Join-Path $env:ANDROID_HOME 'cmdline-tools'
    New-Item -ItemType Directory -Path $cliParent -Force | Out-Null
    Move-Item -LiteralPath (Join-Path $cliStage 'cmdline-tools') -Destination (Join-Path $cliParent '19.0')
}
Write-Host 'Installing Android build components; SDK license acceptance applies to this local development toolchain.'
(1..100 | ForEach-Object { 'y' }) | & $sdkManager --sdk_root=$env:ANDROID_HOME --licenses | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Android SDK license setup failed.' }
& $sdkManager --sdk_root=$env:ANDROID_HOME 'platforms;android-36' 'build-tools;36.0.0' 'platform-tools'
if ($LASTEXITCODE -ne 0) { throw 'Android SDK installation failed.' }
$gradleBat = Join-Path $toolDir 'gradle-8.13\bin\gradle.bat'
if (-not (Test-Path -LiteralPath $gradleBat)) {
    $hashContent = (Invoke-WebRequest 'https://services.gradle.org/distributions/gradle-8.13-bin.zip.sha256' -UseBasicParsing).Content
    $gradleHash = if ($hashContent -is [byte[]]) { [System.Text.Encoding]::UTF8.GetString($hashContent).Trim() } else { $hashContent.Trim() }
    $gradleZip = Get-Archive 'https://services.gradle.org/distributions/gradle-8.13-bin.zip' 'gradle-8.13-bin.zip' $gradleHash
    Expand-Archive -LiteralPath $gradleZip -DestinationPath $toolDir -Force
}
Write-Host 'Project-local Android build tools ready.'
if ($Build) {
    Push-Location $projectDir
    try {
        & $gradleBat --no-daemon ':app:assembleDebug' ':app:lintDebug'
        if ($LASTEXITCODE -ne 0) { throw 'Android build/checks failed.' }
    } finally { Pop-Location }
}

