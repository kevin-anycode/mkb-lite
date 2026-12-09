"""保险箱：本机加密文件柜——目录 + 文件全部加密，密码打开。

安全模型（本地静态防护）：

- 口令经 PBKDF2-HMAC-SHA256（默认 60 万轮）派生 32 字节主密钥，主密钥只
  在解锁后驻留内存，锁定/进程退出即丢弃；数据库另存一组口令校验值
  （独立盐），解锁时先验校验值再派生主密钥；
- 每个条目（目录或文件）一把随机 256 位数据密钥：名称用数据密钥 AES-GCM
  加密落库，文件内容用数据密钥加密成 ``<vault_root>/<uuid>.bin``（12 字节
  nonce 前缀 + 密文）。数据密钥本身用主密钥 AES-GCM 包装后落库，因此
  修改密码只需重包装密钥，不必重加密任何文件内容；
- 所有 AES-GCM 调用以条目 id 作为 AAD，密文与条目绑定，防止行间挪用；
- 未解锁时数据库与磁盘上均读不出目录名、文件名与内容。

限制（有意为之，没有后门）：忘记密码无法恢复内容。
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import sqlite3
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.database import ApplicationDatabase

_LOGGER = logging.getLogger(__name__)

KDF_ITERATIONS_DEFAULT = 600_000
MIN_PASSWORD_CHARS = 6
MAX_PASSWORD_CHARS = 128
MAX_NAME_CHARS = 255
AUTO_LOCK_SECONDS = 15 * 60
MAX_FILE_BYTES = 512 * 1024 * 1024
# 连续输错密码的线性退避上限：配合 PBKDF2 轮数进一步拖慢暴力尝试。
_MAX_UNLOCK_BACKOFF_SECONDS = 5.0


def _derive_key(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=32)


def _clean_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise MkbError(ErrorCode.VAULT_INVALID_NAME, "名称不能为空白。")
    return cleaned[:MAX_NAME_CHARS]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class VaultStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    configured: bool
    unlocked: bool
    auto_lock_minutes: int


class VaultEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    parent_id: str | None
    kind: str
    name: str
    size_bytes: int
    created_at: datetime
    updated_at: datetime


class VaultFolderRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    path: str


class VaultSkippedFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    reason: str


class VaultUploadResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[VaultEntry, ...]
    skipped: tuple[VaultSkippedFile, ...]


class VaultService:
    def __init__(
        self,
        database: ApplicationDatabase,
        vault_root: Path,
        *,
        kdf_iterations: int = KDF_ITERATIONS_DEFAULT,
        auto_lock_seconds: int = AUTO_LOCK_SECONDS,
    ) -> None:
        self._database = database
        self._vault_root = vault_root
        self._kdf_iterations = kdf_iterations
        self._auto_lock_seconds = auto_lock_seconds
        self._lock = threading.RLock()
        self._master_key: bytes | None = None
        self._last_activity = 0.0
        self._failed_attempts = 0

    # ------------------------------------------------------------ 状态与口令

    def status(self) -> VaultStatus:
        with self._lock:
            return VaultStatus(
                configured=self._meta() is not None,
                unlocked=self._active_master_key() is not None,
                auto_lock_minutes=self._auto_lock_seconds // 60,
            )

    def setup(self, password: str) -> VaultStatus:
        self._validate_password_strength(password)
        with self._lock:
            if self._meta() is not None:
                raise MkbError(
                    ErrorCode.VAULT_ALREADY_CONFIGURED, "保险箱已设置过密码，无需重复设置。"
                )
            kdf_salt = os.urandom(16)
            verifier_salt = os.urandom(16)
            now = _now_iso()
            self._database.execute(
                """
                INSERT INTO vault_meta(
                    id, kdf_salt, verifier_salt, verifier_hash, kdf_iterations,
                    created_at, updated_at
                ) VALUES (1, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kdf_salt.hex(),
                    verifier_salt.hex(),
                    self._verifier(password, verifier_salt).hex(),
                    self._kdf_iterations,
                    now,
                    now,
                ),
            )
            self._install_master_key(_derive_key(password, kdf_salt, self._kdf_iterations))
            self._vault_root.mkdir(parents=True, exist_ok=True)
            return self.status()

    def unlock(self, password: str) -> VaultStatus:
        with self._lock:
            meta = self._require_meta()
            if self._active_master_key() is not None:
                return self.status()
            if not hmac.compare_digest(
                self._verifier(password, bytes.fromhex(str(meta["verifier_salt"]))),
                bytes.fromhex(str(meta["verifier_hash"])),
            ):
                self._failed_attempts += 1
                backoff = min(0.5 * self._failed_attempts, _MAX_UNLOCK_BACKOFF_SECONDS)
                _LOGGER.warning("Vault unlock failed (attempt %d)", self._failed_attempts)
                time.sleep(backoff)
                raise MkbError(ErrorCode.VAULT_WRONG_PASSWORD, "密码不正确，请重试。")
            self._failed_attempts = 0
            self._install_master_key(
                _derive_key(
                    password,
                    bytes.fromhex(str(meta["kdf_salt"])),
                    int(meta["kdf_iterations"]),
                )
            )
            return self.status()

    def lock(self) -> VaultStatus:
        with self._lock:
            self._master_key = None
            self._last_activity = 0.0
            return self.status()

    def change_password(self, current_password: str, new_password: str) -> None:
        """改密 = 校验旧口令 → 用旧主密钥解包、新主密钥重包装每把数据密钥。

        名称与文件内容用数据密钥加密，不受口令变化影响；整个重包装在一个
        事务里完成，任何一把解包失败（数据损坏）即整体回滚。
        """
        self._validate_password_strength(new_password)
        with self._lock:
            meta = self._require_meta()
            if not hmac.compare_digest(
                self._verifier(current_password, bytes.fromhex(str(meta["verifier_salt"]))),
                bytes.fromhex(str(meta["verifier_hash"])),
            ):
                raise MkbError(ErrorCode.VAULT_WRONG_PASSWORD, "当前密码不正确。")
            old_master = _derive_key(
                current_password,
                bytes.fromhex(str(meta["kdf_salt"])),
                int(meta["kdf_iterations"]),
            )
            rows = self._database.execute(
                "SELECT id, wrapped_key, wrap_nonce FROM vault_entries"
            ).fetchall()
            new_kdf_salt = os.urandom(16)
            new_verifier_salt = os.urandom(16)
            new_master = _derive_key(new_password, new_kdf_salt, self._kdf_iterations)
            rewrapped: list[tuple[str, bytes, str]] = []
            for row in rows:
                data_key = self._unwrap_data_key(old_master, row)
                wrap_nonce = os.urandom(12)
                wrapped = AESGCM(new_master).encrypt(
                    wrap_nonce, data_key, str(row["id"]).encode("utf-8")
                )
                rewrapped.append((str(row["id"]), wrapped, wrap_nonce.hex()))
            with self._database.transaction():
                for entry_id, wrapped, nonce_hex in rewrapped:
                    self._database.execute(
                        """
                        UPDATE vault_entries
                        SET wrapped_key = ?, wrap_nonce = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (wrapped, nonce_hex, _now_iso(), entry_id),
                    )
                self._database.execute(
                    """
                    UPDATE vault_meta
                    SET kdf_salt = ?, verifier_salt = ?, verifier_hash = ?,
                        kdf_iterations = ?, updated_at = ?
                    WHERE id = 1
                    """,
                    (
                        new_kdf_salt.hex(),
                        new_verifier_salt.hex(),
                        self._verifier(new_password, new_verifier_salt).hex(),
                        self._kdf_iterations,
                        _now_iso(),
                    ),
                )
            self._install_master_key(new_master)

    # ------------------------------------------------------------ 目录与文件

    def list_entries(self, parent_id: str | None = None) -> tuple[VaultEntry, ...]:
        master = self._require_master_key()
        if parent_id is not None:
            self._require_folder(parent_id)
        rows = self._database.execute(
            """
            SELECT * FROM vault_entries WHERE parent_id IS ?
            ORDER BY kind DESC, created_at ASC, id ASC
            """,
            (parent_id,),
        ).fetchall()
        return tuple(self._entry_from_row(master, row) for row in rows)

    def list_folders(self, exclude_id: str | None = None) -> tuple[VaultFolderRef, ...]:
        """全部目录的扁平路径清单，供「移动到」选择；exclude_id 连同子树排除。"""
        master = self._require_master_key()
        rows = self._database.execute(
            "SELECT * FROM vault_entries WHERE kind = 'folder' ORDER BY created_at ASC"
        ).fetchall()
        excluded = self._subtree_ids(exclude_id) if exclude_id is not None else set()
        paths: dict[str, str] = {}
        refs: list[VaultFolderRef] = []
        for row in rows:
            entry_id = str(row["id"])
            if entry_id in excluded:
                continue
            name = self._decrypt_name(master, row)
            parent_id = row["parent_id"]
            path = name if parent_id is None else f"{paths[str(parent_id)]} / {name}"
            paths[entry_id] = path
            refs.append(VaultFolderRef(id=entry_id, path=path))
        return tuple(refs)

    def create_folder(self, parent_id: str | None, name: str) -> VaultEntry:
        cleaned = _clean_name(name)
        master = self._require_master_key()
        with self._lock:
            if parent_id is not None:
                self._require_folder(parent_id)
            siblings = {entry.name for entry in self.list_entries(parent_id)}
            if cleaned in siblings:
                raise MkbError(ErrorCode.VAULT_NAME_CONFLICT, f"「{cleaned}」已存在，请换个名称。")
            return self._insert_entry(master, parent_id, "folder", cleaned)

    def add_files(self, parent_id: str | None, files: list[tuple[str, bytes]]) -> VaultUploadResult:
        """批量写入文件；目标目录重名自动加「 (n)」序号，空名/超限进 skipped。"""
        master = self._require_master_key()
        with self._lock:
            if parent_id is not None:
                self._require_folder(parent_id)
            used_names = {entry.name for entry in self.list_entries(parent_id)}
            saved: list[VaultEntry] = []
            skipped: list[VaultSkippedFile] = []
            for raw_name, content in files:
                name = (raw_name or "").strip()
                if not name:
                    skipped.append(VaultSkippedFile(name=raw_name or "未命名", reason="文件名为空"))
                    continue
                if len(content) > MAX_FILE_BYTES:
                    skipped.append(
                        VaultSkippedFile(
                            name=name, reason=f"超过 {MAX_FILE_BYTES // (1024 * 1024)}MB 上限"
                        )
                    )
                    continue
                candidate = self._dedupe_name(name, used_names)
                used_names.add(candidate)
                saved.append(self._insert_entry(master, parent_id, "file", candidate, content))
            return VaultUploadResult(items=tuple(saved), skipped=tuple(skipped))

    def rename(self, entry_id: str, name: str) -> VaultEntry:
        cleaned = _clean_name(name)
        master = self._require_master_key()
        with self._lock:
            row = self._require_entry(entry_id)
            parent_id = str(row["parent_id"]) if row["parent_id"] is not None else None
            siblings = {
                entry.name for entry in self.list_entries(parent_id) if entry.id != entry_id
            }
            if cleaned in siblings:
                raise MkbError(ErrorCode.VAULT_NAME_CONFLICT, f"「{cleaned}」已存在，请换个名称。")
            data_key = self._unwrap_data_key(master, row)
            name_nonce = os.urandom(12)
            name_blob = AESGCM(data_key).encrypt(
                name_nonce, cleaned.encode("utf-8"), entry_id.encode("utf-8")
            )
            self._database.execute(
                """
                UPDATE vault_entries
                SET name_blob = ?, name_nonce = ?, updated_at = ?
                WHERE id = ?
                """,
                (name_blob, name_nonce.hex(), _now_iso(), entry_id),
            )
            return self.get_entry(entry_id)

    def move(self, entry_id: str, parent_id: str | None) -> VaultEntry:
        """移动条目；目标目录下重名自动加序号，移入自身子树被拒绝。"""
        with self._lock:
            master = self._require_master_key()
            row = self._require_entry(entry_id)
            if parent_id == row["parent_id"]:
                return self.get_entry(entry_id)
            if parent_id is not None:
                self._require_folder(parent_id)
                if parent_id in self._subtree_ids(entry_id):
                    raise MkbError(
                        ErrorCode.VAULT_INVALID_MOVE, "不能把目录移动到它自己或它的子目录里。"
                    )
            name = self._decrypt_name(master, row)
            siblings = {entry.name for entry in self.list_entries(parent_id)}
            if name in siblings:
                new_name = self._dedupe_name(name, siblings)
                data_key = self._unwrap_data_key(master, row)
                name_nonce = os.urandom(12)
                name_blob = AESGCM(data_key).encrypt(
                    name_nonce, new_name.encode("utf-8"), entry_id.encode("utf-8")
                )
                self._database.execute(
                    "UPDATE vault_entries SET name_blob = ?, name_nonce = ? WHERE id = ?",
                    (name_blob, name_nonce.hex(), entry_id),
                )
            self._database.execute(
                "UPDATE vault_entries SET parent_id = ?, updated_at = ? WHERE id = ?",
                (parent_id, _now_iso(), entry_id),
            )
            return self.get_entry(entry_id)

    def remove(self, entry_id: str) -> None:
        """删除条目；目录级联删除，加密 blob 随子树一并清理。"""
        self._require_master_key()
        with self._lock:
            self._require_entry(entry_id)
            subtree_ids = self._subtree_ids(entry_id)
            placeholders = ",".join("?" for _ in subtree_ids)
            blobs = self._database.execute(
                f"""
                SELECT stored_name FROM vault_entries
                WHERE id IN ({placeholders}) AND stored_name IS NOT NULL
                """,
                tuple(subtree_ids),
            ).fetchall()
            # 行级联删除先落库；磁盘清理失败只记日志（孤儿 blob 不影响正确性）。
            self._database.execute("DELETE FROM vault_entries WHERE id = ?", (entry_id,))
            for blob in blobs:
                (self._vault_root / str(blob["stored_name"])).unlink(missing_ok=True)

    def get_entry(self, entry_id: str) -> VaultEntry:
        master = self._require_master_key()
        return self._entry_from_row(master, self._require_entry(entry_id))

    def read_file(self, entry_id: str) -> tuple[VaultEntry, bytes]:
        """解密返回文件内容；磁盘 blob 缺失或校验失败按条目损坏处理。"""
        master = self._require_master_key()
        row = self._require_entry(entry_id)
        if str(row["kind"]) != "file" or row["stored_name"] is None:
            raise MkbError(ErrorCode.VAULT_ENTRY_NOT_FOUND, "该条目不是文件。")
        try:
            blob = (self._vault_root / str(row["stored_name"])).read_bytes()
        except OSError as error:
            raise MkbError(
                ErrorCode.VAULT_ENTRY_NOT_FOUND, "文件内容读取失败，可能已被外部删除。"
            ) from error
        if len(blob) < 13:
            raise MkbError(ErrorCode.VAULT_ENTRY_NOT_FOUND, "文件内容已损坏。")
        try:
            content = AESGCM(self._unwrap_data_key(master, row)).decrypt(
                blob[:12], blob[12:], entry_id.encode("utf-8")
            )
        except InvalidTag as error:
            raise MkbError(ErrorCode.VAULT_ENTRY_NOT_FOUND, "文件内容已损坏。") from error
        return self._entry_from_row(master, row), content

    # ------------------------------------------------------------ 内部工具

    def _verifier(self, password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, self._kdf_iterations, dklen=32
        )

    def _meta(self) -> sqlite3.Row | None:
        return self._database.execute("SELECT * FROM vault_meta WHERE id = 1").fetchone()

    def _require_meta(self) -> sqlite3.Row:
        meta = self._meta()
        if meta is None:
            raise MkbError(ErrorCode.VAULT_NOT_CONFIGURED, "请先设置保险箱密码。")
        return meta

    @staticmethod
    def _validate_password_strength(password: str) -> None:
        if not (MIN_PASSWORD_CHARS <= len(password) <= MAX_PASSWORD_CHARS):
            raise MkbError(
                ErrorCode.VAULT_PASSWORD_TOO_WEAK,
                f"密码长度需要在 {MIN_PASSWORD_CHARS} 至 {MAX_PASSWORD_CHARS} 位之间。",
            )

    def _install_master_key(self, master: bytes) -> None:
        self._master_key = master
        self._last_activity = time.monotonic()

    def _active_master_key(self) -> bytes | None:
        """返回仍处于解锁期内的主密钥；空闲超过自动锁定时长则先行锁定。"""
        if self._master_key is None:
            return None
        if time.monotonic() - self._last_activity > self._auto_lock_seconds:
            self._master_key = None
            self._last_activity = 0.0
            return None
        return self._master_key

    def _require_master_key(self) -> bytes:
        key = self._active_master_key()
        if key is None:
            raise MkbError(ErrorCode.VAULT_LOCKED, "保险箱已锁定，请先输入密码解锁。")
        self._last_activity = time.monotonic()
        return key

    def _require_entry(self, entry_id: str) -> sqlite3.Row:
        row = self._database.execute(
            "SELECT * FROM vault_entries WHERE id = ?", (entry_id,)
        ).fetchone()
        if row is None:
            raise MkbError(ErrorCode.VAULT_ENTRY_NOT_FOUND, "条目不存在或已被删除。")
        return row

    def _require_folder(self, folder_id: str) -> sqlite3.Row:
        row = self._require_entry(folder_id)
        if str(row["kind"]) != "folder":
            raise MkbError(ErrorCode.VAULT_INVALID_PARENT, "目标不是一个文件夹。")
        return row

    def _subtree_ids(self, root_id: str) -> set[str]:
        rows = self._database.execute(
            """
            WITH RECURSIVE subtree(id) AS (
                SELECT ?
                UNION ALL
                SELECT e.id FROM vault_entries e JOIN subtree s ON e.parent_id = s.id
            )
            SELECT id FROM subtree
            """,
            (root_id,),
        ).fetchall()
        return {str(row["id"]) for row in rows}

    def _insert_entry(
        self,
        master: bytes,
        parent_id: str | None,
        kind: str,
        name: str,
        content: bytes = b"",
    ) -> VaultEntry:
        entry_id = uuid4().hex
        data_key = AESGCM.generate_key(256)
        wrap_nonce = os.urandom(12)
        name_nonce = os.urandom(12)
        stored_name: str | None = None
        size_bytes = 0
        if kind == "file":
            content_nonce = os.urandom(12)
            payload = AESGCM(data_key).encrypt(content_nonce, content, entry_id.encode("utf-8"))
            stored_name = f"{uuid4().hex}.bin"
            self._vault_root.mkdir(parents=True, exist_ok=True)
            (self._vault_root / stored_name).write_bytes(content_nonce + payload)
            size_bytes = len(content)
        now = _now_iso()
        try:
            self._database.execute(
                """
                INSERT INTO vault_entries(
                    id, parent_id, kind, name_blob, name_nonce, wrapped_key,
                    wrap_nonce, stored_name, size_bytes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    parent_id,
                    kind,
                    AESGCM(data_key).encrypt(
                        name_nonce, name.encode("utf-8"), entry_id.encode("utf-8")
                    ),
                    name_nonce.hex(),
                    AESGCM(master).encrypt(wrap_nonce, data_key, entry_id.encode("utf-8")),
                    wrap_nonce.hex(),
                    stored_name,
                    size_bytes,
                    now,
                    now,
                ),
            )
        except Exception:
            if stored_name is not None:
                (self._vault_root / stored_name).unlink(missing_ok=True)
            raise
        return VaultEntry(
            id=entry_id,
            parent_id=parent_id,
            kind=kind,
            name=name,
            size_bytes=size_bytes,
            created_at=datetime.fromisoformat(now),
            updated_at=datetime.fromisoformat(now),
        )

    def _unwrap_data_key(self, master: bytes, row: sqlite3.Row) -> bytes:
        try:
            return AESGCM(master).decrypt(
                bytes.fromhex(str(row["wrap_nonce"])),
                bytes(row["wrapped_key"]),
                str(row["id"]).encode("utf-8"),
            )
        except InvalidTag as error:
            raise MkbError(
                ErrorCode.VAULT_WRONG_PASSWORD, "保险箱数据无法解密，密码可能不正确。"
            ) from error

    def _decrypt_name(self, master: bytes, row: sqlite3.Row) -> str:
        data_key = self._unwrap_data_key(master, row)
        try:
            name_bytes = AESGCM(data_key).decrypt(
                bytes.fromhex(str(row["name_nonce"])),
                bytes(row["name_blob"]),
                str(row["id"]).encode("utf-8"),
            )
        except InvalidTag as error:
            raise MkbError(ErrorCode.VAULT_ENTRY_NOT_FOUND, "条目名称已损坏。") from error
        return name_bytes.decode("utf-8")

    def _entry_from_row(self, master: bytes, row: sqlite3.Row) -> VaultEntry:
        return VaultEntry(
            id=str(row["id"]),
            parent_id=str(row["parent_id"]) if row["parent_id"] is not None else None,
            kind=str(row["kind"]),
            name=self._decrypt_name(master, row),
            size_bytes=int(row["size_bytes"]),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            updated_at=datetime.fromisoformat(str(row["updated_at"])),
        )

    @staticmethod
    def _dedupe_name(name: str, used: set[str]) -> str:
        stem, dot, extension = name.rpartition(".")
        has_extension = bool(dot and stem)
        base = stem if has_extension else name
        suffix = f".{extension}" if has_extension else ""
        candidate = name
        counter = 2
        while candidate in used:
            candidate = f"{base} ({counter}){suffix}"
            counter += 1
        return candidate
