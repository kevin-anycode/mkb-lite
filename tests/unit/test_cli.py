import contextlib
import winreg

from typer.testing import CliRunner

from mkb_core.cli import app


def test_version_is_a_named_subcommand() -> None:
    result = CliRunner().invoke(app, ["version"])

    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "0.1.0"


def test_run_command_writes_benchmark_report(tmp_path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "note.txt").write_text("本地知识库", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        """{
          "schema_version": 1,
          "documents": [{"path": "corpus/note.txt", "knowledge_base_id": "work"}],
          "queries": [{
            "id": "q1", "text": "本地知识库", "category": "exact",
            "expected_source": "corpus/note.txt"
          }]
        }""",
        encoding="utf-8",
    )
    report = tmp_path / "report.json"

    result = CliRunner().invoke(
        app,
        [
            "run",
            "--manifest",
            str(manifest),
            "--state",
            str(tmp_path / "state"),
            "--report",
            str(report),
        ],
    )

    assert result.exit_code == 0, result.output
    assert report.exists()


def test_serve_rejects_non_loopback_host_before_starting(tmp_path) -> None:
    result = CliRunner().invoke(
        app,
        [
            "serve",
            "--data-root",
            str(tmp_path),
            "--host",
            "0.0.0.0",
        ],
    )

    assert result.exit_code != 0
    assert "loopback" in result.output

PROBE_KEYS = tuple(
    rf"Software\Classes\{target}\shell\MKBTestCli.MKB.{verb}"
    for target in ("*", "Directory")
    for verb in ("Import", "Search")
)


def _cleanup_probe_keys() -> None:
    for key_path in PROBE_KEYS:
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{key_path}\command")
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)


def test_shell_status_reports_uninstalled_by_default(tmp_path) -> None:
    result = CliRunner().invoke(
        app,
        [
            "shell",
            "status",
            "--script-path",
            str(tmp_path / "mkb-shell.ps1"),
            "--exe-path",
            str(tmp_path / "mkb-service.exe"),
            "--key-prefix",
            "MKBTestCli",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "installed=false" in result.output
    assert "keys=0/4" in result.output
    assert "command_preview=" in result.output


def test_shell_install_and_uninstall_are_idempotent_roundtrip(tmp_path) -> None:
    _cleanup_probe_keys()
    try:
        first = CliRunner().invoke(
            app,
            [
                "shell", "install",
                "--script-path", str(tmp_path / "mkb-shell.ps1"),
                "--exe-path", str(tmp_path / "mkb-service.exe"),
                "--key-prefix", "MKBTestCli",
            ],
        )
        assert first.exit_code == 0, first.output
        assert "4/4" in first.output

        # 幂等：重复安装仍成功。
        again = CliRunner().invoke(
            app,
            [
                "shell", "install",
                "--script-path", str(tmp_path / "mkb-shell.ps1"),
                "--exe-path", str(tmp_path / "mkb-service.exe"),
                "--key-prefix", "MKBTestCli",
            ],
        )
        assert again.exit_code == 0, again.output

        removed = CliRunner().invoke(
            app,
            ["shell", "uninstall", "--key-prefix", "MKBTestCli"],
        )
        assert removed.exit_code == 0, removed.output
        assert "残留 0 键" in removed.output
        # 再卸一次（幂等，不抛错）。
        once_more = CliRunner().invoke(
            app,
            ["shell", "uninstall", "--key-prefix", "MKBTestCli"],
        )
        assert once_more.exit_code == 0, once_more.output
    finally:
        _cleanup_probe_keys()


def test_shell_install_warns_when_notification_script_missing(tmp_path) -> None:
    _cleanup_probe_keys()
    try:
        result = CliRunner().invoke(
            app,
            [
                "shell", "install",
                "--script-path", str(tmp_path / "missing" / "mkb-shell.ps1"),
                "--exe-path", str(tmp_path / "mkb-service.exe"),
                "--key-prefix", "MKBTestCli",
            ],
        )

        assert result.exit_code == 0, result.output
        assert "警告：通知脚本不存在" in result.output
    finally:
        _cleanup_probe_keys()
