# MemoryManager.exe 빌드 스크립트
# 사용법 (프로젝트 폴더에서):  powershell -ExecutionPolicy Bypass -File tools\build.ps1
# 결과물: dist\MemoryManager.exe

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check pyinstaller
if (-not (Test-Path app.ico)) { python tools\make_icon.py }

.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name MemoryManager `
    --icon app.ico `
    --add-data "app.ico;." `
    --version-file tools\version_info.txt `
    memory_manager.py

Get-Item dist\MemoryManager.exe | Select-Object Name, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 1) } }
