@echo off
setlocal
set "ECHEMSPAN_ORIGIN_SCRIPT="
set "ECHEMSPAN_ORIGIN_HOST="
start "" "%~dp0bin\EchemSpan-Symmetric.exe" --workspace tafel
