"""M0 spike for the LAN collaboration design (docs/design/lan-collaboration.md).

Proves, with two real processes and a real TLS socket:

1. self-signed TLS with a pinned certificate fingerprint;
2. Ed25519 per-request signatures (timestamp + nonce) and replay rejection;
3. file offer -> 4MB chunk upload -> SHA-256 verify -> atomic rename;
4. resume from a partial upload;
5. 100 MiB throughput on loopback (design target is >=100 MB/s).

This is a throw-away validation script, not production code. Run with:

    .venv\\Scripts\\python.exe scripts\\spike\\lan_m0_spike.py
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

PROTO = 1
GROUP_ID = "lan:192.168.1.0/24"
NONCE_WINDOW_SECONDS = 300
CHUNK_SIZE = 4 * 1024 * 1024
TRANSFER_100MIB = 100 * 1024 * 1024
MIN_MBPS = 100.0
RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
HIGH_RISK_SUFFIXES = {
    ".exe",
    ".msi",
    ".bat",
    ".cmd",
    ".ps1",
    ".vbs",
    ".js",
    ".lnk",
    ".scr",
}
MAX_FILE_BYTES = 20 * 1024 * 1024 * 1024
MAX_CONFIRM_BYTES = 2 * 1024 * 1024 * 1024


# --------------------------------------------------------------------------- #
# identity / crypto
# --------------------------------------------------------------------------- #


def cert_fingerprint(der: bytes) -> str:
    return "SHA256:" + hashlib.sha256(der).hexdigest()


def create_identity(root: Path) -> dict[str, str]:
    """Generate an Ed25519 signing key plus a self-signed ECDSA TLS cert."""
    signing_key = ed25519.Ed25519PrivateKey.generate()
    tls_key = ec.generate_private_key(ec.SECP256R1())

    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "mkb-lan-spike")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(tls_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=2))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                ]
            ),
            critical=False,
        )
        .sign(tls_key, hashes.SHA256())
    )

    root.mkdir(parents=True, exist_ok=True)
    cert_path = root / "tls-cert.pem"
    tls_key_path = root / "tls-key.pem"
    signing_key_path = root / "signing-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    tls_key_path.write_bytes(
        tls_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    signing_key_path.write_bytes(
        signing_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    signing_key_path.chmod(0o600)

    public_raw = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return {
        "device_id": hashlib.sha256(public_raw).hexdigest()[:32],
        "public_key": "ed25519:" + base64.b64encode(public_raw).decode("ascii"),
        "cert_fingerprint": cert_fingerprint(cert.public_bytes(serialization.Encoding.DER)),
        "cert_path": str(cert_path),
        "tls_key_path": str(tls_key_path),
        "signing_key_path": str(signing_key_path),
    }


def load_signing_key(path: str) -> ed25519.Ed25519PrivateKey:
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    assert isinstance(key, ed25519.Ed25519PrivateKey)
    return key


def public_raw(key: ed25519.Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )


def device_id_of(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:32]


def sign_bytes(method: str, path: str, body: bytes, timestamp: str, nonce: str) -> bytes:
    digest = hashlib.sha256(body).hexdigest()
    return f"{method.upper()}\n{path}\n{digest}\n{timestamp}\n{nonce}".encode()


def sign_request(
    key: ed25519.Ed25519PrivateKey,
    method: str,
    path: str,
    body: bytes,
    *,
    timestamp: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    ts = str(timestamp if timestamp is not None else int(time.time()))
    nonce_value = nonce or secrets.token_hex(16)
    signature = key.sign(sign_bytes(method, path, body, ts, nonce_value))
    return {
        "X-MKB-Proto": str(PROTO),
        "X-MKB-Device": device_id_of(public_raw(key)),
        "X-MKB-Timestamp": ts,
        "X-MKB-Nonce": nonce_value,
        "X-MKB-Signature": base64.b64encode(signature).decode("ascii"),
    }


# --------------------------------------------------------------------------- #
# file name safety
# --------------------------------------------------------------------------- #


def validate_file_name(name: str) -> str:
    if not name or name in {".", ".."}:
        raise ValueError("empty name")
    if "/" in name or "\\" in name:
        raise ValueError("path separators are not allowed")
    if len(name) > 200:
        raise ValueError("name too long")
    if any(ord(ch) < 32 or ch in '<>:"|?*' for ch in name):
        raise ValueError("illegal characters")
    if name.rstrip(" .") != name:
        raise ValueError("trailing dot or space")
    if name.split(".")[0].upper() in RESERVED_NAMES:
        raise ValueError("reserved windows name")
    return name


def is_high_risk(name: str, size: int) -> bool:
    return Path(name).suffix.lower() in HIGH_RISK_SUFFIXES or size > MAX_CONFIRM_BYTES


def unique_target(directory: Path, name: str) -> Path:
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for index in range(1, 1000):
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    raise RuntimeError("too many duplicates")


# --------------------------------------------------------------------------- #
# LAN app (server side)
# --------------------------------------------------------------------------- #


class LanState:
    def __init__(self, identity: dict[str, str], root: Path) -> None:
        self.identity = identity
        self.root = root
        self.peers: dict[str, bytes] = {}
        self.blocked: set[str] = set()
        self.nonces: dict[str, float] = {}
        self.nonce_lock = threading.Lock()
        self.messages: dict[str, dict[str, Any]] = {}
        self.transfers: dict[str, dict[str, Any]] = {}


def build_app(state: LanState) -> FastAPI:
    app = FastAPI()

    def error(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            status_code=status, content={"ok": False, "code": code, "message": message}
        )

    def ok(data: dict[str, Any]) -> JSONResponse:
        return JSONResponse(status_code=200, content={"ok": True, "data": data})

    def verify(request: Request, body: bytes) -> JSONResponse | None:
        if request.headers.get("x-mkb-proto") != str(PROTO):
            return error(400, "PROTO_TOO_NEW", "unsupported protocol")
        device_id = request.headers.get("x-mkb-device", "")
        if not device_id:
            return error(401, "BAD_SIGNATURE", "missing device id")
        if device_id in state.blocked:
            return error(403, "PEER_BLOCKED", "blocked")
        try:
            timestamp = int(request.headers.get("x-mkb-timestamp", ""))
        except ValueError:
            return error(401, "BAD_SIGNATURE", "bad timestamp")
        if abs(int(time.time()) - timestamp) > NONCE_WINDOW_SECONDS:
            return error(401, "BAD_SIGNATURE", "stale timestamp")
        nonce = request.headers.get("x-mkb-nonce", "")
        if not re.fullmatch(r"[0-9a-f]{32}", nonce):
            return error(401, "BAD_SIGNATURE", "bad nonce")
        try:
            signature = base64.b64decode(request.headers.get("x-mkb-signature", ""), validate=True)
        except Exception:
            return error(401, "BAD_SIGNATURE", "bad signature encoding")
        key = state.peers.get(device_id)
        if key is None:
            return error(401, "BAD_SIGNATURE", "unknown device")
        payload = sign_bytes(request.method, request.url.path, body, str(timestamp), nonce)
        try:
            ed25519.Ed25519PublicKey.from_public_bytes(key).verify(signature, payload)
        except Exception:
            return error(401, "BAD_SIGNATURE", "signature mismatch")
        with state.nonce_lock:
            now = time.time()
            if nonce in state.nonces and state.nonces[nonce] > now - NONCE_WINDOW_SECONDS:
                return error(401, "BAD_SIGNATURE", "nonce replay")
            state.nonces[nonce] = now
            if len(state.nonces) > 50_000:
                cutoff = now - NONCE_WINDOW_SECONDS
                state.nonces = {k: v for k, v in state.nonces.items() if v > cutoff}
        return None

    @app.get("/lan/v1/ping")
    async def ping() -> JSONResponse:
        return ok({"proto": PROTO, "fingerprint": state.identity["cert_fingerprint"]})

    @app.post("/lan/v1/hello")
    async def hello(request: Request) -> JSONResponse:
        body = await request.json()
        device_id = str(body.get("device_id", ""))
        public_key = str(body.get("public_key", ""))
        if not device_id or not public_key.startswith("ed25519:"):
            return error(400, "HELLO_INVALID", "device_id and public_key are required")
        raw = base64.b64decode(public_key.removeprefix("ed25519:"))
        if device_id_of(raw) != device_id:
            return error(400, "HELLO_INVALID", "device_id does not match public key")
        state.peers[device_id] = raw
        return ok(
            {
                "device_id": state.identity["device_id"],
                "display_name": "MKB-SPIKE-SERVER",
                "state": "online",
                "cert_fingerprint": state.identity["cert_fingerprint"],
                "server_time": int(time.time()),
            }
        )

    @app.post("/lan/v1/messages")
    async def messages(request: Request) -> JSONResponse:
        body = await request.body()
        failure = verify(request, body)
        if failure is not None:
            return failure
        payload = json.loads(body)
        if payload.get("group_id") != GROUP_ID:
            return error(409, "GROUP_MISMATCH", "not in the same group")
        message_id = str(payload.get("id", ""))
        if not message_id:
            return error(400, "MESSAGE_INVALID", "id is required")
        if message_id in state.messages:
            return ok({"id": message_id, "duplicate": True})
        state.messages[message_id] = payload
        return ok(
            {
                "id": message_id,
                "duplicate": False,
                "received_at": datetime.now(UTC).isoformat(),
            }
        )

    @app.post("/lan/v1/transfers/offers")
    async def offers(request: Request) -> JSONResponse:
        body = await request.body()
        failure = verify(request, body)
        if failure is not None:
            return failure
        payload = json.loads(body)
        transfer_id = str(payload.get("transfer_id", ""))
        items = payload.get("items") or []
        if not transfer_id or not items:
            return error(400, "OFFER_INVALID", "transfer_id and items are required")
        if payload.get("group_id") != GROUP_ID:
            return error(409, "GROUP_MISMATCH", "not in the same group")
        try:
            for item in items:
                validate_file_name(str(item.get("name", "")))
                if int(item.get("size", 0)) > MAX_FILE_BYTES:
                    return error(413, "FILE_TOO_LARGE", "file exceeds the 20GB limit")
        except ValueError as exc:
            return error(400, "BAD_FILE_NAME", str(exc))
        needs_confirm = [
            item for item in items if is_high_risk(str(item["name"]), int(item.get("size", 0)))
        ]
        if needs_confirm:
            state.transfers[transfer_id] = {
                "items": items,
                "token": None,
                "received": {},
                "hashers": {},
                "parts": {},
                "status": "waiting_confirm",
                "save_dir": None,
            }
            return ok(
                {
                    "transfer_id": transfer_id,
                    "status": "needs_confirm",
                    "names": [item["name"] for item in needs_confirm],
                }
            )
        token = secrets.token_urlsafe(32)
        save_dir = state.root / "received" / "peer-1" / "20261104"
        save_dir.mkdir(parents=True, exist_ok=True)
        parts = state.root / "parts" / transfer_id
        parts.mkdir(parents=True, exist_ok=True)
        transfer: dict[str, Any] = {
            "items": items,
            "token": token,
            "received": {str(index): 0 for index in range(len(items))},
            "hashers": {str(index): hashlib.sha256() for index in range(len(items))},
            "parts": {str(index): parts / f"{index}.mkbpart" for index in range(len(items))},
            "status": "accepted",
            "save_dir": save_dir,
        }
        for index in range(len(items)):
            transfer["parts"][str(index)].write_bytes(b"")
        state.transfers[transfer_id] = transfer
        return ok({"transfer_id": transfer_id, "status": "accepted", "token": token})

    @app.get("/lan/v1/transfers/{transfer_id}")
    async def transfer_status(transfer_id: str) -> JSONResponse:
        transfer = state.transfers.get(transfer_id)
        if transfer is None:
            return error(404, "TRANSFER_NOT_FOUND", "unknown transfer")
        return ok(
            {
                "transfer_id": transfer_id,
                "status": transfer["status"],
                "received": transfer["received"],
            }
        )

    @app.put("/lan/v1/transfers/{transfer_id}/files/{index}")
    async def upload(transfer_id: str, index: int, request: Request) -> JSONResponse:
        transfer = state.transfers.get(transfer_id)
        if transfer is None:
            return error(404, "TRANSFER_NOT_FOUND", "unknown transfer")
        if transfer["status"] == "waiting_confirm":
            return error(428, "NEED_CONFIRM", "waiting for receiver confirmation")
        token = request.headers.get("x-mkb-transfer-token", "")
        if not token or not secrets.compare_digest(token, transfer["token"]):
            return error(403, "BAD_TRANSFER_TOKEN", "invalid transfer token")
        if str(index) not in transfer["received"]:
            return error(400, "INDEX_OUT_OF_RANGE", "no such file index")
        match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", request.headers.get("content-range", ""))
        if match is None:
            return error(400, "BAD_CONTENT_RANGE", "invalid content range")
        start, end, total = (int(value) for value in match.groups())
        expected = transfer["received"][str(index)]
        if start != expected:
            return error(409, "OFFSET_MISMATCH", f"expected offset {expected}")
        written = 0
        part_path = transfer["parts"][str(index)]
        with part_path.open("ab") as handle:
            async for chunk in request.stream():
                handle.write(chunk)
                transfer["hashers"][str(index)].update(chunk)
                written += len(chunk)
        if written != end - start + 1:
            return error(400, "SHORT_BODY", "body size does not match content range")
        transfer["received"][str(index)] = end + 1
        return ok({"received": transfer["received"][str(index)], "total": total})

    @app.post("/lan/v1/transfers/{transfer_id}/complete")
    async def complete(transfer_id: str, request: Request) -> JSONResponse:
        transfer = state.transfers.get(transfer_id)
        if transfer is None:
            return error(404, "TRANSFER_NOT_FOUND", "unknown transfer")
        token = request.headers.get("x-mkb-transfer-token", "")
        if not token or not secrets.compare_digest(token, transfer["token"]):
            return error(403, "BAD_TRANSFER_TOKEN", "invalid transfer token")
        for index, item in enumerate(transfer["items"]):
            key = str(index)
            if transfer["received"][key] != int(item["size"]):
                return error(409, "INCOMPLETE", f"file {index} is incomplete")
            actual = transfer["hashers"][key].hexdigest()
            if actual != item["sha256"]:
                transfer["parts"][key].unlink(missing_ok=True)
                return error(422, "HASH_MISMATCH", f"file {index} hash mismatch")
        saved: list[str] = []
        save_dir: Path = transfer["save_dir"]
        for index, item in enumerate(transfer["items"]):
            key = str(index)
            target = unique_target(save_dir, str(item["name"]))
            os.replace(transfer["parts"][key], target)
            saved.append(str(target))
        transfer["status"] = "done"
        return ok({"transfer_id": transfer_id, "saved": saved})

    return app


def run_server(root: Path, port: int) -> None:
    identity = create_identity(root)
    (root / "identity.json").write_text(json.dumps(identity, indent=2), encoding="utf-8")
    state = LanState(identity, root)
    server = uvicorn.Server(
        uvicorn.Config(
            build_app(state),
            host="0.0.0.0",
            port=port,
            log_level="warning",
            access_log=False,
            ssl_certfile=identity["cert_path"],
            ssl_keyfile=identity["tls_key_path"],
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started and thread.is_alive():
        time.sleep(0.02)
    if not server.started:
        raise SystemExit("server did not start")
    actual_port = server.servers[0].sockets[0].getsockname()[1]
    print(
        json.dumps(
            {
                "port": actual_port,
                "device_id": identity["device_id"],
                "cert_fingerprint": identity["cert_fingerprint"],
                "public_key": identity["public_key"],
            }
        ),
        flush=True,
    )
    thread.join()


# --------------------------------------------------------------------------- #
# client side
# --------------------------------------------------------------------------- #


class Reporter:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.failures = 0

    def check(self, name: str, passed: bool, detail: str = "") -> None:
        self.checks.append({"name": name, "passed": passed, "detail": detail})
        mark = "ok  " if passed else "FAIL"
        print(f"[{mark}] {name}{(' - ' + detail) if detail else ''}", flush=True)
        if not passed:
            self.failures += 1


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def signed_post(
    client: httpx.Client,
    key: ed25519.Ed25519PrivateKey,
    path: str,
    payload: dict[str, Any],
    *,
    nonce: str | None = None,
    timestamp: int | None = None,
    signature_override: bytes | None = None,
) -> httpx.Response:
    body = json.dumps(payload).encode("utf-8")
    headers = sign_request(key, "POST", path, body, nonce=nonce, timestamp=timestamp)
    if signature_override is not None:
        headers["X-MKB-Signature"] = base64.b64encode(signature_override).decode("ascii")
    headers["Content-Type"] = "application/json"
    return client.post(path, content=body, headers=headers)


def offer_file(
    client: httpx.Client,
    key: ed25519.Ed25519PrivateKey,
    transfer_id: str,
    path: Path,
    *,
    sha256: str | None = None,
) -> httpx.Response:
    size = path.stat().st_size
    payload = {
        "transfer_id": transfer_id,
        "group_id": GROUP_ID,
        "sender_id": device_id_of(public_raw(key)),
        "sender_name": "MKB-SPIKE-CLIENT",
        "items": [
            {
                "kind": "file",
                "name": path.name,
                "size": size,
                "sha256": sha256 or file_sha256(path),
            }
        ],
        "total_bytes": size,
    }
    return signed_post(client, key, "/lan/v1/transfers/offers", payload)


def upload_chunks(
    client: httpx.Client,
    transfer_id: str,
    token: str,
    path: Path,
    *,
    start_at: int = 0,
    stop_after: int | None = None,
) -> int:
    size = path.stat().st_size
    received = start_at
    with path.open("rb") as handle:
        handle.seek(start_at)
        while received < size:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            end = received + len(chunk) - 1
            response = client.put(
                f"/lan/v1/transfers/{transfer_id}/files/0",
                content=chunk,
                headers={
                    "X-MKB-Transfer-Token": token,
                    "Content-Range": f"bytes {received}-{end}/{size}",
                },
            )
            if response.status_code != 200:
                raise AssertionError(
                    f"chunk failed at {received}: {response.status_code} {response.text}"
                )
            received = int(response.json()["data"]["received"])
            if stop_after is not None and received >= stop_after:
                break
    return received


def complete_transfer(client: httpx.Client, transfer_id: str, token: str) -> httpx.Response:
    return client.post(
        f"/lan/v1/transfers/{transfer_id}/complete",
        headers={"X-MKB-Transfer-Token": token},
    )


def run_checks(client: httpx.Client, key: ed25519.Ed25519PrivateKey, report: Reporter) -> None:
    client_id = device_id_of(public_raw(key))
    client_public = "ed25519:" + base64.b64encode(public_raw(key)).decode("ascii")

    hello = client.post(
        "/lan/v1/hello",
        json={"device_id": client_id, "public_key": client_public, "proto": PROTO},
    )
    report.check(
        "unsigned hello registers the device",
        hello.status_code == 200 and hello.json()["data"]["state"] == "online",
    )

    message = {
        "id": secrets.token_hex(8),
        "conversation_id": GROUP_ID,
        "group_id": GROUP_ID,
        "sender_id": client_id,
        "sender_name": "MKB-SPIKE-CLIENT",
        "seq": 1,
        "kind": "text",
        "body": "hello over a signed request",
    }
    sent = signed_post(client, key, "/lan/v1/messages", message)
    report.check(
        "Ed25519-signed message accepted",
        sent.status_code == 200 and sent.json()["data"]["duplicate"] is False,
    )

    duplicate = signed_post(client, key, "/lan/v1/messages", message)
    report.check(
        "duplicate message is deduplicated",
        duplicate.status_code == 200 and duplicate.json()["data"]["duplicate"] is True,
    )

    nonce = secrets.token_hex(16)
    first = signed_post(
        client, key, "/lan/v1/messages", {**message, "id": secrets.token_hex(8)}, nonce=nonce
    )
    replay = signed_post(
        client, key, "/lan/v1/messages", {**message, "id": secrets.token_hex(8)}, nonce=nonce
    )
    report.check(
        "replayed nonce rejected (401)",
        first.status_code == 200
        and replay.status_code == 401
        and replay.json()["code"] == "BAD_SIGNATURE",
    )

    stale = signed_post(
        client,
        key,
        "/lan/v1/messages",
        {**message, "id": secrets.token_hex(8)},
        timestamp=int(time.time()) - 3600,
    )
    report.check("stale timestamp rejected (401)", stale.status_code == 401)

    forged = signed_post(
        client,
        key,
        "/lan/v1/messages",
        {**message, "id": secrets.token_hex(8)},
        signature_override=b"\x00" * 64,
    )
    report.check(
        "forged signature rejected (401)",
        forged.status_code == 401 and forged.json()["code"] == "BAD_SIGNATURE",
    )

    wrong_group = signed_post(
        client,
        key,
        "/lan/v1/messages",
        {**message, "id": secrets.token_hex(8), "group_id": "lan:10.0.0.0/24"},
    )
    report.check(
        "cross-group message rejected (409)",
        wrong_group.status_code == 409 and wrong_group.json()["code"] == "GROUP_MISMATCH",
    )

    traversal = signed_post(
        client,
        key,
        "/lan/v1/transfers/offers",
        {
            "transfer_id": secrets.token_hex(8),
            "group_id": GROUP_ID,
            "items": [
                {"kind": "file", "name": "..\\evil.txt", "size": 4, "sha256": "0" * 64}
            ],
        },
    )
    report.check(
        "path traversal offer rejected (400)",
        traversal.status_code == 400 and traversal.json()["code"] == "BAD_FILE_NAME",
    )

    risky = signed_post(
        client,
        key,
        "/lan/v1/transfers/offers",
        {
            "transfer_id": secrets.token_hex(8),
            "group_id": GROUP_ID,
            "items": [{"kind": "file", "name": "setup.exe", "size": 1024, "sha256": "0" * 64}],
        },
    )
    report.check(
        "high-risk file needs confirmation",
        risky.status_code == 200 and risky.json()["data"]["status"] == "needs_confirm",
    )


def run_transfer_suite(
    client: httpx.Client,
    key: ed25519.Ed25519PrivateKey,
    tmp: Path,
    report: Reporter,
) -> None:
    # --- resume from a partial upload ------------------------------------ #
    resume_file = tmp / "resume-8mib.bin"
    resume_file.write_bytes(os.urandom(8 * 1024 * 1024))
    offer = offer_file(client, key, "resume-8mib", resume_file)
    data = offer.json()["data"]
    report.check(
        "normal file offer is auto-accepted",
        offer.status_code == 200 and data["status"] == "accepted",
    )
    token = data["token"]

    bad_token = client.put(
        "/lan/v1/transfers/resume-8mib/files/0",
        content=b"x",
        headers={"X-MKB-Transfer-Token": "wrong", "Content-Range": "bytes 0-0/8388608"},
    )
    report.check(
        "wrong transfer token rejected (403)",
        bad_token.status_code == 403 and bad_token.json()["code"] == "BAD_TRANSFER_TOKEN",
    )

    received = upload_chunks(
        client, "resume-8mib", token, resume_file, stop_after=4 * 1024 * 1024
    )
    status = client.get("/lan/v1/transfers/resume-8mib")
    server_received = int(status.json()["data"]["received"]["0"])
    report.check(
        "partial upload reports received bytes",
        received == server_received == 4 * 1024 * 1024,
        f"{server_received} bytes",
    )

    upload_chunks(client, "resume-8mib", token, resume_file, start_at=server_received)
    done = complete_transfer(client, "resume-8mib", token)
    saved = Path(done.json()["data"]["saved"][0])
    report.check(
        "resume completes and file matches",
        done.status_code == 200 and file_sha256(saved) == file_sha256(resume_file),
        str(saved.name),
    )

    # --- hash mismatch --------------------------------------------------- #
    bad_file = tmp / "bad-hash.bin"
    bad_file.write_bytes(os.urandom(1024 * 1024))
    offer = offer_file(client, key, "bad-hash", bad_file, sha256="0" * 64)
    token = offer.json()["data"]["token"]
    upload_chunks(client, "bad-hash", token, bad_file)
    mismatch = complete_transfer(client, "bad-hash", token)
    report.check(
        "hash mismatch rejected (422)",
        mismatch.status_code == 422 and mismatch.json()["code"] == "HASH_MISMATCH",
    )

    # --- 100 MiB throughput --------------------------------------------- #
    payload = tmp / "payload-100mib.bin"
    with payload.open("wb") as handle:
        for _ in range(TRANSFER_100MIB // CHUNK_SIZE):
            handle.write(os.urandom(CHUNK_SIZE))

    offer = offer_file(client, key, "throughput-100mib", payload)
    token = offer.json()["data"]["token"]
    started = time.perf_counter()
    upload_chunks(client, "throughput-100mib", token, payload)
    done = complete_transfer(client, "throughput-100mib", token)
    elapsed = time.perf_counter() - started

    mib_per_second = (TRANSFER_100MIB / (1024 * 1024)) / elapsed
    mb_per_second = (TRANSFER_100MIB / 1_000_000) / elapsed
    saved_path = Path(done.json()["data"]["saved"][0]) if done.status_code == 200 else None
    report.check(
        "100 MiB transfer verified end to end",
        done.status_code == 200
        and saved_path is not None
        and file_sha256(saved_path) == file_sha256(payload),
        f"{elapsed:.2f}s, {mb_per_second:.1f} MB/s ({mib_per_second:.1f} MiB/s)",
    )
    report.check(
        f"throughput >= {MIN_MBPS:.0f} MB/s (gigabit target)",
        mb_per_second >= MIN_MBPS,
        f"{mb_per_second:.1f} MB/s",
    )


def main_client(tmp: Path) -> int:
    report = Reporter()
    client_identity = create_identity(tmp / "client")
    key = load_signing_key(client_identity["signing_key_path"])

    proc = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--serve",
            "--root",
            str(tmp / "server"),
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        line = proc.stdout.readline()
        if not line:
            assert proc.stderr is not None
            print(proc.stderr.read(), file=sys.stderr)
            return 1
        info = json.loads(line)
        base = f"https://127.0.0.1:{info['port']}"
        server_cert = str(tmp / "server" / "tls-cert.pem")

        # TOFU pin: trust exactly the certificate learned from the heartbeat.
        context = ssl.create_default_context(cafile=server_cert)
        context.check_hostname = True

        with httpx.Client(
            base_url=base,
            verify=context,
            timeout=httpx.Timeout(60.0, connect=10.0, read=120.0),
        ) as client:
            ping = client.get("/lan/v1/ping")
            report.check(
                "TLS handshake + pinned certificate",
                ping.status_code == 200
                and ping.json()["data"]["fingerprint"] == info["cert_fingerprint"],
                info["cert_fingerprint"][:24] + "...",
            )
            run_checks(client, key, report)
            run_transfer_suite(client, key, tmp, report)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    passed = sum(1 for check in report.checks if check["passed"])
    print(
        f"\n{passed}/{len(report.checks)} checks passed"
        + ("" if report.failures == 0 else f", {report.failures} failed"),
        flush=True,
    )
    return 0 if report.failures == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--root", type=str, default="")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.serve:
        run_server(Path(args.root), args.port)
        return 0

    base = Path(os.environ.get("MKB_SPIKE_TMP", r"E:\Temp\opencode"))
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="mkb-lan-m0-", dir=base))
    print(f"spike dir: {tmp}", flush=True)
    return main_client(tmp)


if __name__ == "__main__":
    sys.exit(main())
