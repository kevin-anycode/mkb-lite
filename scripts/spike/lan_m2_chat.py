"""M2 局域网聊天验证：同一台机器上两个独立 LanService 真发消息。

用法::

    .venv\\Scripts\\python.exe scripts\\spike\\lan_m2_chat.py

在 M1 配对之上验证：A→B / B→A 双向真实 TLS 投递、去重、未读数、
宠物通知队列、mark_read、outbox（B 暂时不可达时 A 的消息进发件箱，
B 回来后自动冲刷送达）。

注意：两个实例在同一台机器上，心跳里的 IP 都是本机地址，LAN 面
监听 0.0.0.0 不同端口，TLS/签名走的是真实网络栈。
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
    name: str
    service: LanService
    database: ApplicationDatabase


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
    return Instance(name=name, service=service, database=database)


def wait_for(predicate, timeout: float) -> bool:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.2)
    return False


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="mkb-lan-m2-", dir=r"E:\Temp\opencode"))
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
        b.service.update_settings(display_name="海豚-B")
        check(
            "both instances listening",
            a.service.status().running and b.service.status().running,
            f"A:{a.service.status().port} B:{b.service.status().port}",
        )
        discovered = wait_for(
            lambda: bool(a.service.peers()) and bool(b.service.peers()), 12.0
        )
        check("peers discover each other", discovered)
        if not discovered:
            print("cannot continue without discovery")
            return 1

        # --- A → B 真实 TLS 投递 ----------------------------------------
        record = a.service.send_text("B 在吗？评审改到 4 点")
        delivered = wait_for(
            lambda: any(
                message.direction == "in" and message.body == "B 在吗？评审改到 4 点"
                for message in b.service.messages(limit=50)
            ),
            8.0,
        )
        check("A->B message delivered over TLS", delivered)
        check("sender status becomes sent", record.status == "sent", record.status)

        b_status = b.service.status()
        check("B sees 1 unread", b_status.unread == 1, str(b_status.unread))
        summary = b.service.unread_summary()
        check(
            "unread summary names the sender",
            summary is not None and summary.count == 1 and summary.sender_name == "海豚-A",
            f"{summary.count if summary else '-'} / {summary.sender_name if summary else '-'}",
        )
        notifications = b.service.take_notifications()
        check(
            "pet notification queued",
            len(notifications) == 1 and notifications[0].body == "B 在吗？评审改到 4 点",
        )
        check("mark_read clears unread", b.service.mark_read() == 1)
        check("unread is now 0", b.service.status().unread == 0)

        # --- 去重 ---------------------------------------------------------
        from mkb_core.lan.messages import MessagePayload

        group = b.service.status().group_id
        # 用 B 侧从未见过的 sender_id 构造两条同 (sender_id, seq) 的投递
        dedupe_sender = "c" * 32
        payload = MessagePayload.model_validate(
            {
                "id": "dup-1",
                "conversation_id": group,
                "group_id": group,
                "sender_id": dedupe_sender,
                "sender_name": "海豚-C",
                "sent_at": int(time.time()),
                "seq": 1,
                "kind": "text",
                "body": "重复投递",
            }
        )
        _first, created_first = b.service._receive_message(payload)
        _, created_second = b.service._receive_message(payload)
        check(
            "(sender_id, seq) dedupe works",
            created_first and not created_second,
            f"{created_first}/{created_second}",
        )

        # --- B → A 反向 ---------------------------------------------------
        reply = b.service.send_text("收到，4 点见")
        reply_seen = wait_for(
            lambda: any(
                message.direction == "in" and message.body == "收到，4 点见"
                for message in a.service.messages(limit=50)
            ),
            8.0,
        )
        check("B->A reply delivered", reply_seen and reply.status == "sent")

        # --- outbox：A 的消息在 B 暂时下线时入箱，B 回来后冲刷 -------------
        b.service.stop()
        gone = wait_for(
            lambda: all(not peer.online for peer in a.service.peers()), 20.0
        )
        check("B goes offline within 20s", gone)

        offline_message = a.service.send_text("你刚掉线时我发的")
        # B 不在线 → 不投递、直接进 outbox、状态 failed
        outbox_rows = a.database.execute(
            "SELECT COUNT(*) AS n FROM lan_outbox"
        ).fetchone()["n"]
        check(
            "offline message lands in outbox",
            int(outbox_rows) >= 1 and offline_message.status == "failed",
            f"outbox={outbox_rows} status={offline_message.status}",
        )

        b.service.start()
        back = wait_for(
            lambda: bool(b.service.status().running)
            and any(peer.online for peer in a.service.peers()),
            20.0,
        )
        check("B comes back online", back)
        # hello 唤醒 outbox 线程 → 自动冲刷（最多等退避的首跳 2s + 轮询）
        caught_up = wait_for(
            lambda: any(
                message.direction == "in" and message.body == "你刚掉线时我发的"
                for message in b.service.messages(limit=50)
            ),
            20.0,
        )
        check("outbox flushed after peer returns", caught_up)
        if caught_up:
            stored = a.service.messages(limit=50)
            offline_record = next(
                (m for m in stored if m.body == "你刚掉线时我发的"), None
            )
            check(
                "outbox message eventually marked sent",
                offline_record is not None and offline_record.status == "sent",
                offline_record.status if offline_record else "missing",
            )
    finally:
        a.service.stop()
        b.service.stop()
        a.database.close()
        b.database.close()

    print(f"\n{'all checks passed' if failures == 0 else f'{failures} check(s) failed'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
