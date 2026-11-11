param([switch]$SkipVerification)
# Dependency-free prototype build using the official Android SDK tools. The
# Gradle project remains available for Android Studio and CI. This path also
# works on Windows hosts where Java NIO loopback prevents a Gradle daemon.
$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$versionName = (Get-Content -LiteralPath (Join-Path $projectDir 'VERSION') -Raw).Trim()
$versionCode = [int](Get-Content -LiteralPath (Join-Path $projectDir 'VERSION_CODE') -Raw).Trim()
if ($versionName -notmatch '^\d+\.\d+\.\d+(-[A-Za-z0-9.-]+)?$' -or $versionCode -lt 1) { throw 'Invalid Android version metadata.' }
& (Join-Path $PSScriptRoot 'bootstrap.ps1')
$sdkDir = $env:ANDROID_HOME
$buildTools = Join-Path $sdkDir 'build-tools\36.0.0'
$androidJar = Join-Path $sdkDir 'platforms\android-36\android.jar'
$outDir = Join-Path $projectDir ('app\build\direct\' + [Guid]::NewGuid().ToString('N'))
$classesDir = Join-Path $outDir 'classes'
$generatedDir = Join-Path $outDir 'generated'
$dexDir = Join-Path $outDir 'dex'
New-Item -ItemType Directory -Path $classesDir,$generatedDir,$dexDir -Force | Out-Null
$javaBin = Join-Path $env:JAVA_HOME 'bin'
function Require-Success($Step) { if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE)." } }

& (Join-Path $buildTools 'aapt2.exe') compile --dir (Join-Path $projectDir 'app\src\main\res') -o (Join-Path $outDir 'resources.zip')
Require-Success 'Resource compilation'
[xml]$manifest = Get-Content (Join-Path $projectDir 'app\src\main\AndroidManifest.xml') -Raw
# Application ID differs from the Java namespace. Expand component classes
# before assigning the prototype ID, as Android Gradle's manifest merger does.
$androidNamespace = 'http://schemas.android.com/apk/res/android'
foreach ($component in $manifest.SelectNodes('//activity|//service|//provider')) {
    $componentName = $component.GetAttribute('name',$androidNamespace)
    if ($componentName.StartsWith('.')) { $component.SetAttribute('name',$androidNamespace,('com.macroribai.android'+$componentName)) | Out-Null }
}
$manifest.manifest.SetAttribute('package','com.macroribai.android.prototype')
foreach ($provider in $manifest.SelectNodes('//provider')) {
    $authority = $provider.GetAttribute('authorities',$androidNamespace)
    $provider.SetAttribute('authorities',$androidNamespace,$authority.Replace('${applicationId}','com.macroribai.android.prototype')) | Out-Null
}
$manifestPath = Join-Path $outDir 'AndroidManifest.xml'
$manifest.Save($manifestPath)
$unsignedApk = Join-Path $outDir 'unsigned.apk'
& (Join-Path $buildTools 'aapt2.exe') link -o $unsignedApk --manifest $manifestPath -I $androidJar --java $generatedDir --custom-package com.macroribai.android --min-sdk-version 34 --target-sdk-version 36 --version-code $versionCode --version-name $versionName (Join-Path $outDir 'resources.zip')
Require-Success 'Resource linking'
$sources = @(Get-ChildItem (Join-Path $projectDir 'app\src\main\java') -Recurse -Filter '*.java') + @(Get-ChildItem $generatedDir -Recurse -Filter '*.java')
$javacArgs = @('-encoding','UTF-8','-source','17','-target','17','-classpath',$androidJar,'-d',$classesDir) + @($sources.FullName)
$argFile = Join-Path $outDir 'javac.args'
$quotedArgs = @($javacArgs | ForEach-Object { '"' + $_.Replace('\','/').Replace('"','\"') + '"' })
[System.IO.File]::WriteAllLines($argFile,$quotedArgs,[System.Text.UTF8Encoding]::new($false))
& (Join-Path $javaBin 'javac.exe') ('@'+$argFile)
Require-Success 'Java compilation'
$classJar = Join-Path $outDir 'classes.jar'
& (Join-Path $javaBin 'jar.exe') --create --file $classJar -C $classesDir .
Require-Success 'Class packaging'
& (Join-Path $buildTools 'd8.bat') --release --min-api 34 --lib $androidJar --output $dexDir $classJar
Require-Success 'DEX conversion'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($unsignedApk,[System.IO.Compression.ZipArchiveMode]::Update)
try { foreach ($dex in Get-ChildItem $dexDir -Filter '*.dex') { [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,$dex.FullName,$dex.Name,[System.IO.Compression.CompressionLevel]::Optimal) | Out-Null } }
finally { $zip.Dispose() }
$alignedApk = Join-Path $outDir 'aligned.apk'
& (Join-Path $buildTools 'zipalign.exe') -f -p 4 $unsignedApk $alignedApk
Require-Success 'APK alignment'
$signingDir = Join-Path $projectDir '.signing'
$keyFile = Join-Path $signingDir 'prototype.jks'
New-Item -ItemType Directory -Path $signingDir -Force | Out-Null
if (-not (Test-Path -LiteralPath $keyFile)) {
    & (Join-Path $javaBin 'keytool.exe') -genkeypair -keystore $keyFile -storepass android -keypass android -alias androiddebugkey -dname 'CN=Macroribai Prototype,O=Macroribai,C=PH' -keyalg RSA -keysize 2048 -validity 10000 -storetype JKS
    Require-Success 'Prototype signing key generation'
}
$releaseDir = Join-Path $projectDir 'releases'
New-Item -ItemType Directory -Path $releaseDir -Force | Out-Null
$finalApk = Join-Path $releaseDir "Macroribai-Android-v$versionName.apk"
& (Join-Path $buildTools 'apksigner.bat') sign --ks $keyFile --ks-key-alias androiddebugkey --ks-pass pass:android --key-pass pass:android --out $finalApk $alignedApk
Require-Success 'APK signing'
if (-not $SkipVerification) {
    & (Join-Path $buildTools 'apksigner.bat') verify --verbose $finalApk
    Require-Success 'APK signature verification'
    & (Join-Path $buildTools 'zipalign.exe') -c -p 4 $finalApk
    Require-Success 'Final alignment verification'
    $badging = & (Join-Path $buildTools 'aapt.exe') dump badging $finalApk
    Require-Success 'APK manifest inspection'
    if (-not ($badging | Select-String -SimpleMatch "launchable-activity: name='com.macroribai.android.ui.MainActivity'")) {
        throw 'APK launch activity does not match the compiled Java namespace.'
    }
    if (-not ($badging | Select-String -SimpleMatch "sdkVersion:'34'")) { throw 'Unexpected minimum Android version.' }
}
Write-Host "APK: $finalApk"
Get-FileHash -LiteralPath $finalApk -Algorithm SHA256 | Format-List
