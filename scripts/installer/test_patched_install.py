"""验证 patched_install 对三种输入产出正确的 install.ps1。"""
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from build_installer import patched_install

NEW_TEMPLATE = '''$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$installDir = Join-Path $env:LOCALAPPDATA "MKB"
$dataRoot = Join-Path $env:APPDATA "com.mkb.desktop"
Write-Host "[4/8] Copying local AI models..."
$source = Join-Path $here "model-bundle"
if (Test-Path $source) {
  $target = Join-Path $dataRoot "model-bundle"
  New-Item -ItemType Directory -Force -Path $target | Out-Null
  robocopy $source $target /E /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) {
    Write-Host "      model copy failed (code $LASTEXITCODE)."
  } else {
    Write-Host "      done."
  }
} else {
  Write-Host "      skipped (no model bundle in this package)."
}
Write-Host "[8/8] Starting MKB..."
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $installDir "mkb-launcher.ps1")
'''

ALREADY_PATCHED = '''param([switch]$NoPause, [switch]$SkipModels)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$installDir = Join-Path $env:LOCALAPPDATA "MKB"
'''

for label, source in (("new-template", NEW_TEMPLATE), ("already-patched", ALREADY_PATCHED)):
    result = patched_install(source)
    param_count = result.count("param(")
    has_dir_param = "$InstallDir" in result.split("\n")[0]
    has_override = "$installDir = $InstallDir.Trim()" in result
    print(f"{label}: param_blocks={param_count} first_line_has_installdir={has_dir_param} override={has_override}")
    assert param_count == 1, f"{label}: multiple param blocks!"
    assert has_dir_param, f"{label}: InstallDir param missing"
    assert has_override, f"{label}: override logic missing"
print("all patched_install variants OK")
