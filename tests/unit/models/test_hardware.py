from pathlib import Path

from mkb_core.models.hardware import HardwareDetector


def test_hardware_report_contains_capacity_without_user_or_device_identity(
    tmp_path: Path,
) -> None:
    detector = HardwareDetector(
        memory=lambda: (16 * 1024**3, 8 * 1024**3),
        disk_free=lambda _: 40 * 1024**3,
        cpu_counts=lambda: (8, 16),
        windows_version=lambda: "Windows 11",
        nvidia_probe=lambda: ("NVIDIA RTX Test", 8 * 1024**3),
    )

    report = detector.detect(tmp_path)

    assert report.total_memory_bytes == 16 * 1024**3
    assert report.free_disk_bytes == 40 * 1024**3
    assert report.nvidia_vram_bytes == 8 * 1024**3
    serialized = report.model_dump_json().casefold()
    assert "username" not in serialized
    assert str(tmp_path).casefold() not in serialized


def test_gpu_probe_failure_falls_back_to_cpu_report(tmp_path: Path) -> None:
    def unavailable_gpu() -> tuple[str | None, int | None]:
        raise TimeoutError

    detector = HardwareDetector(
        memory=lambda: (8 * 1024**3, 4 * 1024**3),
        disk_free=lambda _: 20 * 1024**3,
        cpu_counts=lambda: (4, 8),
        windows_version=lambda: "Windows 10",
        nvidia_probe=unavailable_gpu,
    )

    report = detector.detect(tmp_path)

    assert report.nvidia_gpu_name is None
    assert report.nvidia_vram_bytes is None
