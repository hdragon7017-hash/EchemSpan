[CmdletBinding()]
param(
    [string]$OutputDirectory = "dist",
    [string]$NativeExe
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$outputPath = if ([System.IO.Path]::IsPathRooted($OutputDirectory)) {
    $OutputDirectory
} else {
    Join-Path $projectRoot $OutputDirectory
}

if (-not $NativeExe) {
    & python (Join-Path $projectRoot 'validation/check_bundle.py') (Join-Path $projectRoot 'dist/EchemSpan.exe')
    if ($LASTEXITCODE -ne 0) { throw 'Installed files differ from the reviewed distribution.' }
    $NativeExe = Join-Path $projectRoot 'dist/EchemSpan.exe'
}
$NativeExe = (Resolve-Path -LiteralPath $NativeExe).Path
$nativeLoader = Join-Path $projectRoot "dist\WebView2Loader.dll"
$destination = Join-Path $outputPath "EchemSpan.exe"
$loader = Join-Path $outputPath "WebView2Loader.dll"
foreach ($file in @($NativeExe, $nativeLoader)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing native input: $file" }
}
if (-not (Test-Path -LiteralPath $outputPath)) {
    New-Item -ItemType Directory -Path $outputPath | Out-Null
}
# Test the exact pair in isolation before updating the public executable.
$stage = Join-Path $outputPath (".stage-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $stage | Out-Null
$entry = Join-Path $stage "EchemSpan.exe"
$stagedLoader = Join-Path $stage "WebView2Loader.dll"
try {
    Copy-Item -LiteralPath $NativeExe -Destination $entry
    Copy-Item -LiteralPath $nativeLoader -Destination $stagedLoader
    if ((Get-Item -LiteralPath $entry).Length + (Get-Item -LiteralPath $stagedLoader).Length -gt 16MB) {
        throw "The native application is larger than 16 MiB."
    }
    & python (Join-Path $projectRoot 'validation/check_release_privacy.py') --stage $stage
    if ($LASTEXITCODE -ne 0) { throw 'Privacy audit failed before installation.' }
    $probe = Start-Process -FilePath $entry -ArgumentList "--self-test" -WorkingDirectory $stage -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput (Join-Path $stage "test.json")
    if ($probe.ExitCode -ne 0) { throw "Native self-test failed ($($probe.ExitCode))." }
    $report = Get-Content -LiteralPath (Join-Path $stage "test.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($report.error -or $report.routes.Count -ne 8 -or $report.overflow) { throw "Invalid native home or workspace test." }
    if ((Test-Path -LiteralPath $loader) -and ((Get-FileHash -LiteralPath $loader).Hash -ne (Get-FileHash -LiteralPath $stagedLoader).Hash)) {
        throw "The loader differs. Verify the WebView2 loader before replacing it."
    }
    if (-not (Test-Path -LiteralPath $loader)) { [IO.File]::Move($stagedLoader, $loader) }
    if (Test-Path -LiteralPath $destination) {
        if ((Get-FileHash -LiteralPath $entry).Hash -eq (Get-FileHash -LiteralPath $destination).Hash) {
            Write-Host "Verified: $destination"
            return
        }
        [IO.File]::Replace($entry, $destination, [System.Management.Automation.Language.NullString]::Value)
    } else {
        [IO.File]::Move($entry, $destination)
    }
    Write-Host "Created: $destination"
} finally {
    foreach ($file in @($entry, $stagedLoader, (Join-Path $stage "test.json"))) {
        if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file -Force }
    }
    if ((Test-Path -LiteralPath $stage) -and -not (Get-ChildItem -LiteralPath $stage -Force)) {
        [IO.Directory]::Delete($stage)
    }
}
