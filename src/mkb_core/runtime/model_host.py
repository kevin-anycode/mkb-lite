from __future__ import annotations

import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import IO, Literal

import httpx

ModelStatus = Literal["STOPPED", "STARTING", "READY", "UNAVAILABLE", "FAILED"]


def _available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        return int(server.getsockname()[1])


class ModelHost:
    def __init__(
        self,
        *,
        executable: Path,
        model_path: Path,
        logs_directory: Path,
        command_prefix: tuple[str, ...] = (),
        extra_arguments: tuple[str, ...] = (),
        startup_timeout_seconds: float = 15.0,
    ) -> None:
        self._executable = executable
        self._model_path = model_path
        self._logs_directory = logs_directory
        self._command_prefix = command_prefix
        self._extra_arguments = extra_arguments
        self._startup_timeout_seconds = startup_timeout_seconds
        self._process: subprocess.Popen[bytes] | None = None
        self._log_stream: IO[bytes] | None = None
        self._port: int | None = None
        self._status: ModelStatus = "STOPPED"
        self._stop_event = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._restart_times: list[float] = []

    @property
    def status(self) -> ModelStatus:
        return self._status

    @property
    def pid(self) -> int | None:
        if self._process is None or self._process.poll() is not None:
            return None
        return self._process.pid

    @property
    def base_url(self) -> str | None:
        if self._port is None:
            return None
        return f"http://127.0.0.1:{self._port}"

    def start(self) -> ModelStatus:
        if self.pid is not None:
            return self._status
        if not self._executable.is_file() or not self._model_path.is_file():
            self._status = "UNAVAILABLE"
            return self._status

        self._stop_event.clear()
        self._logs_directory.mkdir(parents=True, exist_ok=True)
        self._close_log()
        self._log_stream = (self._logs_directory / "model-host.log").open("ab")
        if self._port is None:
            self._port = _available_port()
        command = [
            str(self._executable),
            *self._command_prefix,
            "--model",
            str(self._model_path),
            "--host",
            "127.0.0.1",
            "--port",
            str(self._port),
            *self._extra_arguments,
        ]
        creation_flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._status = "STARTING"
        try:
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=self._log_stream,
                stderr=subprocess.STDOUT,
                creationflags=creation_flags,
            )
        except OSError:
            self._close_log()
            self._status = "FAILED"
            return self._status

        deadline = time.monotonic() + self._startup_timeout_seconds
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                self._status = "FAILED"
                self._close_log()
                return self._status
            try:
                response = httpx.get(f"{self.base_url}/health", timeout=0.25)
                if response.is_success:
                    self._status = "READY"
                    self._start_monitor()
                    return self._status
            except httpx.HTTPError:
                pass
            time.sleep(0.05)

        self.stop()
        self._status = "FAILED"
        return self._status

    def stop(self) -> None:
        self._stop_event.set()
        monitor = self._monitor_thread
        if monitor is not None and monitor is not threading.current_thread():
            monitor.join(timeout=2)
        self._monitor_thread = None
        process = self._process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        self._process = None
        self._port = None
        self._close_log()
        self._status = "STOPPED"

    def _start_monitor(self) -> None:
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            return
        self._monitor_thread = threading.Thread(
            target=self._monitor,
            name="mkb-model-monitor",
            daemon=True,
        )
        self._monitor_thread.start()

    def _monitor(self) -> None:
        restart_delays = (1.0, 2.0, 5.0)
        while not self._stop_event.wait(0.1):
            process = self._process
            if self._status != "READY" or process is None or process.poll() is None:
                continue
            now = time.monotonic()
            self._restart_times = [
                restarted for restarted in self._restart_times if now - restarted < 3600
            ]
            if len(self._restart_times) >= len(restart_delays):
                self._status = "FAILED"
                self._close_log()
                return
            delay = restart_delays[len(self._restart_times)]
            if self._stop_event.wait(delay):
                return
            self._restart_times.append(time.monotonic())
            self._process = None
            self._close_log()
            self._status = "FAILED"
            self.start()

    def _close_log(self) -> None:
        if self._log_stream is not None:
            self._log_stream.close()
            self._log_stream = None
