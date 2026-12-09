"""重复文档扫描：在文件索引范围内只读发现四类重复组，绝不删除/移动任何文件。

- 四类分组：同名 NAME（纯快照口径）/ 字节相同 EXACT（size 分桶 + SHA-256）/
  文本相同 TEXT_SAME（解析+归一化哈希，兜 CRLF、Word 重存等"字节不同文本相同"）/
  高相似 SIMILAR（段落哈希集合 Jaccard 预筛 + difflib ratio 确认，带相似度）；
- 硬约束：仅 stat/open("rb")/解析，只写自己的 duplicate_scan_* 表；
- 后台：自管一次性 daemon 线程 + pause/cancel 两个 threading.Event +
  duplicate_scan_runs 状态表；同刻仅一个 run；取消/暂停保留部分结果；
- 纯函数内核 ``group_snapshots()`` 不碰磁盘（内容经 ScanEntry 注入），便于单测。

分级流水线（按设计文档 §3 功能 3）：
① 同名：对索引快照按 stem（去扩展名、casefold，跨扩展名，决策点 ⑫）分组；
② size 分桶（≥2 才需要指纹）→ 逐文件重 stat 校鲜 → SHA-256（单文件上限
  64MB）→ EXACT；
③ 可解析文档（已入 EXACT 组的除外）→ ParserRegistry 提取 → 归一化
  （normalize + 去空白 + casefold）哈希 → TEXT_SAME；
④ 同池文本哈希不同 → 段落哈希集合 Jaccard 预筛（≥0.7）→
  difflib ``SequenceMatcher(autojunk=False).ratio()`` 确认（≥0.85）→ SIMILAR。
③④ 的池按"近似大小"切分（同文本的文件大小必然相近，含 CRLF 增量），
每池上限 2000 文件防爆炸；real_quick_ratio 预筛实测对中文失效，弃用。
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import sqlite3
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.parsing.registry import ParserRegistry
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.text_sanitizer import sanitize_text

_LOGGER = logging.getLogger(__name__)

# 阈值与上限（设计决策点 ⑩ 的起点；池上限防爆炸）。
_JACCARD_THRESHOLD = 0.7
_RATIO_THRESHOLD = 0.85
_MAX_COMPARE_CHARS = 300_000
_MAX_FINGERPRINT_BYTES = 64 * 1024 * 1024
_MAX_POOL_FILES = 2_000
# 文本阶段近似大小池：池内文件大小相差不超过 max(8KB, 8%)，把两两比较限制在
# "大小相近"的候选内——文本相同的文件大小必然相近（CRLF 增量也在容差内）。
_TEXT_POOL_SLACK_BYTES = 8 * 1024
_TEXT_POOL_SLACK_RATIO = 0.08
_BLOCK_SIZE = 1024 * 1024
_PROGRESS_BATCH = 20
_PAUSE_POLL_SECONDS = 0.05
_MAX_ROOTS = 32
_PARSEABLE_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".docx", ".pptx", ".xlsx"})

GroupKind = Literal["NAME", "EXACT", "TEXT_SAME", "SIMILAR"]
GROUP_KINDS: tuple[GroupKind, ...] = ("NAME", "EXACT", "TEXT_SAME", "SIMILAR")
ScanState = Literal["IDLE", "SCANNING", "PAUSED", "COMPLETED", "CANCELLED", "FAILED"]
ScanPhase = Literal["name", "exact", "text", "done"]
ACTIVE_STATES: tuple[str, ...] = ("SCANNING", "PAUSED")


class ScanFile(BaseModel):
    """参与分组的文件快照（来自 file_index_files 或重 stat 校鲜后的值）。"""

    model_config = ConfigDict(frozen=True)

    path: str
    name: str
    parent_path: str
    extension: str
    size_bytes: int = Field(ge=0)
    modified_ns: int = Field(ge=0)


class TextDocument(BaseModel):
    """解析+归一化后的文档指纹：整体哈希用于 TEXT_SAME，段落哈希集用于预筛。"""

    model_config = ConfigDict(frozen=True)

    text_hash: str
    # 超过比较上限时为 None：仍参与 TEXT_SAME，但不参与 SIMILAR 的 difflib 确认。
    text: str | None
    paragraph_hashes: frozenset[str]


class ScanEntry(BaseModel):
    """内核输入：文件快照 + 可选字节指纹 + 可选文档指纹。"""

    model_config = ConfigDict(frozen=True)

    file: ScanFile
    sha256: str | None = None
    document: TextDocument | None = None


class GroupSnapshot(BaseModel):
    """内核输出：一个重复组（成员文件 + 组统计）。"""

    model_config = ConfigDict(frozen=True)

    kind: GroupKind
    members: tuple[ScanFile, ...]
    similarity: float | None = Field(default=None, ge=0, le=1)

    @property
    def total_bytes(self) -> int:
        return sum(member.size_bytes for member in self.members)


class DuplicateGroupMember(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    name: str
    parent_path: str
    extension: str
    size_bytes: int = Field(ge=0)
    modified_ns: int = Field(ge=0)


class DuplicateGroup(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: GroupKind
    member_count: int = Field(ge=2)
    total_bytes: int = Field(ge=0)
    similarity: float | None = None
    members: tuple[DuplicateGroupMember, ...]


class DuplicateScanStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str | None
    state: ScanState
    phase: ScanPhase = "done"
    roots: tuple[str, ...] = ()
    total_files: int = Field(ge=0, default=0)
    processed_files: int = Field(ge=0, default=0)
    skipped_files: int = Field(ge=0, default=0)
    group_count: int = Field(ge=0, default=0)
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None


class DuplicateScanGroupsPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str | None
    run_state: ScanState
    items: tuple[DuplicateGroup, ...]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class _ScanCancelled(Exception):
    """内部控制流：取消事件触发；外层落 CANCELLED 并保留部分结果。"""


def _compact(text: str) -> str:
    """文本归一化：解析层已做 NFC + 去首尾空白，这里再去全部空白并 casefold。"""
    return "".join(text.split()).casefold()


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0].casefold() if "." in name else name.casefold()


def group_snapshots(
    entries: Sequence[ScanEntry],
    *,
    kinds: Sequence[GroupKind] = GROUP_KINDS,
    jaccard_threshold: float = _JACCARD_THRESHOLD,
    ratio_threshold: float = _RATIO_THRESHOLD,
    max_compare_chars: int = _MAX_COMPARE_CHARS,
    checkpoint: Callable[[], None] | None = None,
) -> tuple[GroupSnapshot, ...]:
    """纯函数内核：对注入的文件快照做指定类别的分组，不碰磁盘。

    - NAME：按 stem 分区，≥2 个成员成组（决策点 ⑫：跨扩展名）；
    - EXACT：按 sha256 分区（None 视为无指纹）；
    - TEXT_SAME：按 text_hash 分区（仅解析成功的条目）；
    - SIMILAR：文本哈希在本地唯一的条目之间，Jaccard 预筛 + difflib 确认后的
      并查集聚类，组相似度取组内已确认配对的最小 ratio（保守口径）。
    组按 member_count * total_bytes 倒序输出。
    """
    groups: list[GroupSnapshot] = []
    wanted = set(kinds)

    if "NAME" in wanted:
        by_stem: dict[str, list[ScanFile]] = defaultdict(list)
        for entry in entries:
            by_stem[_stem(entry.file.name)].append(entry.file)
        groups.extend(_emit(by_stem.values(), "NAME"))

    if "EXACT" in wanted:
        by_sha: dict[str, list[ScanFile]] = defaultdict(list)
        for entry in entries:
            if entry.sha256 is not None:
                by_sha[entry.sha256].append(entry.file)
        groups.extend(_emit(by_sha.values(), "EXACT"))

    if "TEXT_SAME" in wanted or "SIMILAR" in wanted:
        documented = [entry for entry in entries if entry.document is not None]
        by_text: dict[str, list[ScanFile]] = defaultdict(list)
        for entry in documented:
            assert entry.document is not None  # 上一行已过滤；供类型检查
            by_text[entry.document.text_hash].append(entry.file)
        if "TEXT_SAME" in wanted:
            groups.extend(_emit(by_text.values(), "TEXT_SAME"))
        if "SIMILAR" in wanted:
            # 只在文本哈希本地唯一（未进 TEXT_SAME 组）的条目之间找相似。
            candidates = [
                entry
                for entry in documented
                if len(by_text[entry.document.text_hash]) == 1  # type: ignore[union-attr]
            ]
            groups.extend(
                _similar_clusters(
                    candidates,
                    jaccard_threshold=jaccard_threshold,
                    ratio_threshold=ratio_threshold,
                    max_compare_chars=max_compare_chars,
                    checkpoint=checkpoint,
                )
            )

    groups.sort(key=lambda group: (-len(group.members) * group.total_bytes, group.kind))
    return tuple(groups)


def _emit(buckets: Iterable[list[ScanFile]], kind: GroupKind) -> list[GroupSnapshot]:
    return [
        GroupSnapshot(kind=kind, members=tuple(sorted(members, key=lambda f: f.path)))
        for members in buckets
        if len(members) >= 2
    ]


def _similar_clusters(
    entries: list[ScanEntry],
    *,
    jaccard_threshold: float,
    ratio_threshold: float,
    max_compare_chars: int,
    checkpoint: Callable[[], None] | None,
) -> list[GroupSnapshot]:
    """段落哈希集合 Jaccard 预筛 → difflib ratio 确认 → 并查集聚类。"""
    count = len(entries)
    if count < 2:
        return []
    hash_sets = [entry.document.paragraph_hashes for entry in entries]  # type: ignore[union-attr]
    lengths = [len(item) for item in hash_sets]
    confirmed: list[tuple[int, int]] = []
    for i in range(count):
        if lengths[i] == 0:
            continue
        for j in range(i + 1, count):
            if lengths[j] == 0:
                continue
            # 大小上界剪枝：Jaccard ≤ min/max，达不到阈值就不必算交集。
            if min(lengths[i], lengths[j]) / max(lengths[i], lengths[j]) < jaccard_threshold:
                continue
            overlap = len(hash_sets[i] & hash_sets[j])
            if overlap == 0:
                continue
            if overlap / (lengths[i] + lengths[j] - overlap) >= jaccard_threshold:
                confirmed.append((i, j))
    # 相似度高的对先确认并合并，让聚类围绕最像的中心生长。
    confirmed.sort(key=lambda pair: (-_pair_jaccard(hash_sets[pair[0]], hash_sets[pair[1]]), pair))

    parent = list(range(count))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def text_of(index: int) -> str | None:
        value = entries[index].document.text  # type: ignore[union-attr]
        if value is None or len(value) > max_compare_chars:
            return None
        return value

    text_cache: dict[int, str | None] = {}
    pair_ratios: dict[tuple[int, int], float] = {}
    for i, j in confirmed:
        if checkpoint is not None:
            checkpoint()
        root_i, root_j = find(i), find(j)
        if root_i == root_j:
            continue
        if i not in text_cache:
            text_cache[i] = text_of(i)
        if j not in text_cache:
            text_cache[j] = text_of(j)
        left, right = text_cache[i], text_cache[j]
        if left is None or right is None:
            continue  # 超过比较上限：不确认、不成组（宁漏不误）
        ratio = difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()
        if ratio >= ratio_threshold:
            parent[max(root_i, root_j)] = min(root_i, root_j)
            pair_ratios[(min(i, j), max(i, j))] = ratio

    clusters: dict[int, list[int]] = defaultdict(list)
    for index in range(count):
        clusters[find(index)].append(index)
    results: list[GroupSnapshot] = []
    for members in clusters.values():
        if len(members) < 2:
            continue
        member_set = set(members)
        ratios = [
            ratio
            for (i, j), ratio in pair_ratios.items()
            if i in member_set and j in member_set
        ]
        results.append(
            GroupSnapshot(
                kind="SIMILAR",
                members=tuple(
                    sorted((entries[index].file for index in members), key=lambda f: f.path)
                ),
                similarity=round(min(ratios), 3) if ratios else None,
            )
        )
    return results


def _pair_jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


@dataclass(frozen=True)
class _Scope:
    prefixes: tuple[str, ...]  # 归一化索引根前缀（空 = 全部索引范围）
    roots: tuple[str, ...]  # 用户请求的原始路径（记录进 run）


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _prefix_pattern(normalized_root: str) -> str:
    if not normalized_root.endswith("\\"):
        normalized_root += "\\"
    return _escape_like(normalized_root) + "%"


class DuplicateScanService:
    """重复文档扫描服务：只读发现 + 自管后台线程 + 状态表。"""

    def __init__(self, database: ApplicationDatabase) -> None:
        self._database = database
        self._registry = ParserRegistry.default()
        self._lock = threading.Lock()
        self._pause_event = threading.Event()
        self._cancel_event = threading.Event()
        self._thread: threading.Thread | None = None
        # 测试钩子：每个检查点回调一次 (phase, processed)，用于确定性地暂停/取消。
        self.progress_hook: Callable[[str, int], None] | None = None

    # ------------------------------------------------------------------ 对外操作

    def start(self, roots: Sequence[str] | None = None) -> DuplicateScanStatus:
        """启动一次扫描；已有扫描在跑时抛 409。新扫描清上一轮结果。"""
        requested = [root.strip() for root in (roots or ()) if root and root.strip()]
        if len(requested) > _MAX_ROOTS:
            raise MkbError(
                ErrorCode.DUPLICATE_SCAN_INVALID_ROOT,
                f"扫描目录最多 {_MAX_ROOTS} 个。",
            )
        scope = self._validate_roots(requested)
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise MkbError(
                    ErrorCode.DUPLICATE_SCAN_ALREADY_RUNNING,
                    "已有一个重复文档扫描在进行。",
                )
            run_id = str(uuid.uuid4())
            now = datetime.now(UTC).isoformat()
            with self._database.transaction():
                # 新扫描清上一轮结果（组与成员；runs 行保留作历史）。
                self._database.execute("DELETE FROM duplicate_scan_members")
                self._database.execute("DELETE FROM duplicate_scan_groups")
                self._database.execute(
                    """
                    INSERT INTO duplicate_scan_runs(
                        id, state, phase, roots_json, started_at, updated_at
                    ) VALUES (?, 'SCANNING', 'name', ?, ?, ?)
                    """,
                    (run_id, json.dumps(list(scope.roots), ensure_ascii=False), now, now),
                )
            self._pause_event.clear()
            self._cancel_event.clear()
            self._thread = threading.Thread(
                target=self._run_guarded,
                args=(run_id, scope),
                name="mkb-duplicate-scan",
                daemon=True,
            )
            self._thread.start()
        return self.status()

    def pause(self) -> DuplicateScanStatus:
        with self._lock:
            row = self._latest_run_row()
            if row is None or row["state"] != "SCANNING":
                raise MkbError(
                    ErrorCode.DUPLICATE_SCAN_INVALID_STATE, "当前没有正在进行的扫描。"
                )
            self._pause_event.set()
            self._database.execute(
                "UPDATE duplicate_scan_runs SET state = 'PAUSED', updated_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), str(row["id"])),
            )
        return self.status()

    def resume(self) -> DuplicateScanStatus:
        with self._lock:
            row = self._latest_run_row()
            if row is None or row["state"] != "PAUSED":
                raise MkbError(ErrorCode.DUPLICATE_SCAN_INVALID_STATE, "当前没有已暂停的扫描。")
            self._pause_event.clear()
            self._database.execute(
                "UPDATE duplicate_scan_runs SET state = 'SCANNING', updated_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), str(row["id"])),
            )
        return self.status()

    def cancel(self) -> DuplicateScanStatus:
        with self._lock:
            row = self._latest_run_row()
            if row is None or row["state"] not in ACTIVE_STATES:
                raise MkbError(ErrorCode.DUPLICATE_SCAN_INVALID_STATE, "当前没有可取消的扫描。")
            self._cancel_event.set()
            self._pause_event.clear()
            now = datetime.now(UTC).isoformat()
            self._database.execute(
                """
                UPDATE duplicate_scan_runs
                SET state = 'CANCELLED', finished_at = ?, updated_at = ?
                WHERE id = ? AND state IN ('SCANNING', 'PAUSED')
                """,
                (now, now, str(row["id"])),
            )
        return self.status()

    def status(self) -> DuplicateScanStatus:
        with self._lock:
            row = self._latest_run_row()
            if row is None:
                return DuplicateScanStatus(run_id=None, state="IDLE")
            count_row = self._database.execute(
                "SELECT COUNT(*) AS n FROM duplicate_scan_groups WHERE run_id = ?",
                (str(row["id"]),),
            ).fetchone()
            assert count_row is not None  # COUNT(*) 恒有一行
            group_count = int(count_row["n"])
            finished = row["finished_at"]
            return DuplicateScanStatus(
                run_id=str(row["id"]),
                state=cast(ScanState, row["state"]),
                phase=cast(ScanPhase, row["phase"]),
                roots=tuple(json.loads(str(row["roots_json"]))),
                total_files=int(row["total_files"]),
                processed_files=int(row["processed_files"]),
                skipped_files=int(row["skipped_files"]),
                group_count=group_count,
                started_at=None if row["started_at"] is None else str(row["started_at"]),
                finished_at=None if finished is None else str(finished),
                error=None if row["error"] is None else str(row["error"]),
            )

    def list_groups(
        self,
        *,
        kind: GroupKind | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> DuplicateScanGroupsPage:
        """最近一次运行的重复组；组按 member_count*total_bytes 倒序，
        组内成员按 modified_ns 倒序全量返回。"""
        page = max(1, page)
        page_size = max(1, min(page_size, 100))
        with self._lock:
            latest = self._latest_run_row()
            if latest is None:
                raise MkbError(ErrorCode.DUPLICATE_SCAN_NOT_FOUND, "尚未执行过重复文档扫描。")
            run_id = str(latest["id"])
            run_state = cast(ScanState, latest["state"])
            where = "WHERE run_id = ?"
            parameters: list[object] = [run_id]
            if kind is not None:
                where += " AND kind = ?"
                parameters.append(kind)
            total_row = self._database.execute(
                f"SELECT COUNT(*) AS n FROM duplicate_scan_groups {where}", parameters
            ).fetchone()
            assert total_row is not None  # COUNT(*) 恒有一行
            total = int(total_row["n"])
            rows = self._database.execute(
                f"""
                SELECT id, kind, member_count, total_bytes, similarity
                FROM duplicate_scan_groups {where}
                ORDER BY member_count * total_bytes DESC, kind, id
                LIMIT ? OFFSET ?
                """,
                [*parameters, page_size, (page - 1) * page_size],
            ).fetchall()
            items: list[DuplicateGroup] = []
            for row in rows:
                members = [
                    DuplicateGroupMember(
                        path=str(member["path"]),
                        name=str(member["name"]),
                        parent_path=str(member["parent_path"]),
                        extension=str(member["extension"]),
                        size_bytes=int(member["size_bytes"]),
                        modified_ns=int(member["modified_ns"]),
                    )
                    for member in self._database.execute(
                        """
                        SELECT path, name, parent_path, extension, size_bytes, modified_ns
                        FROM duplicate_scan_members
                        WHERE group_id = ?
                        ORDER BY modified_ns DESC, path
                        """,
                        (str(row["id"]),),
                    )
                ]
                items.append(
                    DuplicateGroup(
                        id=str(row["id"]),
                        kind=cast(GroupKind, row["kind"]),
                        member_count=int(row["member_count"]),
                        total_bytes=int(row["total_bytes"]),
                        similarity=(
                            None if row["similarity"] is None else float(row["similarity"])
                        ),
                        members=tuple(members),
                    )
                )
        return DuplicateScanGroupsPage(
            run_id=run_id,
            run_state=run_state,
            items=tuple(items),
            total=total,
            page=page,
            page_size=page_size,
        )

    def recover_interrupted(self) -> int:
        """服务启动时把遗留的 SCANNING/PAUSED 运行置为 CANCELLED（保留部分结果）。"""
        with self._lock:
            cursor = self._database.execute(
                """
                UPDATE duplicate_scan_runs
                SET state = 'CANCELLED', finished_at = ?, updated_at = ?
                WHERE state IN ('SCANNING', 'PAUSED') AND finished_at IS NULL
                """,
                (datetime.now(UTC).isoformat(), datetime.now(UTC).isoformat()),
            )
            return cursor.rowcount

    # ------------------------------------------------------------------ 校验

    def _validate_roots(self, requested: list[str]) -> _Scope:
        """roots 必须是已索引根的前缀子集，否则 400（扫描范围不越过索引范围）。"""
        indexed = [
            str(row["normalized_path"])
            for row in self._database.execute(
                "SELECT normalized_path FROM file_index_roots ORDER BY created_at, id"
            )
        ]
        if requested and not indexed:
            raise MkbError(
                ErrorCode.DUPLICATE_SCAN_INVALID_ROOT,
                "尚未建立文件索引，请先在设置中添加索引目录。",
            )
        prefixes: list[str] = []
        for root in requested:
            try:
                normalized = str(Path(root).resolve()).casefold()
            except OSError as error:
                raise MkbError(
                    ErrorCode.DUPLICATE_SCAN_INVALID_ROOT, f"无法解析扫描目录：{root}"
                ) from error
            within = any(
                normalized == candidate
                or normalized.startswith(candidate.rstrip("\\/") + "\\")
                for candidate in indexed
            )
            if not within:
                raise MkbError(
                    ErrorCode.DUPLICATE_SCAN_INVALID_ROOT,
                    f"目录不在文件索引范围内：{root}",
                )
            if normalized not in prefixes:
                prefixes.append(normalized)
        return _Scope(prefixes=tuple(prefixes), roots=tuple(requested))

    # ------------------------------------------------------------------ 扫描线程

    def _latest_run_row(self) -> sqlite3.Row | None:
        return self._database.execute(
            "SELECT * FROM duplicate_scan_runs ORDER BY started_at DESC, rowid DESC LIMIT 1"
        ).fetchone()

    def _run_guarded(self, run_id: str, scope: _Scope) -> None:
        try:
            self._execute_run(run_id, scope)
        except _ScanCancelled:
            self._finalize(run_id, state="CANCELLED")
        except Exception as error:  # 防御性兜底：扫描线程绝不带崩服务
            _LOGGER.exception("Duplicate scan failed")
            # 给用户可读的原因，而不是裸 Python 异常文本
            friendly = str(error)
            if "surrogates not allowed" in friendly or isinstance(error, UnicodeEncodeError):
                friendly = (
                    "部分文件名包含特殊字符（如表情符号），无法写入扫描结果；"
                    "本次扫描已自动兼容此类文件名，请重新扫描。"
                )
            self._finalize(run_id, state="FAILED", error=friendly or "扫描失败。")

    def _checkpoint(self, phase: str, processed: int) -> None:
        """安全点：先响应取消，再回调测试钩子，最后在暂停期间睡眠等待。"""
        if self._cancel_event.is_set():
            raise _ScanCancelled
        hook = self.progress_hook
        if hook is not None:
            hook(phase, processed)
        while self._pause_event.is_set():
            if self._cancel_event.is_set():
                raise _ScanCancelled
            time.sleep(_PAUSE_POLL_SECONDS)

    def _execute_run(self, run_id: str, scope: _Scope) -> None:
        snapshots = self._load_scope(scope)
        # 进度口径：①同名 + ②字节两阶段覆盖全部文件；③④文本阶段只覆盖
        # 可解析文档（进入文本阶段前把 total 补足）。
        total = len(snapshots) * 2
        processed = 0
        skipped = 0
        self._update_progress(
            run_id, phase="name", total=total, processed=0, skipped=0
        )
        entries = [ScanEntry(file=snapshot) for snapshot in snapshots]

        # ① 同名组：纯快照分组，零 IO。
        name_groups = group_snapshots(
            entries, kinds=("NAME",), checkpoint=lambda: self._checkpoint("name", processed)
        )
        self._persist_groups(run_id, name_groups)
        processed += len(snapshots)
        self._update_progress(
            run_id, phase="name", total=total, processed=processed, skipped=skipped
        )

        # ② size 分桶（≥2 才可能字节相同）→ 重 stat 校鲜 → SHA-256 → EXACT。
        self._update_progress(
            run_id, phase="exact", total=total, processed=processed, skipped=skipped
        )
        by_size: dict[int, list[ScanEntry]] = defaultdict(list)
        for entry in entries:
            by_size[entry.file.size_bytes].append(entry)
        for size in sorted(by_size):
            bucket = by_size[size]
            if len(bucket) < 2 or size > _MAX_FINGERPRINT_BYTES:
                # 唯一大小不可能字节相同；超大文件不读内容。两者都直接计完成。
                processed += len(bucket)
                skipped += len(bucket) if size > _MAX_FINGERPRINT_BYTES else 0
                self._update_progress(
                    run_id, phase="exact", total=total, processed=processed, skipped=skipped
                )
                continue
            fingerprinted: list[ScanEntry] = []
            for entry in bucket:
                self._checkpoint("exact", processed)
                result = self._fingerprint(Path(entry.file.path))
                if result is None:
                    skipped += 1  # 索引滞后：文件已消失或不可读（stale）
                else:
                    file, digest = result
                    fingerprinted.append(
                        entry.model_copy(update={"file": file, "sha256": digest})
                    )
                processed += 1
                if processed % _PROGRESS_BATCH == 0:
                    self._update_progress(
                        run_id, phase="exact", total=total, processed=processed, skipped=skipped
                    )
            self._checkpoint("exact", processed)
            self._persist_groups(
                run_id, group_snapshots(fingerprinted, kinds=("EXACT",))
            )
        self._update_progress(
            run_id, phase="exact", total=total, processed=processed, skipped=skipped
        )
        exact_paths = {
            member.path
            for group in self._current_groups(run_id, "EXACT")
            for member in group.members
        }

        # ③④ 可解析文档 → 归一化文本哈希 → TEXT_SAME；Jaccard+difflib → SIMILAR。
        parseable: dict[str, list[ScanEntry]] = defaultdict(list)
        for entry in entries:
            extension = entry.file.extension.lower()
            if (
                extension in _PARSEABLE_EXTENSIONS
                and entry.file.size_bytes <= _MAX_FINGERPRINT_BYTES
                and entry.file.path not in exact_paths
            ):
                parseable[extension].append(entry)
        total += sum(len(pool_entries) for pool_entries in parseable.values())
        self._update_progress(
            run_id, phase="text", total=total, processed=processed, skipped=skipped
        )
        for extension in sorted(parseable):
            for pool in self._text_pools(parseable[extension]):
                documented: list[ScanEntry] = []
                for entry in pool:
                    self._checkpoint("text", processed)
                    document = self._extract_document(Path(entry.file.path))
                    if document is None:
                        skipped += 1  # 解析失败/空文档：不进文本层
                    else:
                        documented.append(entry.model_copy(update={"document": document}))
                    processed += 1
                    if processed % _PROGRESS_BATCH == 0:
                        self._update_progress(
                            run_id, phase="text", total=total, processed=processed, skipped=skipped
                        )
                self._checkpoint("text", processed)
                self._persist_groups(
                    run_id,
                    group_snapshots(
                        documented,
                        kinds=("TEXT_SAME", "SIMILAR"),
                        # 立即绑定当前 processed，避免闭包在循环后读到其它池的进度值。
                        checkpoint=partial(self._checkpoint, "text", processed),
                    ),
                )
        self._update_progress(
            run_id, phase="text", total=total, processed=processed, skipped=skipped
        )
        self._finalize(run_id, state="COMPLETED", phase="done")

    def _load_scope(self, scope: _Scope) -> list[ScanFile]:
        if scope.prefixes:
            clause = " OR ".join("normalized_path LIKE ? ESCAPE '\\'" for _ in scope.prefixes)
            rows = self._database.execute(
                f"""
                SELECT source_path, name, parent_path, extension, size_bytes, modified_ns
                FROM file_index_files WHERE {clause}
                """,
                tuple(_prefix_pattern(prefix) for prefix in scope.prefixes),
            )
        else:
            rows = self._database.execute(
                """
                SELECT source_path, name, parent_path, extension, size_bytes, modified_ns
                FROM file_index_files
                """
            )
        return [
            ScanFile(
                path=sanitize_text(str(row["source_path"])),
                name=sanitize_text(str(row["name"])),
                parent_path=sanitize_text(str(row["parent_path"])),
                extension=sanitize_text(str(row["extension"])),
                size_bytes=max(int(row["size_bytes"]), 0),
                modified_ns=max(int(row["modified_ns"]), 0),
            )
            for row in rows
        ]

    @staticmethod
    def _fingerprint(path: Path) -> tuple[ScanFile, str] | None:
        """读前重 stat 校鲜：文件消失或不可读返回 None（计 stale），否则算 SHA-256。"""
        try:
            stat = path.stat()
            digest = hashlib.sha256()
            with path.open("rb") as source:
                while block := source.read(_BLOCK_SIZE):
                    digest.update(block)
        except OSError:
            return None
        return (
            ScanFile(
                path=sanitize_text(str(path)),
                name=sanitize_text(path.name),
                parent_path=sanitize_text(str(path.parent)),
                extension=sanitize_text(path.suffix.lower()),
                size_bytes=max(stat.st_size, 0),
                modified_ns=max(stat.st_mtime_ns, 0),
            ),
            digest.hexdigest(),
        )

    @staticmethod
    def _text_pools(entries: list[ScanEntry]) -> list[list[ScanEntry]]:
        """按大小排序切成近似大小池（滑动容差），每池上限 _MAX_POOL_FILES 防爆炸。"""
        ordered = sorted(entries, key=lambda entry: (entry.file.size_bytes, entry.file.path))
        pools: list[list[ScanEntry]] = []
        current: list[ScanEntry] = []
        base_size = 0
        for entry in ordered:
            size = entry.file.size_bytes
            slack = max(_TEXT_POOL_SLACK_BYTES, int(base_size * _TEXT_POOL_SLACK_RATIO))
            if current and size - base_size > slack:
                pools.append(current)
                current = []
            if not current:
                base_size = size
            current.append(entry)
            if len(current) >= _MAX_POOL_FILES:
                pools.append(current)
                current = []
        if current:
            pools.append(current)
        return pools

    def _extract_document(self, path: Path) -> TextDocument | None:
        """只读解析并归一化；任何解析失败都视为"不可比"，绝不影响扫描本身。"""
        try:
            parser = self._registry.parser_for(path)
            # 文档内容同样净化：内容里的孤立代理项会让 text_hash 的 UTF-8
            # 编码失败，进而炸掉整场扫描
            blocks = [sanitize_text(block.text) for block in parser.parse(path)]
        except Exception:
            return None
        compact_blocks = [block for block in (_compact(text) for text in blocks) if block]
        if not compact_blocks:
            return None
        joined = "\n".join(blocks)
        return TextDocument(
            text_hash=_hash_text("".join(compact_blocks)),
            text=joined if len(joined) <= _MAX_COMPARE_CHARS else None,
            paragraph_hashes=frozenset(_hash_text(block) for block in compact_blocks),
        )

    def _current_groups(self, run_id: str, kind: GroupKind) -> list[GroupSnapshot]:
        rows = self._database.execute(
            "SELECT id FROM duplicate_scan_groups WHERE run_id = ? AND kind = ?",
            (run_id, kind),
        )
        group_ids = [str(row["id"]) for row in rows]
        if not group_ids:
            return []
        placeholders = ",".join("?" for _ in group_ids)
        by_group: dict[str, list[ScanFile]] = defaultdict(list)
        for row in self._database.execute(
            f"""
            SELECT group_id, path, name, parent_path, extension, size_bytes, modified_ns
            FROM duplicate_scan_members
            WHERE group_id IN ({placeholders})
            """,
            tuple(group_ids),
        ):
            by_group[str(row["group_id"])].append(
                ScanFile(
                    path=sanitize_text(str(row["path"])),
                    name=sanitize_text(str(row["name"])),
                    parent_path=sanitize_text(str(row["parent_path"])),
                    extension=sanitize_text(str(row["extension"])),
                    size_bytes=int(row["size_bytes"]),
                    modified_ns=int(row["modified_ns"]),
                )
            )
        return [
            GroupSnapshot(kind=kind, members=tuple(files))
            for files in by_group.values()
            if len(files) >= 2
        ]

    def _persist_groups(self, run_id: str, groups: Sequence[GroupSnapshot]) -> None:
        if not groups:
            return
        created_at = datetime.now(UTC).isoformat()
        with self._database.transaction():
            for group in groups:
                group_id = str(uuid.uuid4())
                self._database.execute(
                    """
                    INSERT INTO duplicate_scan_groups(
                        id, run_id, kind, member_count, total_bytes, similarity, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        group_id,
                        run_id,
                        group.kind,
                        len(group.members),
                        group.total_bytes,
                        group.similarity,
                        created_at,
                    ),
                )
                # 组内成员按 modified_ns 倒序全量落库（设计对外接口口径）。
                ordered = sorted(group.members, key=lambda file: (-file.modified_ns, file.path))
                self._database.executemany(
                    """
                    INSERT OR IGNORE INTO duplicate_scan_members(
                        group_id, run_id, path, name, parent_path, extension,
                        size_bytes, modified_ns, position
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            group_id,
                            run_id,
                            member.path,
                            member.name,
                            member.parent_path,
                            member.extension,
                            member.size_bytes,
                            member.modified_ns,
                            position,
                        )
                        for position, member in enumerate(ordered)
                    ],
                )

    def _update_progress(
        self,
        run_id: str,
        *,
        phase: ScanPhase,
        total: int,
        processed: int,
        skipped: int,
    ) -> None:
        self._database.execute(
            """
            UPDATE duplicate_scan_runs
            SET phase = ?, total_files = ?, processed_files = ?, skipped_files = ?, updated_at = ?
            WHERE id = ? AND state IN ('SCANNING', 'PAUSED')
            """,
            (phase, total, processed, skipped, datetime.now(UTC).isoformat(), run_id),
        )

    def _finalize(
        self,
        run_id: str,
        *,
        state: Literal["COMPLETED", "CANCELLED", "FAILED"],
        phase: ScanPhase = "done",
        error: str | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        self._database.execute(
            """
            UPDATE duplicate_scan_runs
            SET state = ?, phase = ?, error = ?, finished_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (state, phase, error, now, now, run_id),
        )
