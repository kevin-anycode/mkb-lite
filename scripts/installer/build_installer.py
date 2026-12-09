"""Build the single-file MKB installer (full).

Usage (after scripts/build_full_installer.ps1):
    python scripts/installer/build_installer.py

The installer is a small C# WinForms stub with the payload zip appended and a
16-byte footer (MKBZIP01 + zip length).  The stub extracts app files to %TEMP%,
unpacks model-bundle straight into %APPDATA%\\com.mkb.desktop, then runs the
patched install.ps1.

Requires Windows PowerShell 5.1, the .NET Framework csc.exe and Pillow-free
Python.  The resulting exe is unsigned; Windows SmartScreen may ask for
"more info -> run anyway".
"""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FULL_DIR = ROOT / "dist" / "MKB-0.1.2-full"
STUB_SRC = Path(__file__).with_name("mkb_setup_stub.cs")
ICON = ROOT / "scripts" / "mkb.ico"
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
TEMP = Path(tempfile.gettempdir())

# 注意与 build_full_installer.ps1 内嵌 install.ps1 第 [2/8] 步的拷贝清单、
# 以及绿色目录的实际内容保持一致：漏一个文件，装出来的机器就少一样功能。
# 此前漏过 mkb-launch-splash.png，装完首次启动 1-2 分钟毫无提示（launcher
# 没有底图会静默跳过进度窗），用户以为没装上。
APP_FILES = (
    "mkb-service.exe",
    "mkb-launcher.ps1",
    "mkb-launch-splash.png",
    "mkb-open-window.ps1",
    "mkb-shell.ps1",
    "mkb.ico",
    "uninstall.ps1",
    "卸载MKB.bat",
    "shell-install.ps1",
    "安装说明.txt",
)

OLD_MODEL = '''Write-Host "[4/8] Copying local AI models..."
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
}'''

NEW_MODEL = '''Write-Host "[4/8] Copying local AI models..."
if ($SkipModels) {
  Write-Host "      done (models already unpacked by installer)."
} else {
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
}'''

# 锚点只认「启动命令这一行」：[8/8] 前后的提示文案会经常改（双语说明等），
# 把它们绑进匹配块里，改一句文案补丁就失配（实测踩过：install.ps1: start
# block not found，setup exe 构建直接失败）。这行命令在 install.ps1 里唯一。
OLD_START = '''& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $installDir "mkb-launcher.ps1")'''

NEW_START = '''$launcher = Join-Path $installDir "mkb-launcher.ps1"
$powershell = Join-Path $env:SystemRoot "System32\\WindowsPowerShell\\v1.0\\powershell.exe"
Start-Process -FilePath $powershell -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ('"' + $launcher + '"')) -WindowStyle Hidden'''


def patched_install(text: str) -> str:
    text = text.replace("\r\n", "\n")
    if text.lstrip().startswith("param([switch]$NoPause"):
        # 已经是 patch 过的脚本：只补 InstallDir 支持（老包升级场景）。
        if "$InstallDir" not in text:
            text = text.replace(
                "param([switch]$NoPause, [switch]$SkipModels)\n",
                "param([switch]$NoPause, [switch]$SkipModels, [string]$InstallDir = \"\")\n",
                1,
            )
            text = text.replace(
                '$installDir = Join-Path $env:LOCALAPPDATA "MKB"\n',
                'if ([string]::IsNullOrWhiteSpace($InstallDir)) {\n'
                '  $installDir = Join-Path $env:LOCALAPPDATA "MKB"\n'
                "} else {\n"
                "  $installDir = $InstallDir.Trim()\n"
                "}\n",
                1,
            )
        return text

    text = text.replace(
        '$ErrorActionPreference = "Stop"\n',
        '$ErrorActionPreference = "Stop"\n'
        "trap {\n"
        '  Write-Host ""\n'
        '  Write-Host "安装失败：$_" -ForegroundColor Red\n'
        '  if (-not $NoPause) { Read-Host "按回车键退出" }\n'
        "  exit 1\n"
        "}\n",
        1,
    )
    text = "param([switch]$NoPause, [switch]$SkipModels, [string]$InstallDir = \"\")\n" + text
    text = text.replace(
        '$installDir = Join-Path $env:LOCALAPPDATA "MKB"\n',
        'if ([string]::IsNullOrWhiteSpace($InstallDir)) {\n'
        '  $installDir = Join-Path $env:LOCALAPPDATA "MKB"\n'
        "} else {\n"
        "  $installDir = $InstallDir.Trim()\n"
        "}\n",
        1,
    )
    if OLD_MODEL not in text:
        raise SystemExit("install.ps1: model block not found")
    text = text.replace(OLD_MODEL, NEW_MODEL, 1)
    text = text.replace(
        'Read-Host "Press Enter to close this window"',
        'if (-not $NoPause) { Read-Host "Press Enter to close this window" }',
        1,
    )
    if OLD_START not in text:
        raise SystemExit("install.ps1: start block not found")
    text = text.replace(OLD_START, NEW_START, 1)
    return text


def write_script(path: Path, text: str) -> None:
    body = text.replace("\r\n", "\n").replace("\n", "\r\n")
    path.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))


def compile_stub() -> Path:
    output = TEMP / "mkb-setup-full-stub.exe"
    args = [
        str(CSC),
        "/nologo",
        "/target:winexe",
        "/codepage:65001",
        "/win32icon:" + str(ICON),
        "/out:" + str(output),
        "/r:System.dll",
        "/r:System.Drawing.dll",
        "/r:System.Windows.Forms.dll",
        "/r:System.IO.Compression.dll",
        "/r:System.IO.Compression.FileSystem.dll",
        str(STUB_SRC),
    ]
    subprocess.run(args, check=True)
    return output


def build_payload(folder: Path, compression: int) -> Path:
    payload = TEMP / "_mkb-setup-payload.zip"
    if payload.exists():
        payload.unlink()
    with zipfile.ZipFile(payload, "w", compression, allowZip64=True) as archive:
        for root, dirs, files in os.walk(folder):
            dirs.sort()
            for name in sorted(files):
                full = Path(root) / name
                archive.write(full, full.relative_to(folder).as_posix())
    return payload


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build() -> None:
    if not FULL_DIR.is_dir():
        raise SystemExit("run scripts/build_full_installer.ps1 first: " + str(FULL_DIR))

    stub = compile_stub()
    source = (FULL_DIR / "install.ps1").read_text(encoding="utf-8-sig")
    write_script(FULL_DIR / "install.ps1", patched_install(source))
    payload = build_payload(FULL_DIR, zipfile.ZIP_STORED)
    output = ROOT / "dist" / "MKB-0.1.2-full-setup.exe"

    zip_size = payload.stat().st_size
    with open(output, "wb") as target:
        with open(stub, "rb") as handle:
            shutil.copyfileobj(handle, target, 8 * 1024 * 1024)
        with open(payload, "rb") as handle:
            shutil.copyfileobj(handle, target, 8 * 1024 * 1024)
        target.write(b"MKBZIP01")
        target.write(struct.pack("<q", zip_size))
    payload.unlink()

    print(
        f"{output.name}: {output.stat().st_size} bytes "
        f"({output.stat().st_size / 1024 / 1024:.1f} MB) "
        f"sha256={sha256(output)}"
    )


def main() -> None:
    build()


if __name__ == "__main__":
    main()