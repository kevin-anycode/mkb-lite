from __future__ import annotations

import subprocess

from mkb_core.domain.errors import ErrorCode, MkbError

_PS_PICKER = (
    "Add-Type -AssemblyName System.Windows.Forms | Out-Null;"
    "$dialog = New-Object System.Windows.Forms.FolderBrowserDialog;"
    "$dialog.Description = '选择要导入的文件夹';"
    "if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK)"
    "{ [Console]::Out.Write($dialog.SelectedPath) }"
)


def pick_folder() -> str | None:
    """Show a native folder picker and return the chosen absolute path.

    The web client cannot learn real directory paths from browser file inputs,
    so the local service raises the dialog instead — directory watching keeps
    working with genuine paths. Never blocks forever: dialogs belong to the
    interactive session that started the service.
    """
    path = _try_tkinter()
    if path is not None:
        return path or None
    return _try_powershell()


def _try_tkinter() -> str | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception:
        return None  # fall through to the PowerShell picker
    try:
        root = tk.Tk()
    except Exception:
        return None
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        chosen = filedialog.askdirectory(title="选择要导入的文件夹")
        return chosen or ""
    finally:
        root.destroy()


def _try_powershell() -> str | None:
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-STA",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _PS_PICKER,
            ],
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise MkbError(
            ErrorCode.MAIL_CONNECT_FAILED,
            "无法打开文件夹选择窗口。",
        ) from None
    if completed.returncode != 0:
        return None
    chosen = completed.stdout.strip()
    return chosen or None
