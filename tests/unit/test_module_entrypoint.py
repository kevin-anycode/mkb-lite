import subprocess
import sys


def test_python_module_exposes_service_cli() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "mkb_core", "--help"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    assert result.returncode == 0
    assert "serve" in result.stdout
