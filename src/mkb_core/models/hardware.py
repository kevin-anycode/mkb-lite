from __future__ import annotations

import platform
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import psutil
from pydantic import BaseModel, ConfigDict


class HardwareReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    windows_version: str
    physical_cores: int
    logical_cores: int
    total_memory_bytes: int
    available_memory_bytes: int
    free_disk_bytes: int
    nvidia_gpu_name: str | None
    nvidia_vram_bytes: int | None


def _memory() -> tuple[int, int]:
    memory = psutil.virtual_memory()
    return int(memory.total), int(memory.available)


def _cpu_counts() -> tuple[int, int]:
    physical = psutil.cpu_count(logical=False) or 1
    logical = psutil.cpu_count(logical=True) or physical
    return physical, logical


def _nvidia_probe() -> tuple[str | None, int | None]:
    completed = subprocess.run(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        check=True,
        encoding="utf-8",
        errors="replace",
        timeout=3,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    first_line = next((line.strip() for line in completed.stdout.splitlines() if line.strip()), "")
    if not first_line or "," not in first_line:
        return None, None
    name, memory_mib = (part.strip() for part in first_line.rsplit(",", 1))
    return name or None, int(memory_mib) * 1024**2


class HardwareDetector:
    def __init__(
        self,
        *,
        memory: Callable[[], tuple[int, int]] = _memory,
        disk_free: Callable[[Path], int] = lambda path: shutil.disk_usage(path).free,
        cpu_counts: Callable[[], tuple[int, int]] = _cpu_counts,
        windows_version: Callable[[], str] = lambda: platform.platform(),
        nvidia_probe: Callable[[], tuple[str | None, int | None]] = _nvidia_probe,
    ) -> None:
        self._memory = memory
        self._disk_free = disk_free
        self._cpu_counts = cpu_counts
        self._windows_version = windows_version
        self._nvidia_probe = nvidia_probe

    def detect(self, models_root: Path) -> HardwareReport:
        total_memory, available_memory = self._memory()
        physical_cores, logical_cores = self._cpu_counts()
        try:
            gpu_name, gpu_memory = self._nvidia_probe()
        except (FileNotFoundError, OSError, subprocess.SubprocessError, TimeoutError, ValueError):
            gpu_name, gpu_memory = None, None
        return HardwareReport(
            windows_version=self._windows_version(),
            physical_cores=physical_cores,
            logical_cores=logical_cores,
            total_memory_bytes=total_memory,
            available_memory_bytes=available_memory,
            free_disk_bytes=self._disk_free(models_root),
            nvidia_gpu_name=gpu_name,
            nvidia_vram_bytes=gpu_memory,
        )
