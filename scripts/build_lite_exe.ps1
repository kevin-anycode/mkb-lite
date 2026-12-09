# Build a standalone Windows executable for the lite (open-source) edition.
#
# Output: dist\lite\mkb-lite.exe  (single file, frontend embedded, no models)
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\build_lite_exe.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\build_lite_exe.ps1 -SkipFrontend
#
# Notes:
# - Local models are NOT bundled: run `mkb-lite.exe serve ...` and install the
#   model from the app (Settings -> Local AI), or set MKB_MODEL_BUNDLE to a
#   directory containing a prepared model bundle.
# - Audio transcription needs the optional `faster-whisper` package; it is not
#   installed by default, so that action reports a clear error at runtime.

[CmdletBinding()]
param([switch]$SkipFrontend)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot

try {
  $python = Join-Path $repoRoot ".venv\Scripts\python.exe"
  if (-not (Test-Path $python)) {
    Write-Host "[build] creating virtual environment (uv sync --frozen)"
    uv sync --frozen
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }
  }

  if (-not $SkipFrontend) {
    Write-Host "[build] building frontend"
    Push-Location (Join-Path $repoRoot "apps\desktop")
    try {
      if (-not (Test-Path "node_modules")) {
        npm ci
        if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
      }
      npm run build
      if ($LASTEXITCODE -ne 0) { throw "frontend build failed" }
    }
    finally {
      Pop-Location
    }
  }

  $frontendDist = Join-Path $repoRoot "apps\desktop\dist"
  if (-not (Test-Path (Join-Path $frontendDist "index.html"))) {
    throw "frontend dist missing; run without -SkipFrontend"
  }

  $outputDirectory = Join-Path $repoRoot "dist\lite"
  $workDirectory = Join-Path $repoRoot "build\pyinstaller"
  New-Item -ItemType Directory -Force -Path $outputDirectory | Out-Null

  # A stale .pkg from a previous run can be locked by Defender; retry deletes.
  $stalePkg = Join-Path $workDirectory "mkb-lite\mkb-lite.pkg"
  for ($attempt = 0; $attempt -lt 5 -and (Test-Path $stalePkg); $attempt++) {
    try { Remove-Item $stalePkg -Force -ErrorAction Stop }
    catch { Start-Sleep -Seconds 2 }
  }

  Write-Host "[build] running PyInstaller (this takes a few minutes)"
  & $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --name mkb-lite `
    --icon (Join-Path $repoRoot "apps\desktop\public\favicon.ico") `
    --hidden-import python_multipart `
    --hidden-import multipart `
    --hidden-import keyring `
    --hidden-import keyring.backends.Windows `
    --collect-all keyring `
    --collect-all rapidocr_onnxruntime `
    --collect-all onnxruntime `
    --add-data "$(Join-Path $repoRoot 'src\mkb_core\service\migrations');mkb_core/service/migrations" `
    --add-data "$(Join-Path $repoRoot 'src\mkb_core\storage\schema.sql');mkb_core/storage" `
    --add-data "$(Join-Path $repoRoot 'src\mkb_core\models\builtin-catalog.json');mkb_core/models" `
    --add-data "$frontendDist;frontend" `
    --distpath $outputDirectory `
    --workpath $workDirectory `
    --specpath $workDirectory `
    (Join-Path $repoRoot "src\mkb_core\__main__.py")

  if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

  $exe = Join-Path $outputDirectory "mkb-lite.exe"
  if (-not (Test-Path $exe)) { throw "expected output missing: $exe" }

  & $exe --help | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "built executable failed to start (--help)" }

  $sizeMb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
  Write-Host "[build] done: $exe ($sizeMb MB)"
  Write-Host "[build] run: `"$exe`" serve --data-root `"$env:APPDATA\com.mkb.desktop`" --host 127.0.0.1 --port 7490"
}
finally {
  Pop-Location
}
