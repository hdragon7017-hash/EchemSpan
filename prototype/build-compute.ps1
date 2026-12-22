$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    New-Item -ItemType Directory -Force ../build/compute | Out-Null
    rustc --edition=2021 --test src/compute.rs -o ../build/compute/tests.exe
    if ($LASTEXITCODE) { throw 'Compile failed' }
    & ../build/compute/tests.exe
    if ($LASTEXITCODE) { throw 'Tests failed' }
    rustc --edition=2021 --crate-type cdylib -C opt-level=3 -C lto=fat -C codegen-units=1 -C panic=abort -C strip=symbols src/compute.rs -o ../build/compute/echemspan_compute.dll
    if ($LASTEXITCODE) { throw 'DLL build failed' }
    Copy-Item ../build/compute/echemspan_compute.dll bin/ -Force
} finally {
    Pop-Location
}
