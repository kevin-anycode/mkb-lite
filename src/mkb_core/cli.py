import hashlib
from pathlib import Path
from typing import Annotated

# 必须放在重依赖之前：服务卡在 import / 解包时也要能留下痕迹。
from mkb_core.runtime import boot_trace

boot_trace.trace("python entry")

import psutil
import typer

from mkb_core import __version__
from mkb_core.benchmark.runner import BenchmarkRunner
from mkb_core.embedding.fastembed import FastEmbedProvider
from mkb_core.generation.answer import AnswerService
from mkb_core.generation.client import LlamaServerClient
from mkb_core.runtime.service_host import ServiceHost
from mkb_core.service.shell_integration import ShellIntegrationService

boot_trace.trace("imports loaded")

app = typer.Typer(no_args_is_help=True)
shell_app = typer.Typer(help="资源管理器右键菜单（HKCU，免管理员）。")
app.add_typer(shell_app, name="shell")


def _shell_service(
    script_path: Path | None,
    exe_path: Path | None,
    key_prefix: str,
) -> ShellIntegrationService:
    return ShellIntegrationService(
        script_path=script_path,
        exe_path=exe_path,
        key_prefix=key_prefix,
    )


@shell_app.command("install")
def shell_install(
    script_path: Annotated[
        Path | None,
        typer.Option(help="mkb-shell.ps1 的部署路径（默认 %LOCALAPPDATA%\\MKB）。"),
    ] = None,
    exe_path: Annotated[
        Path | None, typer.Option(help="菜单图标指向的 mkb-service.exe 路径。")
    ] = None,
    key_prefix: Annotated[
        str, typer.Option(help="注册表动词键名前缀（测试探针用，正式安装留空）。")
    ] = "",
) -> None:
    """注册右键菜单四键（幂等；通知脚本缺失时警告但仍注册）。"""
    status = _shell_service(script_path, exe_path, key_prefix).install()
    if not status.script_found:
        typer.echo(f"警告：通知脚本不存在：{status.script_path}", err=True)
    typer.echo(f"右键菜单已注册：{status.keys_present}/{status.keys_total} 键。")


@shell_app.command("uninstall")
def shell_uninstall(
    script_path: Annotated[Path | None, typer.Option()] = None,
    exe_path: Annotated[Path | None, typer.Option()] = None,
    key_prefix: Annotated[str, typer.Option()] = "",
) -> None:
    """移除右键菜单四键（幂等；菜单立即消失，无需重启 explorer）。"""
    status = _shell_service(script_path, exe_path, key_prefix).uninstall()
    typer.echo(f"右键菜单已移除（残留 {status.keys_present} 键）。")


@shell_app.command("status")
def shell_status(
    script_path: Annotated[Path | None, typer.Option()] = None,
    exe_path: Annotated[Path | None, typer.Option()] = None,
    key_prefix: Annotated[str, typer.Option()] = "",
) -> None:
    """查看右键菜单注册状态与命令预览。"""
    status = _shell_service(script_path, exe_path, key_prefix).status()
    typer.echo(
        f"installed={str(status.installed).lower()} "
        f"keys={status.keys_present}/{status.keys_total} "
        f"script_found={str(status.script_found).lower()}"
    )
    typer.echo(f"script={status.script_path}")
    typer.echo(f"command_preview={status.command_preview}")


@app.callback()
def main() -> None:
    """Run MKB technical validation commands."""


@app.command()
def version() -> None:
    """Print the installed MKB core version."""
    typer.echo(__version__)


@app.command("serve")
def serve(
    data_root: Annotated[Path, typer.Option(file_okay=False)],
    host: Annotated[str, typer.Option()] = "127.0.0.1",
    port: Annotated[int, typer.Option(min=0, max=65_535)] = 0,
) -> None:
    """Run the authenticated local knowledge service."""
    boot_trace.reset(data_root)
    boot_trace.trace(f"serve data_root={data_root} host={host} port={port}", data_root)
    try:
        service = ServiceHost(data_root=data_root, host=host, port=port)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--host") from error
    service.run()


@app.command("build-index")
def build_index(
    manifest: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    output: Annotated[Path, typer.Option(file_okay=False)],
    embedding_model: Annotated[str, typer.Option()] = "hash",
) -> None:
    """Build a validation index from a corpus manifest."""
    if embedding_model != "hash":
        raise typer.BadParameter("technical validation currently supports embedding-model=hash")
    report = BenchmarkRunner.for_hash_validation(output).run(manifest)
    report_path = output / "build-report.json"
    report.write_json(report_path)
    typer.echo(report_path)


@app.command("run")
def run_benchmark(
    manifest: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    state: Annotated[Path, typer.Option(file_okay=False)],
    report: Annotated[Path, typer.Option(dir_okay=False)],
) -> None:
    """Run the deterministic retrieval benchmark."""
    result = BenchmarkRunner.for_hash_validation(state).run(manifest)
    result.write_json(report)
    typer.echo(report)


@app.command("real-run")
def run_real_benchmark(
    manifest: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    state: Annotated[Path, typer.Option(file_okay=False)],
    report: Annotated[Path, typer.Option(dir_okay=False)],
    embedding_cache: Annotated[Path, typer.Option(file_okay=False)],
    model_path: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    llama_url: Annotated[str, typer.Option()],
    llama_model: Annotated[str, typer.Option()],
    embedding_model: Annotated[str, typer.Option()] = "BAAI/bge-small-zh-v1.5",
    model_license: Annotated[str, typer.Option()] = "Apache-2.0",
    quantization: Annotated[str, typer.Option()] = "Q4_K_M",
    context_size: Annotated[int, typer.Option(min=512)] = 4096,
    thread_count: Annotated[int, typer.Option(min=1)] = 8,
    llama_pid: Annotated[int | None, typer.Option(min=1)] = None,
    generated_documents: Annotated[int, typer.Option(min=0)] = 0,
) -> None:
    """Run the offline benchmark with explicitly provisioned local models."""

    embedding = FastEmbedProvider(embedding_model, embedding_cache, allow_download=False)
    answers = AnswerService(LlamaServerClient(llama_url, llama_model))
    result = BenchmarkRunner(
        state,
        embedding=embedding,
        answer_service=answers,
    ).run(
        manifest,
        performance_document_count=generated_documents or None,
    )
    digest = hashlib.sha256()
    with model_path.open("rb") as model_file:
        while block := model_file.read(1024 * 1024):
            digest.update(block)
    resources = dict(result.resources)
    if llama_pid is not None:
        memory = psutil.Process(llama_pid).memory_info()
        resources["llama_peak_rss_bytes"] = int(
            getattr(memory, "peak_wset", memory.rss)
        )
    result = result.model_copy(
        update={
            "model": {
                "filename": model_path.name,
                "sha256": digest.hexdigest(),
                "license": model_license,
                "file_size_bytes": model_path.stat().st_size,
                "quantization": quantization,
                "context_size": context_size,
                "thread_count": thread_count,
                "embedding_model": embedding_model,
                "embedding_cache_size_bytes": embedding.cache_size_bytes,
            },
            "resources": resources,
        }
    )
    result.write_json(report)
    markdown_path = report.with_suffix(".md")
    result.write_markdown(markdown_path)
    typer.echo(report)
    typer.echo(markdown_path)
    if any(value is not True for value in result.gates.values()):
        raise typer.Exit(code=2)

