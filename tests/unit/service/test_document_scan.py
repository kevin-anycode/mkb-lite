import threading
import time

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.document_scan import DocumentScanService
from mkb_core.service.scan import ScannedFile, ScanResult


def _result(*paths: str) -> ScanResult:
    return ScanResult(
        roots=("C:\\资料",),
        items=tuple(
            ScannedFile(path=path, size_bytes=1, modified_ns=1) for path in paths
        ),
        skipped_files=2,
    )


def _wait_state(
    service: DocumentScanService, state: str, *, timeout: float = 5.0
) -> object:
    deadline = time.monotonic() + timeout
    status = service.status()
    while time.monotonic() < deadline:
        status = service.status()
        if status.state == state:
            return status
        time.sleep(0.01)
    raise AssertionError(f"未在 {timeout}s 内到达 {state}，当前 {status.state}")


def test_scan_runs_in_background_and_keeps_result() -> None:
    gate = threading.Event()

    def scanner(roots, *, max_results, on_progress, should_stop):
        on_progress(120, 3)
        gate.wait(5)
        return _result("C:\\资料\\合同.pdf", "C:\\资料\\周报.docx")

    service = DocumentScanService(scanner)
    started = service.start(("C:\\资料",))

    # start 立即返回，后台线程仍在跑。
    assert started.state == "SCANNING"
    assert service.status().state == "SCANNING"

    gate.set()
    finished = _wait_state(service, "COMPLETED")

    assert finished.run_id == started.run_id
    assert finished.result is not None
    assert [item.path for item in finished.result.items] == [
        "C:\\资料\\合同.pdf",
        "C:\\资料\\周报.docx",
    ]
    assert finished.kept_files == 2
    assert finished.started_at and finished.finished_at


def test_progress_is_reported_while_scanning() -> None:
    gate = threading.Event()

    def scanner(roots, *, max_results, on_progress, should_stop):
        on_progress(500, 7)
        gate.wait(5)
        return _result()

    service = DocumentScanService(scanner)
    service.start(())

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and service.status().scanned_files != 500:
        time.sleep(0.01)
    status = service.status()
    assert status.scanned_files == 500
    assert status.kept_files == 7
    assert status.state == "SCANNING"
    gate.set()
    _wait_state(service, "COMPLETED")


def test_second_start_is_rejected_while_running() -> None:
    gate = threading.Event()
    service = DocumentScanService(
        lambda roots, **_: (gate.wait(5), _result())[1]
    )
    service.start(())
    with pytest.raises(MkbError) as error:
        service.start(())
    assert error.value.code is ErrorCode.DOCUMENT_SCAN_ALREADY_RUNNING
    gate.set()
    _wait_state(service, "COMPLETED")


def test_cancel_discards_partial_result() -> None:
    gate = threading.Event()
    service = DocumentScanService(lambda roots, **_: (gate.wait(5), _result("C:\\a.txt"))[1])
    service.start(())

    service.cancel()
    gate.set()
    cancelled = _wait_state(service, "CANCELLED")

    assert cancelled.result is None
    # 取消是幂等的：已结束再取消不报错。
    assert service.cancel().state == "CANCELLED"


def test_scanner_failure_is_reported() -> None:
    def scanner(roots, **kwargs):
        raise OSError("目录不可读")

    service = DocumentScanService(scanner)
    service.start(())
    failed = _wait_state(service, "FAILED")

    assert "目录不可读" in (failed.error or "")
    assert failed.finished_at is not None


def test_new_scan_starts_a_new_run() -> None:
    service = DocumentScanService(lambda roots, **_: _result("C:\\旧.docx"))
    first = service.start(())
    _wait_state(service, "COMPLETED")

    second = service.start(())
    assert second.run_id != first.run_id
    assert second.state == "SCANNING"
    assert second.result is None
    _wait_state(service, "COMPLETED")
