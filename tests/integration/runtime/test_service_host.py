import json
import sys
import time
from pathlib import Path

import pytest

from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.runtime.model_host import ModelHost
from mkb_core.runtime.service_host import ImportWorkerLoop, ServiceHost, startup_payload
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import ImportRequest, JobService


def test_service_host_rejects_non_loopback_bind(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="loopback"):
        ServiceHost(data_root=tmp_path, host="0.0.0.0", port=0)


def test_startup_payload_contains_no_token_or_local_path(tmp_path: Path) -> None:
    payload = startup_payload(port=43123, schema_version=2, model_status="UNAVAILABLE")

    serialized = json.dumps(payload)
    assert payload["port"] == 43123
    assert payload["schema_version"] == 2
    assert "token" not in serialized.casefold()
    assert str(tmp_path) not in serialized


def test_model_host_starts_and_stops_fake_local_server(tmp_path: Path) -> None:
    script = tmp_path / "fake_llama.py"
    script.write_text(
        """
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer

parser = argparse.ArgumentParser()
parser.add_argument('--model')
parser.add_argument('--host')
parser.add_argument('--port', type=int)
args = parser.parse_args()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == '/health' else 404)
        self.end_headers()
    def log_message(self, format, *args):
        pass

HTTPServer((args.host, args.port), Handler).serve_forever()
""".strip(),
        encoding="utf-8",
    )
    model = tmp_path / "model.gguf"
    model.write_bytes(b"model")
    host = ModelHost(
        executable=Path(sys.executable),
        model_path=model,
        logs_directory=tmp_path / "logs",
        command_prefix=(str(script),),
        startup_timeout_seconds=5,
    )

    status = host.start()
    pid = host.pid
    host.stop()

    assert status == "READY"
    assert pid is not None
    assert host.status == "STOPPED"
    assert host.pid is None


def test_model_host_applies_fixed_memory_safe_runtime_arguments(tmp_path: Path) -> None:
    script = tmp_path / "recording_llama.py"
    record = tmp_path / "arguments.json"
    script.write_text(
        """
import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

parser = argparse.ArgumentParser()
parser.add_argument('--record')
parser.add_argument('--model')
parser.add_argument('--host')
parser.add_argument('--port', type=int)
parser.add_argument('--ctx-size', type=int)
parser.add_argument('--parallel', type=int)
parser.add_argument('--jinja', action='store_true')
args = parser.parse_args()
with open(args.record, 'w', encoding='utf-8') as output:
    json.dump({'ctx': args.ctx_size, 'parallel': args.parallel, 'jinja': args.jinja}, output)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == '/health' else 404)
        self.end_headers()
    def log_message(self, format, *args):
        pass

HTTPServer((args.host, args.port), Handler).serve_forever()
""".strip(),
        encoding="utf-8",
    )
    model = tmp_path / "model.gguf"
    model.write_bytes(b"model")
    host = ModelHost(
        executable=Path(sys.executable),
        model_path=model,
        logs_directory=tmp_path / "logs",
        command_prefix=(str(script), "--record", str(record)),
        extra_arguments=("--ctx-size", "4096", "--parallel", "1", "--jinja"),
        startup_timeout_seconds=5,
    )
    try:
        assert host.start() == "READY"
        assert json.loads(record.read_text(encoding="utf-8")) == {
            "ctx": 4096,
            "parallel": 1,
            "jinja": True,
        }
    finally:
        host.stop()


def test_missing_model_keeps_runtime_available_for_search(tmp_path: Path) -> None:
    host = ModelHost(
        executable=tmp_path / "llama-server.exe",
        model_path=tmp_path / "missing.gguf",
        logs_directory=tmp_path / "logs",
    )

    assert host.start() == "UNAVAILABLE"
    assert host.pid is None


def test_model_host_restarts_once_after_unexpected_crash(tmp_path: Path) -> None:
    script = tmp_path / "crashing_llama.py"
    counter = tmp_path / "starts.txt"
    script.write_text(
        """
import argparse
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--counter')
parser.add_argument('--model')
parser.add_argument('--host')
parser.add_argument('--port', type=int)
args = parser.parse_args()
counter = Path(args.counter)
counter.write_text(counter.read_text() + '1\\n' if counter.exists() else '1\\n')

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def log_message(self, format, *args):
        pass

server = HTTPServer((args.host, args.port), Handler)
threading.Timer(0.3, server.shutdown).start()
server.serve_forever()
""".strip(),
        encoding="utf-8",
    )
    model = tmp_path / "model.gguf"
    model.write_bytes(b"model")
    host = ModelHost(
        executable=Path(sys.executable),
        model_path=model,
        logs_directory=tmp_path / "logs",
        command_prefix=(str(script), "--counter", str(counter)),
        startup_timeout_seconds=5,
    )
    try:
        assert host.start() == "READY"
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and counter.read_text().count("1") < 2:
            time.sleep(0.1)
        assert counter.read_text().count("1") >= 2
    finally:
        host.stop()


def test_import_worker_loop_processes_queued_jobs(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    source = tmp_path / "note.txt"
    source.write_text("项目编号 XM-2026-001", encoding="utf-8")
    jobs = JobService(database)
    job = jobs.enqueue_import(
        ImportRequest(knowledge_base_id=knowledge_base.id, paths=(source,))
    )
    loop = ImportWorkerLoop(
        ImportWorker(jobs, catalog, tmp_path / "indexes", HashEmbeddingProvider()),
        poll_seconds=0.01,
    )
    try:
        loop.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and jobs.get(job.id).status in {
            "PENDING",
            "RUNNING",
        }:
            time.sleep(0.02)
        assert jobs.get(job.id).status == "COMPLETED"
    finally:
        loop.stop()
        database.close()
