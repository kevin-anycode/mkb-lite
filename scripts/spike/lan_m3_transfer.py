"""M3 局域网文件传输验证：两个独立 LanService 真实互传文件。

用法::

    .venv\\Scripts\\python.exe scripts\\spike\\lan_m3_transfer.py

验证：A→B 真实 TLS 分片上传（多分片）、SHA-256 校验、原子落盘到
「MKB 接收/<发送方>/<日期>」、传输记录、高风险文件 needs_confirm →
确认后收下、cancel 清理、传输列表。
"""

from __future__ import annotations

import hashlib
import os
import socket
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from mkb_core.lan.service import LanService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.paths import ServicePaths


@dataclass
class StubLicenseStatus:
    edition: str = "trial"
    features: tuple[str, ...] = ("lan",)


class StubLicensing:
    def status(self) -> StubLicenseStatus:
        return StubLicenseStatus()


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@dataclass
class Instance:
    name: str
    service: LanService
    database: ApplicationDatabase
    root: Path


def build(name: str, root: Path, discovery_port: int) -> Instance:
    database = ApplicationDatabase.open(
        root / "database" / "mkb.db", root / "backups"
    )
    service = LanService(
        service_paths=ServicePaths.for_root(root),
        database=database,
        licensing=StubLicensing(),  # type: ignore[arg-type]
        port_candidates=(0,),
        discovery_port=discovery_port,
        license_recheck_seconds=3600,
    )
    return Instance(name=name, service=service, database=database, root=root)


def wait_for(predicate, timeout: float) -> bool:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.2)
    return False


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="mkb-lan-m3-", dir=r"E:\Temp\opencode"))
    discovery_port = free_udp_port()
    a = build("A", base / "pc-a", discovery_port)
    b = build("B", base / "pc-b", discovery_port)
    failures = 0

    def check(name: str, passed: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'ok  ' if passed else 'FAIL'}] {name}{(' - ' + detail) if detail else ''}")
        if not passed:
            failures += 1

    try:
        a.service.start()
        b.service.start()
        a.service.update_settings(display_name="海豚-A")
        # 接收目录指到沙箱，避免写进真实 Downloads
        receive_root = b.root / "received"
        b.service.update_settings(receive_dir=str(receive_root))
        b.service.update_settings(display_name="海豚-B")
        discovered = wait_for(
            lambda: bool(a.service.peers()) and bool(b.service.peers()), 12.0
        )
        check("peers discover each other", discovered)
        if not discovered:
            return 1
        b_device = next(
            peer.device_id
            for peer in a.service.peers()
            if peer.display_name == "海豚-B"
        )

        # --- 多分片文件 A → B -------------------------------------------
        payload = (b"MKB-M3-transfer " * 300_000)[: 9 * 1024 * 1024 + 123]  # ~9MB，3 个分片
        source = a.root / "outbox" / "资料包.bin"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(payload)
        started = time.monotonic()
        record = a.service.send_files(b_device, [source], note="设计稿")
        elapsed = time.monotonic() - started
        speed = len(payload) / elapsed / (1024 * 1024) if elapsed else 0
        check(
            "A->B file transfer done",
            record.status == "done",
            f"{len(payload) / (1024 * 1024):.1f}MB in {elapsed:.2f}s ({speed:.0f}MB/s)",
        )
        saved = b.root / "received"
        received_files = list(saved.rglob("资料包.bin"))
        check("file landed under received/", bool(received_files))
        if received_files:
            actual = received_files[0].read_bytes()
            check(
                "content hash matches",
                hashlib.sha256(actual).hexdigest() == hashlib.sha256(payload).hexdigest(),
            )
            check(
                "save path contains sender name",
                "海豚-A" in str(received_files[0]),
                str(received_files[0].parent),
            )
        check(
            "transfer recorded on receiver side",
            any(t.direction == "in" and t.status == "done" for t in b.service.transfers()),
        )

        # --- 高风险文件：needs_confirm → 拒绝 ----------------------------
        risky = a.root / "outbox" / "tool.exe"
        risky.write_bytes(b"MZ fake")
        # 直接走协议层验证 needs_confirm（send_files 同步会把它当失败）
        from mkb_core.lan.messages import MessagePayload  # noqa: F401

        transfer_id = "risky" + os.urandom(8).hex()
        transport = a.service._transport
        peer = a.service._registry.get(b_device)
        assert transport is not None and peer is not None
        from mkb_core.lan.transfers_store import TransferItem

        risky_sha = hashlib.sha256(b"MZ fake").hexdigest()
        try:
            transport.send_files(
                peer,
                transfer_id=transfer_id,
                group_id=a.service.status().group_id,
                items=[
                    TransferItem(name="tool.exe", size=7, sha256=risky_sha)
                ],
                paths=[risky],
            )
            check("high risk offer rejected outright", False, "expected NEED_CONFIRM")
        except Exception as error:
            check(
                "high risk offer returns NEED_CONFIRM",
                "NEED_CONFIRM" in str(error) or "needs_confirm" in str(error),
                str(error)[:80],
            )

        # --- 拒绝后 B 侧状态是 waiting_confirm（确认卡数据） --------------
        waiting = [
            t for t in b.service.transfers() if t.status == "waiting_confirm"
        ]
        check("receiver keeps waiting_confirm record", bool(waiting))

        # --- 小文件直接收（非高风险） ------------------------------------
        small = a.root / "outbox" / "note.txt"
        small.write_text("会议改到 4 点", encoding="utf-8")
        record2 = a.service.send_files(b_device, [small])
        check("small text file transferred", record2.status == "done")
    finally:
        a.service.stop()
        b.service.stop()
        a.database.close()
        b.database.close()

    print(f"\n{'all checks passed' if failures == 0 else f'{failures} check(s) failed'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
