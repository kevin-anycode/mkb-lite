from pathlib import Path

from mkb_core.benchmark.environment import capture_environment


def test_environment_capture_excludes_user_paths(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("platform.platform", lambda: "Windows-11-test")
    monkeypatch.setattr("platform.processor", lambda: "Test CPU")
    monkeypatch.setattr("platform.python_version", lambda: "3.12.12")
    monkeypatch.setattr("psutil.cpu_count", lambda logical=True: 16 if logical else 8)
    memory = type("Memory", (), {"total": 16_000, "available": 8_000})()
    disk = type("Disk", (), {"free": 100_000})()
    monkeypatch.setattr("psutil.virtual_memory", lambda: memory)
    monkeypatch.setattr("psutil.disk_usage", lambda path: disk)

    result = capture_environment(tmp_path, gpu_detector=lambda: None)

    assert result == {
        "windows_version": "Windows-11-test",
        "cpu_model": "Test CPU",
        "physical_cores": 8,
        "logical_cores": 16,
        "total_ram_bytes": 16_000,
        "available_ram_bytes": 8_000,
        "gpu": "none",
        "python_version": "3.12.12",
        "free_disk_bytes": 100_000,
    }
    assert "asus" not in str(result).lower()
    assert str(tmp_path) not in str(result)
