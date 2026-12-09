"""M1 局域网验证：同一台机器上起两个独立 LanService，互相发现。

用法::

    .venv\\\\Scripts\\\\python.exe scripts\\\\spike\\\\lan_m1_pair.py

两个实例使用不同的数据目录、不同的 LAN 端口，共享同一个 UDP 发现端口，
验证：身份互不相同、组播/广播心跳可达、在线表互相出现、停掉一端后对端离线。
"""

from __future__ import annotations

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
    service: LanService
    database: ApplicationDatabase


def build(root: Path, discovery_port: int) -> Instance:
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
    return Instance(service=service, database=database)


def wait_for(predicate, timeout: float) -> bool:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.2)
    return False


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="mkb-lan-m1-", dir=r"E:\Temp\opencode"))
    discovery_port = free_udp_port()
    a = build(base / "pc-a", discovery_port)
    b = build(base / "pc-b", discovery_port)
    failures = 0

    def check(name: str, passed: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'ok  ' if passed else 'FAIL'}] {name}{(' - ' + detail) if detail else ''}")
        if not passed:
            failures += 1

    try:
        a.service.start()
        b.service.start()

        a_status = a.service.status()
        b_status = b.service.status()
        check("both instances are licensed and listening", a_status.running and b_status.running,
              f"A:{a_status.port} B:{b_status.port}")
        check("device ids differ", a_status.device_id != b_status.device_id)
        check("same group", a_status.group_id == b_status.group_id, a_status.group_id)

        seen = wait_for(
            lambda: bool(a.service.peers()) and bool(b.service.peers()), 12.0
        )
        a_peer = a.service.peers()[0] if a.service.peers() else None
        b_peer = b.service.peers()[0] if b.service.peers() else None
        check(
            "peers discover each other over UDP",
            seen and a_peer is not None and b_peer is not None,
            f"A sees {a_peer.display_name if a_peer else '-'} / "
            f"B sees {b_peer.display_name if b_peer else '-'}",
        )
        if a_peer is not None and b_peer is not None:
            check(
                "peer identity and address match",
                a_peer.device_id == b_status.device_id
                and b_peer.device_id == a_status.device_id
                and a_peer.port == b_status.port
                and b_peer.port == a_status.port,
                f"A->{a_peer.ip}:{a_peer.port} B->{b_peer.ip}:{b_peer.port}",
            )
            check("both peers online", a_peer.online and b_peer.online)

        check(
            "diagnostics counts datagrams",
            int(a.service.diagnostics()["discovery"]["sent"]) > 0,  # type: ignore[index]
        )

        b.service.stop()
        offline = wait_for(
            lambda: all(not peer.online for peer in a.service.peers()), 20.0
        )
        check("stopped peer goes offline within 20s", offline)
    finally:
        a.service.stop()
        b.service.stop()
        a.database.close()
        b.database.close()

    print(f"\n{'all checks passed' if failures == 0 else f'{failures} check(s) failed'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
