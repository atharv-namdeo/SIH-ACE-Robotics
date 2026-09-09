# Builds dist\dashboard\dashboard.exe -- bundles ffmpeg.exe and the YOLO
# model into the same folder as the exe so it runs standalone (no Python,
# no separately-installed ffmpeg needed on the target machine).
#
# Re-run this any time pluto_web_viewer.py changes; PyInstaller does not
# auto-rebuild. .env is copied alongside the exe afterward and is safe to
# hand-edit there without rebuilding.

$ErrorActionPreference = "Stop"

$ffmpeg = "C:\Users\Atharv\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0-full_build\bin\ffmpeg.exe"
if (-not (Test-Path $ffmpeg)) {
    throw "ffmpeg.exe not found at $ffmpeg -- update the path in build_exe.ps1"
}

python -m PyInstaller --name dashboard --onedir --console --noconfirm `
    --add-binary "$ffmpeg;." `
    --add-data "yolov8n_640.onnx;." `
    pluto_web_viewer.py

Copy-Item .env "dist\dashboard\.env" -Force
Write-Output "Built: dist\dashboard\dashboard.exe"
