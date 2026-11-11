param([switch]$CoreTests,[switch]$Gradle)
$ErrorActionPreference = 'Stop'
if ($Gradle) { & (Join-Path $PSScriptRoot 'tools\bootstrap.ps1') -Build }
else { & (Join-Path $PSScriptRoot 'tools\build-direct.ps1') }
if ($CoreTests) {
    $testOut = Join-Path $PSScriptRoot '.tools\core-tests'
    New-Item -ItemType Directory -Path $testOut -Force | Out-Null
    $sources = @(Get-ChildItem (Join-Path $PSScriptRoot 'app\src\main\java\com\macroribai\android\core') -Filter '*.java') + @(Get-ChildItem (Join-Path $PSScriptRoot 'tests') -Filter '*.java')
    & (Join-Path $env:JAVA_HOME 'bin\javac.exe') -d $testOut $sources.FullName
    if ($LASTEXITCODE -ne 0) { throw 'Core test compilation failed.' }
    & (Join-Path $env:JAVA_HOME 'bin\java.exe') -cp $testOut CoreTests
    if ($LASTEXITCODE -ne 0) { throw 'Core tests failed.' }
}
