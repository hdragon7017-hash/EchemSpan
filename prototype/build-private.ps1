$ErrorActionPreference = 'Stop'
$old = $env:CARGO_ENCODED_RUSTFLAGS
Push-Location $PSScriptRoot
try {
    $flags = @()
    if ($old) { $flags += $old.Split([char]31) }
    elseif ($env:RUSTFLAGS) { $flags += $env:RUSTFLAGS.Split(' ') }
    $roots = @($PSScriptRoot, (Split-Path $PSScriptRoot), $env:CARGO_HOME, $env:RUSTUP_HOME, $env:USERPROFILE, $env:TEMP)
    foreach ($root in ($roots | Where-Object { $_ } | Sort-Object Length -Descending)) {
        $flags += "--remap-path-prefix=$root=/build"
        $flags += "--remap-path-prefix=$($root.Replace('\','/'))=/build"
    }
    $env:CARGO_ENCODED_RUSTFLAGS = $flags -join [char]31
    cargo build --release --locked
    if ($LASTEXITCODE) { throw 'Native build failed' }
    $target = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { 'target' }
    $candidate = Join-Path $target 'release/EchemSpan-Symmetric.exe'
    & python ../validation/check_release_privacy.py --binary $candidate
    if ($LASTEXITCODE) { throw 'Review embedded paths before packaging' }
    Copy-Item -LiteralPath $candidate -Destination bin/EchemSpan-Symmetric.exe
} finally {
    $env:CARGO_ENCODED_RUSTFLAGS = $old
    Pop-Location
}
