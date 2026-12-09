"""扫描本机常见目录中的可导入文档，供“一键导入文件库”使用。

过滤分三层，全部是本地确定性规则（不联网、不调用大模型）：

1. 目录层：系统目录、应用数据、缓存/构建产物、日志目录、OneDrive/微信缓存、
   重解析点（junction/symlink）一律不进；整盘扫描时再限制最大深度。
2. 文件层：Office 锁文件、临时/备份/副本/下载中文件、隐藏或系统属性文件、
   纯数字/哈希/UUID 等无意义文件名。
3. 内容层：``.txt`` / ``.md`` 只读开头 8KB，识别日志、堆栈、JSON 日志、
   键值转储等“伪装成文本”的机器输出。

只读取目录清单、文件元数据和文本文件的开头片段；不解析 PDF/Word 内容，
也不做任何网络请求。
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import string
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

SUPPORTED_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".docx", ".pptx", ".xlsx"})
TEXT_EXTENSIONS = frozenset({".txt", ".md"})
MAX_FILE_BYTES = 512 * 1024 * 1024
SNIFF_BYTES = 8 * 1024
# 整盘扫描时，超过该深度的目录基本是构建产物/依赖/应用数据，直接放弃。
MAX_DEPTH_AT_DRIVE_ROOT = 12

FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4
FILE_ATTRIBUTE_REPARSE_POINT = 0x400

# 任何层级都不进：版本库/依赖缓存、构建产物、日志与缓存目录、
# 应用自身数据目录、聊天软件缓存。系统目录只在磁盘根部跳过（见
# SKIP_AT_DRIVE_ROOT），避免误伤用户自己命名的同名目录。
SKIP_DIRECTORY_NAMES = frozenset(
    {
        "$recycle.bin",
        "system volume information",
        "appdata",
        "temp",
        "tmp",
        "cache",
        "caches",
        "cachestorage",
        "code cache",
        "gpucache",
        "shadercache",
        "dawncache",
        "blob_storage",
        "crashdumps",
        "crashpad",
        "dumps",
        "telemetry",
        "log",
        "logs",
        "node_modules",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "site-packages",
        "__pycache__",
        "obj",
        "bin",
        "dist",
        "build",
        "target",
        "out",
        "coverage",
        "com.mkb.desktop",
        "filestorage",
        "msgattach",
        "wechat files",
        "tencent files",
        "$windows.~bt",
        "$windows.~ws",
        "onedrivetemp",
    }
)

# 只在磁盘根目录跳过：用户项目里同名的目录仍然保留。
SKIP_AT_DRIVE_ROOT = frozenset(
    {
        "windows",
        "windows.old",
        "program files",
        "program files (x86)",
        "programdata",
        "perflogs",
        "recovery",
        "msocache",
        "config.msi",
        "boot",
        "efi",
        "intel",
        "amd",
        "nvidia",
        "$recycle.bin",
        "system volume information",
    }
)

# 文件名黑名单：临时件、副本、无意义命名、包元数据。
_SKIP_NAME_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"^~\$",  # Word/Excel 打开时生成的锁文件 ~$xxx.docx
        r"^~",  # 精简包装留下的 ~xxx.docx
        r"\.(tmp|temp|bak|old|orig|part|crdownload|download|stackdump|dmp|swp|swo)(\.|$)",
        r"^(copy of |复件 |副本 )",
        r"( - copy| - 副本|（副本）|\(副本\)|（copy）|\(copy\))(\.[^.]+)?$",
        r"\s\(\d+\)(\.[^.]+)?$",  # “报告 (1).docx”
        r"^新建(文本文档|microsoft word|microsoft excel|microsoft powerpoint)",
        r"^(untitled|无标题|未命名|new document|new text document)",
        r"^(desktop\.ini|thumbs\.db|ehthumbs\.db|\.ds_store)$",
        r"^(license|licence|notice|changelog|changes|contributing|authors|code_of_conduct)([._-].*)?$",
        # Python 包元数据（pydeps / site-packages 里的伴生文件）。
        r"^(top_level|entry_points|requires|metadata|record|installed-files|direct_url|sobjects)\.txt$",
        r"^\d{4,}$",  # 纯数字文件名
        r"^[0-9a-f]{16,}$",  # 哈希命名
        r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",  # UUID
        r"^(install|setup|uninstall)[._-]",
    )
)

# 日志行特征：时间戳前缀、日志级别、异常堆栈。
_LOG_LINE = re.compile(
    r"^(?:\[[^\]]{0,40}\]\s*)?"
    r"(?:\d{2,4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d{1,2}:\d{2})?"
    r"|\d{1,2}:\d{2}:\d{2}"
    r"|(?:INFO|WARN|WARNING|ERROR|DEBUG|TRACE|FATAL|CRITICAL)\b)",
    re.IGNORECASE,
)
_ABSOLUTE_PATH_LINE = re.compile(r"^(?:[A-Za-z]:\\|/(?:usr|var|etc|home|opt)/)")
_TRACEBACK_LINE = re.compile(r"^Traceback \(most recent call last\)", re.MULTILINE)
_PANIC_LINE = re.compile(r"^panic: ", re.MULTILINE)
_GOROUTINE_LINE = re.compile(r"^goroutine \d+ ", re.MULTILINE)
_SENTENCE_PUNCTUATION = re.compile(r"[。！？；!?;]\s")
# Markdown 表格行、标题/表格下划线：属于正常文档排版，不参与“机器输出”判定。
_MARKDOWN_TABLE_ROW = re.compile(r"^\|")
_SETEXT_UNDERLINE = re.compile(r"^[=\-~^+*#]{3,}$")
# 键值/命令行参数密集的行：配置转储、命令行记录。
_KEY_VALUE_LINE = re.compile(r"^[\w.\-\[\]\"']{1,40}\s*[=:]\s*\S")
_FLAG_LINE = re.compile(r"^--?[A-Za-z][\w-]*")


class ScannedFile(BaseModel):
    model_config = ConfigDict(frozen=True)
    path: str
    size_bytes: int = Field(ge=0)
    modified_ns: int = Field(ge=0)
    already_imported: bool = False


class ScanRoot(BaseModel):
    model_config = ConfigDict(frozen=True)
    label: str
    path: str


class DriveInfo(BaseModel):
    model_config = ConfigDict(frozen=True)
    path: str
    total_bytes: int = Field(ge=0)
    free_bytes: int = Field(ge=0)


class ScanResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    roots: tuple[str, ...]
    items: tuple[ScannedFile, ...]
    # 被过滤掉的文档类文件数量，用于在界面上说明“没扫到的都是噪音”。
    skipped_files: int = Field(ge=0, default=0)
    skipped_folders: int = Field(ge=0, default=0)
    skipped_reasons: dict[str, int] = Field(default_factory=dict)


def list_drives() -> list[DriveInfo]:
    """列出本机可用磁盘（仅 Windows；其他平台返回空列表）。"""
    if sys.platform != "win32":
        return []
    drives: list[DriveInfo] = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for index, letter in enumerate(string.ascii_uppercase):
        if not bitmask & (1 << index):
            continue
        root = f"{letter}:\\"
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        drives.append(
            DriveInfo(path=root, total_bytes=usage.total, free_bytes=usage.free)
        )
    return drives


def default_scan_roots() -> list[ScanRoot]:
    candidates = (
        ("桌面", "Desktop"),
        ("文档", "Documents"),
        ("下载", "Downloads"),
    )
    roots = []
    for label, name in candidates:
        directory = Path.home() / name
        if directory.is_dir():
            roots.append(ScanRoot(label=label, path=str(directory)))
    return roots


def _is_drive_root(path: Path) -> bool:
    try:
        return path.parent == path
    except OSError:
        return False


def _attributes(path: Path) -> int:
    """返回 Windows 文件属性位；非 Windows 或读取失败时返回 0。"""
    try:
        stat = path.stat(follow_symlinks=False)
        return int(getattr(stat, "st_file_attributes", 0))
    except OSError:
        return 0


def _is_hidden_or_system(attributes: int) -> bool:
    return bool(
        attributes
        & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM | FILE_ATTRIBUTE_REPARSE_POINT)
    )


def _matches_skip_name(filename: str) -> bool:
    return any(pattern.search(filename) for pattern in _SKIP_NAME_PATTERNS)


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    # 没有 BOM 的 UTF-16LE 文本（不少“另存为”工具会产出）：空字节占比很高。
    head = raw[:2048]
    if head.count(b"\x00") > len(head) // 4:
        return head.decode("utf-16-le", errors="replace")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def _looks_like_log(path: Path, size: int) -> bool:
    """判断文本文件是否是日志/机器输出，而不是用户写的文档。

    只看开头 8KB，命中任一条即视为噪音：异常堆栈、日志行占比过高、
    重复行过多、绝对路径清单、单行超长转储、键值转储。
    Markdown 表格与标题下划线属于正常排版，不参与统计。
    """
    if size < 64:
        return False
    try:
        with path.open("rb") as handle:
            raw = handle.read(SNIFF_BYTES)
    except OSError:
        return False
    if not raw:
        return False
    text = _decode(raw)
    # 真正的堆栈从行首开始；文档里缩进引用的示例不算。
    if _TRACEBACK_LINE.search(text):
        return True
    if _PANIC_LINE.search(text) and _GOROUTINE_LINE.search(text):
        return True

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 5:
        return len(lines) <= 2 and len(text) > 2000

    total = len(lines)
    if sum(1 for line in lines if _LOG_LINE.match(line)) / total >= 0.3:
        return True
    if sum(1 for line in lines if line.startswith("{") and '"level"' in line) / total >= 0.3:
        return True
    if sum(1 for line in lines if _ABSOLUTE_PATH_LINE.match(line)) / total >= 0.6:
        return True

    # 正常内容行：排除表格行与标题下划线后再看重复率/机器输出特征。
    content = [
        line
        for line in lines
        if not _MARKDOWN_TABLE_ROW.match(line) and not _SETEXT_UNDERLINE.match(line)
    ]
    if len(content) < 5:
        return False
    if len(content) >= 8 and len(set(content)) / len(content) < 0.5:
        return True
    noisy = sum(
        1 for line in content if _KEY_VALUE_LINE.match(line) or _FLAG_LINE.match(line)
    )
    return (
        noisy / len(content) >= 0.6
        and len(text) > 600
        and not _SENTENCE_PUNCTUATION.search(text)
    )


def _dir_skip_reason(
    path: Path,
    *,
    scan_root: Path,
    drive_scan: bool,
    depth: int,
) -> str | None:
    name = path.name
    lowered = name.casefold()
    if name.startswith("."):
        return "hidden_folder"
    if lowered.endswith((".dist-info", ".egg-info")):
        return "cache_or_system_folder"
    if lowered in SKIP_DIRECTORY_NAMES:
        return "cache_or_system_folder"
    if drive_scan:
        if path.parent == scan_root and lowered in SKIP_AT_DRIVE_ROOT:
            return "system_folder"
        if lowered.startswith("appdata"):
            return "system_folder"
        if depth > MAX_DEPTH_AT_DRIVE_ROOT:
            return "too_deep"
    attributes = _attributes(path)
    if attributes & FILE_ATTRIBUTE_REPARSE_POINT:
        return "reparse_point"
    if _is_hidden_or_system(attributes):
        return "hidden_folder"
    return None


def scan_documents(
    roots: tuple[str, ...],
    *,
    max_results: int = 2000,
    on_progress: Callable[[int, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> ScanResult:
    """扫描文档；``on_progress(已扫描文件数, 已命中文档数)`` 供后台任务报进度。

    ``should_stop`` 返回 True 时尽快结束并返回已收集的部分结果（后台任务
    据此标记“已取消”，不阻塞 UI）。
    """
    resolved: list[Path] = []
    for root in roots:
        directory = Path(root)
        if directory.is_dir():
            resolved.append(directory)
    if not resolved:
        resolved = [Path(root.path) for root in default_scan_roots()]

    collected: list[ScannedFile] = []
    seen: set[str] = set()
    skipped_reasons: dict[str, int] = {}
    skipped_files = 0
    skipped_folders = 0
    walked = 0
    stopped = False

    def note(reason: str, *, folder: bool = False) -> None:
        nonlocal skipped_files, skipped_folders
        skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1
        if folder:
            skipped_folders += 1
        else:
            skipped_files += 1

    for directory in resolved:
        if stopped:
            break
        drive_scan = _is_drive_root(directory)
        base_depth = len(directory.parts)
        for dirpath, dirnames, filenames in os.walk(directory):
            current = Path(dirpath)
            depth = len(current.parts) - base_depth
            kept: list[str] = []
            for name in dirnames:
                reason = _dir_skip_reason(
                    current / name,
                    scan_root=directory,
                    drive_scan=drive_scan,
                    depth=depth + 1,
                )
                if reason is None:
                    kept.append(name)
                else:
                    note(reason, folder=True)
            dirnames[:] = kept

            for filename in filenames:
                walked += 1
                if walked % 500 == 0:
                    if on_progress is not None:
                        on_progress(walked, len(collected))
                    if should_stop is not None and should_stop():
                        stopped = True
                        break
                if filename.startswith("."):
                    note("hidden_file")
                    continue
                path = current / filename
                extension = path.suffix.lower()
                if extension not in SUPPORTED_EXTENSIONS:
                    continue
                if _matches_skip_name(filename):
                    note("temporary_file")
                    continue
                try:
                    stat = path.stat(follow_symlinks=False)
                except OSError:
                    continue
                if _is_hidden_or_system(int(getattr(stat, "st_file_attributes", 0))):
                    note("hidden_file")
                    continue
                if stat.st_size <= 0 or stat.st_size > MAX_FILE_BYTES:
                    note("size_out_of_range")
                    continue
                if extension in TEXT_EXTENSIONS and _looks_like_log(path, stat.st_size):
                    note("log_content")
                    continue
                key = str(path).casefold()
                if key in seen:
                    continue
                seen.add(key)
                collected.append(
                    ScannedFile(
                        path=str(path),
                        size_bytes=stat.st_size,
                        modified_ns=stat.st_mtime_ns,
                    )
                )
            if stopped:
                break
    if on_progress is not None:
        on_progress(walked, len(collected))
    collected.sort(key=lambda item: (-item.modified_ns, item.path))
    return ScanResult(
        roots=tuple(str(directory) for directory in resolved),
        items=tuple(collected[:max_results]),
        skipped_files=skipped_files,
        skipped_folders=skipped_folders,
        skipped_reasons=skipped_reasons,
    )
