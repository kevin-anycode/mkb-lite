"""Privacy-safe machine information for validation reports."""

from __future__ import annotations

import platform
import subprocess
from collections.abc import Callable
from pathlib import Path

import psutil


def detect_nvidia_gpu() -> str | None:
    """Return the first NVIDIA GPU name when nvidia-smi is available."""

    try:
        completed = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None

    names = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    return names[0] if names else None


def capture_environment(
    path: Path,
    gpu_detector: Callable[[], str | None] | None = None,
) -> dict[str, str | int]:
    """Capture benchmark-relevant resources without personal paths or names."""

    memory = psutil.virtual_memory()
    disk_root = path.anchor or str(path.resolve().anchor)
    disk = psutil.disk_usage(disk_root)
    detector = gpu_detector or detect_nvidia_gpu

    return {
        "windows_version": platform.platform(),
        "cpu_model": platform.processor() or "unknown",
        "physical_cores": psutil.cpu_count(logical=False) or 0,
        "logical_cores": psutil.cpu_count(logical=True) or 0,
        "total_ram_bytes": int(memory.total),
        "available_ram_bytes": int(memory.available),
        "gpu": detector() or "none",
        "python_version": platform.python_version(),
        "free_disk_bytes": int(disk.free),
    }
